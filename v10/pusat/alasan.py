"""Penjelasan tiap peringatan: apa yang terlihat, seberapa yakin, dan kenapa dianggap penting."""
from __future__ import annotations

from .profile import describe

WHY = {
    "masuk zona bahaya": "Masuk ke area yang kamu tandai sebagai zona bahaya",
    "saat siaga": "Mode siaga sedang aktif dan orangnya tidak dikenal",
    "jam rawan": "Terjadi di jam rawan, saat rumah biasanya sepi",
    "mondar-mandir": "Bolak-balik di tempat yang sama",
    "berlama-lama di lokasi": "Tetap di tempat lebih lama dari batas yang diatur",
    "lama di dekat kendaraan parkir": "Lama berada di dekat kendaraan yang parkir",
    "jongkok di tempat rawan": "Jongkok di dekat kendaraan atau di jam rawan",
    "wajah tidak dikenal": "Wajahnya terlihat dan tidak cocok dengan orang rumah",
    "jam yang biasanya sepi": "Di jam ini biasanya tidak ada orang",
    "diduga memanjat": "Gerakannya seperti sedang memanjat",
    "diduga mengintip": "Gerakannya seperti sedang mengintip",
    "diduga berkelahi": "Gerakannya seperti perkelahian",
    "diduga bersembunyi": "Gerakannya seperti sedang bersembunyi",
    "menoleh ke kiri dan kanan berkali-kali": "Menoleh ke kiri dan kanan berkali-kali",
    "memegang pintu atau pagar": "Tangannya menyentuh pintu atau pagar",
    "memegang kendaraan parkir": "Tangannya menyentuh kendaraan yang parkir",
    "mengikuti orang lain": "Berjalan mengikuti orang lain",
    "pakaian mirip muncul berkali-kali hari ini": "Orang dengan pakaian mirip sudah beberapa kali muncul hari ini",
    "orang jatuh": "Orangnya terjatuh dan mungkin butuh bantuan",
    "berlari": "Orangnya berlari",
    "ramai": "Jumlah orang melebihi batas yang diatur",
    "parkir di area terlarang": "Kendaraan berhenti di area dilarang parkir",
    "salah arah": "Bergerak melawan arah garis yang kamu buat",
    "diambil orang yang tidak dikenal": "Barang diambil orang yang tidak dikenal",
    "diduga membawa pisau": "Terlihat benda yang mirip pisau",
    "diduga membawa gunting": "Terlihat benda yang mirip gunting",
    "diduga membawa tongkat": "Terlihat benda yang mirip tongkat",
}


def why(reason: str) -> str:
    return WHY.get(reason) or reason[:1].upper() + reason[1:]


def certainty(e: dict) -> str:
    """Kalimat keyakinan. Kosong untuk kejadian yang tidak dinilai model gambar."""
    n = round(e.get("sure") or 0)
    if not n:
        return ""
    word = "Sangat yakin" if n >= 85 else "Cukup yakin" if n >= 60 else "Kurang yakin"
    return f"{word}, {n}%" + (", sudah diperiksa dua kali" if e.get("twice") else "")


def explain(e: dict) -> dict:
    return {"seen": describe(e.get("profile") or {}) or f"{e['label']} terlihat", "sure": certainty(e), "why": [why(r) for r in e.get("reasons") or []]}
