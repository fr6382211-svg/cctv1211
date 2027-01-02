"""Rakit aplikasi Android tanpa Android Studio.

python v10/android/bangun.py --android android-15.jar --sumber android-14.jar --r8 r8.jar --vlc libvlc-all.aar --kunci kunci.jks --sandi-file sandi.txt --hasil CCTV-Satpam.apk

android-15.jar dan android-14.jar: org.robolectric:android-all dari Maven Central (aapt2 dari Ubuntu belum bisa membaca sumber daya versi 15).
r8.jar: storage.googleapis.com/r8-releases. libvlc-all.aar: org.videolan.android:libvlc-all 3.7.8 dari Maven Central.
Butuh JDK 17+, aapt2, zipalign, apksigner, dan llvm-strip di PATH. Kunci tanda tangan TIDAK boleh masuk repo:
Android hanya mau memperbarui aplikasi yang ditandatangani kunci yang sama.

Filenya puluhan MB, jadi tidak disimpan di cabang v10. Unggah ke cabang aplikasi-android dengan nama CCTV-Satpam.apk, lalu jalankan
python v10/android/bangun.py --catat CCTV-Satpam.apk --commit <id commit di cabang itu>"""
from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import re
import shutil
import subprocess
import tempfile
import zipfile

HERE = pathlib.Path(__file__).resolve().parent
WEB = HERE.parent / "pusat" / "web"
UI = ("index.html", "app.js", "style.css", "icon.svg", "huruf.ttf", "judul.ttf")


def run(*cmd):
    subprocess.run([str(c) for c in cmd], check=True)


def main():
    ap = argparse.ArgumentParser()
    for k in ("--android", "--sumber", "--r8", "--vlc", "--kunci", "--sandi-file", "--hasil", "--catat"):
        ap.add_argument(k, type=pathlib.Path)
    ap.add_argument("--commit")
    a = ap.parse_args()
    v = json.loads((HERE / "versi.json").read_text(encoding="utf-8"))
    if a.catat:
        raw = a.catat.read_bytes()
        (WEB / "aplikasi.json").write_text(json.dumps({**v, "bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest(), "commit": a.commit}) + "\n", encoding="utf-8")
        return
    ui = re.search(r'VERSION = "([\d.]+)"', (WEB.parent / "__init__.py").read_text(encoding="utf-8"))[1]
    with tempfile.TemporaryDirectory() as t:
        t = pathlib.Path(t)
        info = t / "gen" / "BuildInfo.java"
        info.parent.mkdir()
        info.write_text(f'package id.cctvsatpam.app;\n\nfinal class BuildInfo {{\n    static final int CODE = {v["code"]};\n    static final String NAME = "{v["name"]}", UI = "{ui}";\n}}\n', encoding="utf-8")
        run("aapt2", "compile", "--dir", HERE / "res", "-o", t / "res.zip")
        run("aapt2", "link", "-I", a.sumber, "--manifest", HERE / "AndroidManifest.xml", "--java", t / "gen", "--version-code", v["code"], "--version-name", v["name"], "--min-sdk-version", "26", "--target-sdk-version", "34", "-o", t / "base.apk", t / "res.zip")
        with zipfile.ZipFile(a.vlc) as z:
            z.extractall(t / "vlc")
        src = [*(HERE / "src").rglob("*.java"), *(t / "gen").rglob("*.java")]
        (t / "kelas").mkdir()
        run("javac", "-nowarn", "-encoding", "UTF-8", "--release", "8", "-Xlint:-options", "-classpath", f"{a.android}:{t / 'vlc' / 'classes.jar'}", "-d", t / "kelas", *src)
        (t / "dex").mkdir()
        run("java", "-cp", a.r8, "com.android.tools.r8.D8", "--release", "--min-api", "26", "--lib", a.android, "--lib", pathlib.Path(shutil.which("java")).resolve().parents[1], "--output", t / "dex", t / "vlc" / "classes.jar", *(t / "kelas").rglob("*.class"))
        with zipfile.ZipFile(t / "base.apk", "a", zipfile.ZIP_DEFLATED) as z:
            z.write(t / "dex" / "classes.dex", "classes.dex")
            for n in UI:
                z.write(WEB / n, "assets/ui/" + n)
            z.write(HERE / "lisensi-vlc.txt", "assets/lisensi-vlc.txt")
            for abi in ("arm64-v8a", "armeabi-v7a"):      # semua HP Android yang masih dipakai
                for so in sorted((t / "vlc" / "jni" / abi).glob("*.so")):
                    run("llvm-strip", "--strip-unneeded", so)
                    z.write(so, f"lib/{abi}/{so.name}", compresslevel=9)
        run("zipalign", "-f", "-p", "4", t / "base.apk", t / "rata.apk")
        out = a.hasil
        run("apksigner", "sign", "--ks", a.kunci, "--ks-pass", f"file:{a.sandi_file}", "--out", t / "jadi.apk", t / "rata.apk")
        run("apksigner", "verify", "--min-sdk-version", "26", t / "jadi.apk")
        out.write_bytes((t / "jadi.apk").read_bytes())
    print(out, out.stat().st_size, "byte, versi", v["name"])


if __name__ == "__main__":
    main()
