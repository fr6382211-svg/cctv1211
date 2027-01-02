"""Uji ketahanan panggilan AI dengan layanan tiruan. Jalankan: python -m v10.tests.test_ai. Tidak butuh internet."""
import email.message
import io
import json
import socket
import ssl
import sys
import time
import urllib.error

from v10.tests.test_pusat import cfg, db
from v10.pusat import ai

A, B = "https://satu.contoh/v1", "https://dua.contoh/v1"
URL = "/chat/completions"
catat, tidur, jawab, badan = [], [], {}, []


def tiruan(url, body=None, headers=None, timeout=25):
    kunci = headers["Authorization"].split()[1]
    jalur = (url.removesuffix(URL), body["model"], kunci)
    badan.append(body)
    catat.append(jalur)
    assert timeout <= 25
    isi = jawab.get(jalur, "halo")
    isi = isi.pop(0) if isinstance(isi, list) else isi
    if isinstance(isi, tuple):
        h = email.message.Message()
        if len(isi) > 1:
            h["Retry-After"] = str(isi[1] or "")
        raise urllib.error.HTTPError(url, isi[0], "x", h, io.BytesIO(isi[2].encode()) if len(isi) > 2 else None)
    if callable(isi):
        isi = isi(body)
    if isinstance(isi, Exception):
        raise isi
    return isi if isinstance(isi, bytes) else json.dumps({"choices": [{"message": {"content": isi}}]}).encode()


def mulai(**j):
    catat.clear(), tidur.clear(), jawab.clear(), badan.clear(), ai._rest.clear(), ai._plain.clear()
    ai.last_error = ""
    cfg.update({"ai_keys": "k1,k2", "ai_url": A, "ai_model": "utama", "ai_backup": "cadang", "ai2_url": B, "ai2_model": "lain", "ai2_keys": "k9"})


U1, U2, C1, C2, L = (A, "utama", "k1"), (A, "utama", "k2"), (A, "cadang", "k1"), (A, "cadang", "k2"), (B, "lain", "k9")


def uji_urutan():
    mulai()
    assert ai.routes() == [U1, U2, C1, C2, L]
    cfg.update({"ai_backup": "", "ai2_url": ""})
    assert ai.routes() == [U1, U2], "tanpa cadangan, tidak ada layanan lain yang dipakai"


def uji_gangguan_sesaat_diulang():
    for e in ((500,), (503,), (529,), ConnectionResetError()):
        mulai()
        jawab[U1] = [e, "pulih"]
        assert ai.ask("x") == "pulih" and catat == [U1, U1] and len(tidur) == 1, (e, catat)
        assert .5 <= tidur[0] <= 1


def uji_pindah_setelah_habis():
    mulai()
    for r in (U1, U2):
        jawab[r] = (503,)
    assert ai.ask("x") == "halo" and catat == [U1, U1, U2, U2, C1], catat
    assert ai.state["model"] == "cadang" and "503" in ai.state["switched"]
    catat.clear()
    assert ai.ask("x") == "halo" and catat == [C1], "yang baru gagal diistirahatkan"
    catat.clear()
    jawab.clear()
    assert ai.ask("x", urgent=True) == "halo" and catat == [U1], "pertanyaan orang tetap mencoba model utama"


def uji_batas_kuota():
    mulai()
    jawab[U1] = [(429, 1), "pulih"]
    assert ai.ask("x") == "pulih" and tidur == [1.0], "Retry-After pendek ditunggu"
    mulai()
    jawab[U1] = (429, 120)
    assert ai.ask("x") == "halo" and catat == [U1, U2] and not tidur, "Retry-After panjang: langsung pindah"
    sisa = ai._rest[U1][0] - time.time()
    assert 115 < sisa <= 120, sisa


def uji_ditolak_tidak_diulang():
    mulai()
    jawab[U1] = (401,)
    assert ai.ask("x") == "halo" and catat == [U1, U2]
    jawab[U2] = (400,)
    catat.clear()
    assert ai.ask("x", urgent=True) == "halo" and catat == [U2, C2], "kunci yang ditolak tidak dicoba di model lain"
    assert not tidur


def uji_jawaban_rusak():
    mulai()
    jawab[U1], jawab[U2] = "", b'{"error": {"message": "sibuk"}}'
    jawab[C1] = b"<html>"
    assert ai.ask("x") == "halo" and catat == [U1, U2, U2, C1, C1, C2], catat
    mulai()
    jawab[U1] = "<think>belum selesai"
    assert ai.ask("x") == "halo" and catat == [U1, U2], "pikiran yang terpotong bukan jawaban"


def uji_semua_gagal():
    mulai()
    for r in (U1, U2, C1, C2, L):
        jawab[r] = (503,)
    assert ai.ask("x") == "" and len(catat) == 10 and "503" in ai.last_error
    assert ai.ask("x") == "" and len(catat) == 10, "semua istirahat: tidak ada yang dihubungi"
    db.x("INSERT INTO events(id,start,end,kind,label,level) VALUES('ai-1',?,?,'orang','Orang','waspada')", time.time() - 60, time.time() - 50)
    try:
        s = ai.question("siapa yang datang?")
        assert "sedang tidak menjawab" in s and "Orang [waspada]" in s, s
        assert "k1" not in s and "k9" not in s
    finally:
        db.x("DELETE FROM events WHERE id='ai-1'")


def uji_batas_waktu():
    mulai()
    jam = [1000.0]
    asli = ai.time
    class Jam:
        time = staticmethod(lambda: jam[0])
        sleep = staticmethod(lambda s: jam.__setitem__(0, jam[0] + s))
    def lambat(url, body=None, headers=None, timeout=25):
        catat.append(timeout)
        jam[0] += timeout
        raise TimeoutError
    ai.time, was, ai.http = Jam, ai.http, lambat
    try:
        assert ai.ask("x", budget=40) == "" and jam[0] - 1000 <= 40 and len(catat) >= 3, (jam, catat)
    finally:
        ai.time, ai.http = asli, was


def deepseek():
    mulai()
    cfg.update({"ai_keys": "k1", "ai_model": "deepseek-hemat:v4-flash", "ai_backup": "", "ai2_url": ""})
    return A, "deepseek-hemat:v4-flash", "k1"


def uji_deepseek_berpikir():
    """DeepSeek V4 berpikir dulu secara bawaan. Jatah katanya habis untuk berpikir, lalu jawabannya kosong."""
    d = deepseek()
    def layanan(body):
        mikir = (body.get("thinking") or {}).get("type") != "disabled"
        habis = mikir and body["max_tokens"] < 2000
        return json.dumps({"choices": [{"finish_reason": "length" if habis else "stop", "message": {"content": "" if habis else "mobil", "reasoning_content": "hmm" if mikir else None}}]}).encode()
    jawab[d] = layanan
    assert ai.ask("x", max_tokens=40) == "mobil" and catat == [d], "cukup satu panggilan"
    # layanan yang tidak kenal setelan itu: diulang tanpa setelan, lalu diberi jatah lebih besar, dan diingat
    deepseek()
    jawab[d] = lambda b: urllib.error.HTTPError("", 400, "x", None, None) if "thinking" in b else layanan(b)
    assert ai.ask("x", max_tokens=40) == "mobil" and catat == [d] * 3, catat
    badan.clear()
    assert ai.ask("x", max_tokens=40) == "mobil" and "thinking" not in badan[0]
    mulai()
    ai.ask("x")
    assert "thinking" not in badan[0], "model lain tidak dikirimi setelan DeepSeek"


def uji_deepseek_cadangan_bawaan():
    d = deepseek()
    assert [m for _, m, _ in ai.routes()] == ["deepseek-hemat:v4-flash", "deepseek-hemat:flash", "deepseek-hemat", "deepseek-hemat:fast", "deepseek-hemat:night"]
    jawab[d] = (404, None, '{"error":{"message":"model not found"}}')
    assert ai.ask("x") == "halo" and "model not found" in ai.state["switched"]


def uji_satu_permintaan_salah():
    """Satu permintaan yang ditolak tidak boleh mengubah cara memanggil model itu seterusnya."""
    d = deepseek()
    jawab[d] = (400,)
    assert ai.ask("x") == "halo" and not ai._plain and ai._rest[(d[0], d[1], "")][1] and ai._rest[(d[0], d[1], "")][0] < time.time() + 61
    jawab.clear(), badan.clear(), catat.clear()
    assert ai.ask("x", urgent=True) == "halo" and catat == [d] and "thinking" in badan[0]


def uji_periksa_deepseek():
    d = deepseek()
    assert ai.check() == (True, "deepseek-hemat:v4-flash menjawab") and len(catat) == 1
    jawab[d] = (402, None, '{"error":{"message":"saldo 0"}}')
    ok, teks = ai.check()
    assert ok and "saldo 0" in teks and "deepseek-hemat:flash menjawab" in teks, teks


def uji_lambat_pindah():
    """Seperti di laptop: model utama tidak menjawab sampai batas waktunya."""
    for e in (TimeoutError("timed out"), urllib.error.URLError(TimeoutError("timed out"))):
        d = deepseek()
        jawab[d] = e
        assert ai.ask("x", budget=15) == "halo" and catat == [d, (A, "deepseek-hemat:flash", "k1")] and "terlalu lama" in ai.state["switched"]
    for e, kata in ((socket.gaierror(11001, "x"), "tidak ditemukan"), (ssl.SSLCertVerificationError("x"), "jam laptop"), (ConnectionRefusedError(), "ditolak"), (ConnectionResetError(), "putus")):
        assert kata in ai._net(urllib.error.URLError(e))


def uji_sebab_jelas():
    d = deepseek()
    cfg.update({"ai_backup": d[1]})
    for kode, isi, kata in ((401, '{"error":{"message":"bad key k1"}}', "API key ditolak"), (402, '{"error":"Insufficient Balance"}', "saldo"), (403, "<html>blocked</html>", "akses ditolak")):
        ai._rest.clear()
        jawab[d] = (kode, None, isi)
        assert ai.ask("x") == "" and kata in ai.last_error and "k1" not in ai.last_error and "<html" not in ai.last_error, ai.last_error
    jawab.clear()
    assert ai.ask("x") == "", "pekerjaan latar menunggu"
    assert ai.ask("x", urgent=True) == "halo", "sesudah saldo diisi, pertanyaan orang langsung dicoba lagi"


def uji_periksa():
    mulai()
    jawab[U1] = jawab[U2] = (404,)
    ok, teks = ai.check()
    assert ok and "cadang dan lain menjawab" in teks and "utama gagal (HTTP 404)" in teks, teks
    cfg.update({"ai_keys": "", "ai2_keys": ""})
    assert ai.check() == (None, "belum diatur") and not ai.ready()


if __name__ == "__main__":
    ai.http = tiruan
    import types
    Waktu = types.SimpleNamespace(time=time.time, sleep=tidur.append, strftime=time.strftime, localtime=time.localtime)
    ai.time, gagal = Waktu, 0
    for nama, f in list(globals().items()):
        if nama.startswith("uji_") and callable(f):
            try:
                f()
                print("  OK  ", nama[4:], flush=True)
            except Exception:
                gagal += 1
                import traceback
                print("  GAGAL", nama[4:], flush=True)
                traceback.print_exc()
    print("SEMUA LOLOS" if not gagal else f"{gagal} GAGAL")
    sys.stdout.flush()
    import os
    os._exit(bool(gagal))
