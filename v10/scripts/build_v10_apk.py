"""Build APK Android Standalone CCTV Satpam v10 (membundel frontend Svelte 5 + TypeScript)."""
from __future__ import annotations

import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
DIST = ROOT / "v10" / "frontend" / "dist"


def make_standalone_html() -> pathlib.Path:
    gi = ROOT / ".gitignore"
    txt = gi.read_text(encoding="utf-8") if gi.is_file() else ""
    if "v10/frontend/node_modules/" not in txt:
        gi.write_text(txt.rstrip() + "\nv10/frontend/node_modules/\n", encoding="utf-8")

    html = (DIST / "index.html").read_text(encoding="utf-8")
    css = next((DIST / "assets").glob("*.css")).read_text(encoding="utf-8")
    js = next((DIST / "assets").glob("*.js")).read_text(encoding="utf-8")
    html = re.sub(r'<link[^>]+rel="stylesheet"[^>]*>', lambda _: f"<style>{css}</style>", html)
    html = re.sub(r'<script[^>]+type="module"[^>]*></script>', lambda _: f'<script type="module">{js}</script>', html)
    out = DIST / "standalone.html"
    out.write_text(html, encoding="utf-8")
    print(f"[v10-apk] standalone.html generated ({len(html):,} bytes)")
    return out


def build_apk():
    standalone = make_standalone_html()
    scratch = pathlib.Path(r"C:\Users\ASUS\.gemini\antigravity\brain\fe8cb24e-5d41-4c47-947d-f9b63228355e\scratch")
    sys.path.insert(0, str(scratch))
    sys.path.insert(0, str(ROOT))
    import build_android_apk as builder
    import web_ui

    html_txt = standalone.read_text(encoding="utf-8")
    # Inject Svelte 5 standalone bundle into APK assets (both app.html and login.html)
    web_ui.DASHBOARD_HTML = html_txt
    web_ui.LOGIN_HTML = html_txt
    builder.MANIFEST_XML = builder.MANIFEST_XML.replace('android:versionCode="10"', 'android:versionCode="11"').replace('android:versionName="9.0"', 'android:versionName="10.0"')
    builder.OUT_APK = ROOT / "v10" / "CCTV-Satpam-v10.apk"
    builder.build_apk()


if __name__ == "__main__":
    build_apk()
