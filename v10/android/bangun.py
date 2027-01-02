"""Rakit aplikasi Android tanpa Android Studio. Hasilnya masuk ke v10/pusat/web dan dikirim server ke HP.

python v10/android/bangun.py --android android-15.jar --sumber android-14.jar --r8 r8.jar --kunci kunci.jks --sandi-file sandi.txt

android-15.jar dan android-14.jar: org.robolectric:android-all dari Maven Central (aapt2 dari Ubuntu belum bisa membaca sumber daya versi 15).
r8.jar: storage.googleapis.com/r8-releases. Butuh JDK 17+, aapt2, zipalign, dan apksigner di PATH. Kunci tanda tangan TIDAK boleh masuk repo:
Android hanya mau memperbarui aplikasi yang ditandatangani kunci yang sama."""
from __future__ import annotations

import argparse
import json
import pathlib
import shutil
import subprocess
import tempfile
import zipfile

HERE = pathlib.Path(__file__).resolve().parent
WEB = HERE.parent / "pusat" / "web"


def run(*cmd):
    subprocess.run([str(c) for c in cmd], check=True)


def main():
    ap = argparse.ArgumentParser()
    for k in ("--android", "--sumber", "--r8", "--kunci", "--sandi-file"):
        ap.add_argument(k, required=True, type=pathlib.Path)
    a = ap.parse_args()
    v = json.loads((HERE / "versi.json").read_text(encoding="utf-8"))
    with tempfile.TemporaryDirectory() as t:
        t = pathlib.Path(t)
        info = t / "gen" / "BuildInfo.java"
        info.parent.mkdir()
        info.write_text(f'package id.cctvsatpam.app;\n\nfinal class BuildInfo {{\n    static final int CODE = {v["code"]};\n    static final String NAME = "{v["name"]}";\n}}\n', encoding="utf-8")
        run("aapt2", "compile", "--dir", HERE / "res", "-o", t / "res.zip")
        run("aapt2", "link", "-I", a.sumber, "--manifest", HERE / "AndroidManifest.xml", "--java", t / "gen", "--version-code", v["code"], "--version-name", v["name"], "--min-sdk-version", "26", "--target-sdk-version", "34", "-o", t / "base.apk", t / "res.zip")
        src = [*(HERE / "src").rglob("*.java"), *(t / "gen").rglob("*.java")]
        (t / "kelas").mkdir()
        run("javac", "-nowarn", "-encoding", "UTF-8", "--release", "8", "-Xlint:-options", "-classpath", a.android, "-d", t / "kelas", *src)
        (t / "dex").mkdir()
        run("java", "-cp", a.r8, "com.android.tools.r8.D8", "--release", "--min-api", "26", "--lib", a.android, "--lib", pathlib.Path(shutil.which("java")).resolve().parents[1], "--output", t / "dex", *(t / "kelas").rglob("*.class"))
        with zipfile.ZipFile(t / "base.apk", "a", zipfile.ZIP_DEFLATED) as z:
            z.write(t / "dex" / "classes.dex", "classes.dex")
        run("zipalign", "-f", "-p", "4", t / "base.apk", t / "rata.apk")
        out = WEB / "aplikasi.apk"
        run("apksigner", "sign", "--ks", a.kunci, "--ks-pass", f"file:{a.sandi_file}", "--out", t / "jadi.apk", t / "rata.apk")
        run("apksigner", "verify", "--min-sdk-version", "26", t / "jadi.apk")
        out.write_bytes((t / "jadi.apk").read_bytes())
    (WEB / "aplikasi.json").write_text(json.dumps(v) + "\n", encoding="utf-8")
    print(out, out.stat().st_size, "byte, versi", v["name"])


if __name__ == "__main__":
    main()
