"""Wizard setup berbasis web agar konfigurasi awal bisa diisi lewat browser HP/laptop tanpa mengetik di server."""
import asyncio
import re
import threading
import urllib.parse
import webbrowser
from fastapi import FastAPI, HTTPException, Response
from fastapi.responses import HTMLResponse
from pydantic import BaseModel
import uvicorn
import cek_kamera
import config as C

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
_preview = {"jpg": b""}
_server_ref = {"srv": None}


class CameraTestReq(BaseModel):
    rtsp_url: str


class SaveReq(BaseModel):
    rtsp_url: str
    detect_rtsp_url: str = ""
    web_user: str = "admin"
    web_pass: str
    retention_days: int = 7
    min_free_gb: float = 5.0
    telegram_token: str = ""
    telegram_chat_id: str = ""


def _clean(val: str) -> str:
    return val.replace("\r", "").replace("\n", "").strip()


@app.post("/api/test-camera")
async def test_camera(req: CameraTestReq):
    if C.is_configured():
        raise HTTPException(403, "Sudah terkonfigurasi.")
    rtsp = _clean(req.rtsp_url)
    res = await asyncio.to_thread(cek_kamera.probe_camera, rtsp, C.DATA / "tes_kamera.jpg", False)
    if not res["ok"]:
        return {"ok": False, "error": res["error"]}
    _preview["jpg"] = res.get("jpg", b"")
    return {
        "ok": True,
        "url": res["url"],
        "path": res["path"],
        "width": res["width"],
        "height": res["height"],
    }


@app.get("/api/preview.jpg")
def preview_jpg():
    if not _preview["jpg"]:
        raise HTTPException(404)
    return Response(content=_preview["jpg"], media_type="image/jpeg", headers={"Cache-Control": "no-store"})


@app.post("/api/save")
async def save_config(req: SaveReq):
    if C.is_configured():
        raise HTTPException(403, "Sudah terkonfigurasi.")
    rtsp = _clean(req.rtsp_url)
    detect_rtsp = _clean(req.detect_rtsp_url)
    web_user = _clean(req.web_user) or "admin"
    web_pass = _clean(req.web_pass)
    if not rtsp.lower().startswith("rtsp://"):
        raise HTTPException(400, "RTSP URL harus diawali rtsp://")
    if not web_pass or web_pass == "ganti-password-web-ini":
        raise HTTPException(400, "Isi password website yang kuat (jangan pakai password bawaan).")

    values = {
        "RTSP_URL": rtsp,
        "DETECT_RTSP_URL": detect_rtsp,
        "WEB_USER": web_user,
        "WEB_PASS": web_pass,
        "RETENTION_DAYS": str(max(1, int(req.retention_days))),
        "MIN_FREE_GB": str(max(0.5, float(req.min_free_gb))),
        "TELEGRAM_TOKEN": _clean(req.telegram_token),
        "TELEGRAM_CHAT_ID": _clean(req.telegram_chat_id),
    }
    C.update_env(values)

    def _stop():
        srv = _server_ref["srv"]
        if srv is not None:
            srv.should_exit = True

    threading.Timer(0.4, _stop).start()
    return {"ok": True}


SETUP_PAGE = r"""<!doctype html><html lang="id"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Setup Awal CCTV Satpam</title>
<style>
:root{--bg:#0f1115;--card:#181b22;--line:#2a303c;--tx:#e8eaf0;--mut:#95a0b5;--ac:#3b82f6;--ok:#22c55e;--bad:#ef4444}
@media(prefers-color-scheme:light){:root{--bg:#f4f5f8;--card:#fff;--line:#dfe2ea;--tx:#161a22;--mut:#667085}}
*{box-sizing:border-box}body{margin:0;font-family:system-ui,Segoe UI,sans-serif;background:var(--bg);color:var(--tx);padding:16px}
.wrap{max-width:560px;margin:12px auto;background:var(--card);border:1px solid var(--line);border-radius:14px;padding:20px}
h1{font-size:20px;margin:0 0 6px}p.sub{margin:0 0 18px;font-size:13px;color:var(--mut);line-height:1.5}
h2{font-size:14px;margin:18px 0 8px;padding-top:14px;border-top:1px solid var(--line)}
label{display:block;font-size:13px;margin:10px 0 4px;color:var(--mut)}
input[type=text],input[type=password],input[type=number]{width:100%;padding:10px 12px;border-radius:8px;border:1px solid var(--line);background:var(--bg);color:var(--tx);font:inherit}
.row{display:grid;grid-template-columns:1fr 1fr;gap:10px}
.chk{display:flex;align-items:center;gap:8px;font-size:13px;margin-top:10px;cursor:pointer}
.btns{display:flex;gap:10px;margin-top:16px;flex-wrap:wrap}
button{padding:10px 16px;border-radius:9px;border:1px solid var(--line);background:var(--bg);color:var(--tx);font:inherit;font-weight:600;cursor:pointer}
button.pri{background:var(--ac);border-color:var(--ac);color:#fff;flex:1}
button:disabled{opacity:.6;cursor:wait}
.msg{margin-top:12px;padding:10px 12px;border-radius:8px;font-size:13px;display:none;line-height:1.4}
.msg.ok{display:block;background:#22c55e22;border:1px solid var(--ok);color:var(--ok)}
.msg.bad{display:block;background:#ef444422;border:1px solid var(--bad);color:var(--bad)}
#prev{width:100%;border-radius:10px;margin-top:10px;display:none;background:#000}
details{margin-top:14px;border-top:1px solid var(--line);padding-top:10px}
summary{cursor:pointer;font-size:13px;font-weight:600;color:var(--mut)}
</style></head><body>
<div class="wrap">
<h1>Setup Awal CCTV Satpam</h1>
<p class="sub">Isi pengaturan kamera &amp; password sekali ini lewat browser HP atau laptop. Setelah disimpan, sistem CCTV akan langsung menyala otomatis.</p>

<div class="row">
  <div><label>IP Kamera (EZVIZ)</label><input id="ip" type="text" placeholder="192.168.1.3" value="IP_INIT"></div>
  <div><label>Kode Verifikasi (stiker kamera)</label><input id="kode" type="text" placeholder="ABCDEF" value="KODE_INIT"></div>
</div>
<label class="chk"><input id="sub" type="checkbox" SUB_CHK> Gunakan sub-stream untuk deteksi (lebih ringan di laptop lama)</label>

<label>RTSP URL Lengkap (otomatis terisi dari IP &amp; kode di atas)</label>
<input id="rtsp" type="text" value="RTSP_INIT">
<div id="detect_wrap" style="display:SUB_DISP"><label>Detect RTSP URL (Sub-stream)</label><input id="detect_rtsp" type="text" value="DETECT_INIT"></div>

<div class="btns"><button type="button" id="btn_test">Tes Koneksi Kamera</button></div>
<div id="test_msg" class="msg"></div>
<img id="prev" alt="Preview kamera">

<h2>Login Dashboard Web</h2>
<div class="row">
  <div><label>Username</label><input id="user" type="text" value="WEB_USER_INIT"></div>
  <div><label>Password Website (wajib diisi)</label><input id="pass" type="password" placeholder="Buat password kuat"></div>
</div>

<details>
  <summary>Pengaturan Tambahan &amp; Telegram (Opsional)</summary>
  <div class="row">
    <div><label>Simpan Rekaman (Hari)</label><input id="ret" type="number" min="1" value="RET_INIT"></div>
    <div><label>Minimal Disk Kosong (GB)</label><input id="free" type="number" min="1" step="0.5" value="FREE_INIT"></div>
  </div>
  <label>Telegram Bot Token (opsional)</label><input id="tg_tok" type="text" placeholder="123456:ABC..." value="TG_TOK_INIT">
  <label>Telegram Chat ID (opsional)</label><input id="tg_chat" type="text" placeholder="987654321" value="TG_CHAT_INIT">
</details>

<div class="btns"><button type="button" class="pri" id="btn_save">Simpan &amp; Jalankan CCTV</button></div>
<div id="save_msg" class="msg"></div>
</div>
<script>
const $=i=>document.getElementById(i);
function buildRtsp(){
  const ip=$('ip').value.trim(), kode=$('kode').value.trim();
  if(ip&&kode){
    $('rtsp').value=`rtsp://admin:${kode}@${ip}:554/h264_stream`;
    if($('sub').checked)$('detect_rtsp').value=`rtsp://admin:${kode}@${ip}:554/h264/ch1/sub/av_stream`;
  }
}
$('ip').oninput=buildRtsp;$('kode').oninput=buildRtsp;
$('sub').onchange=()=>{
  $('detect_wrap').style.display=$('sub').checked?'block':'none';
  if($('sub').checked)buildRtsp();else $('detect_rtsp').value='';
};
$('btn_test').onclick=async()=>{
  const b=$('btn_test'),m=$('test_msg'),p=$('prev');
  b.disabled=true;b.textContent='Mengetes...';m.className='msg';p.style.display='none';
  try{
    const r=await fetch('/api/test-camera',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({rtsp_url:$('rtsp').value})});
    const d=await r.json();
    if(d.ok){
      $('rtsp').value=d.url;
      m.className='msg ok';m.textContent=`Berhasil! Resolusi ${d.width}x${d.height} (path: ${d.path})`;
      p.src='/api/preview.jpg?'+Date.now();p.style.display='block';
    }else{m.className='msg bad';m.textContent=d.error||'Gagal terhubung ke kamera.';}
  }catch(e){m.className='msg bad';m.textContent='Gagal menghubungi server setup.';}
  b.disabled=false;b.textContent='Tes Koneksi Kamera';
};
$('btn_save').onclick=async()=>{
  const b=$('btn_save'),m=$('save_msg');
  b.disabled=true;m.className='msg';
  try{
    const r=await fetch('/api/save',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({
      rtsp_url:$('rtsp').value,detect_rtsp_url:$('sub').checked?$('detect_rtsp').value:'',
      web_user:$('user').value,web_pass:$('pass').value,
      retention_days:+$('ret').value||7,min_free_gb:+$('free').value||5,
      telegram_token:$('tg_tok').value,telegram_chat_id:$('tg_chat').value
    })});
    const d=await r.json();
    if(r.ok&&d.ok){
      m.className='msg ok';m.textContent='Tersimpan! Menyalakan perekam, detektor, dan dashboard... Halaman akan dimuat ulang.';
      setTimeout(function waitReady(){fetch('/api/status').then(x=>{if(x.status===401||x.ok)location.reload();else setTimeout(waitReady,1000)}).catch(()=>setTimeout(waitReady,1000))},2000);
      return;
    }
    m.className='msg bad';m.textContent=d.detail||'Gagal menyimpan konfigurasi.';
  }catch(e){m.className='msg bad';m.textContent='Error jaringan saat menyimpan.';}
  b.disabled=false;
};
</script></body></html>"""


def _html_esc(s: str) -> str:
    return (s.replace("&", "&amp;").replace('"', "&quot;").replace("<", "&lt;").replace(">", "&gt;"))


@app.get("/", response_class=HTMLResponse)
def setup_index():
    rtsp_init = "" if "KODE_VERIFIKASI" in C.RTSP else C.RTSP
    detect_init = "" if C.DETECT_RTSP == C.RTSP else C.DETECT_RTSP
    u = urllib.parse.urlsplit(rtsp_init) if rtsp_init else None
    mapping = {
        "IP_INIT": _html_esc((u.hostname or "") if u else ""),
        "KODE_INIT": _html_esc((u.password or "") if u else ""),
        "SUB_CHK": "checked" if detect_init else "",
        "SUB_DISP": "block" if detect_init else "none",
        "RTSP_INIT": _html_esc(rtsp_init),
        "DETECT_INIT": _html_esc(detect_init),
        "WEB_USER_INIT": _html_esc(C.WEB_USER),
        "RET_INIT": str(C.RETENTION_DAYS),
        "FREE_INIT": str(C.MIN_FREE_GB),
        "TG_TOK_INIT": _html_esc(C.TG_TOKEN),
        "TG_CHAT_INIT": _html_esc(C.TG_CHAT),
    }
    pattern = re.compile("|".join(re.escape(k) for k in mapping))
    return pattern.sub(lambda m: mapping[m.group(0)], SETUP_PAGE)


def run_setup(port: int | None = None):
    p = port or C.WEB_PORT
    ips = C.lan_ips()
    print("\n====================================================", flush=True)
    print("  SETUP AWAL CCTV (belum ada konfigurasi .env)", flush=True)
    print("  Buka alamat berikut di browser HP atau laptop:", flush=True)
    for ip in ips:
        print(f"    -> http://{ip}:{p}", flush=True)
    print(f"    -> http://127.0.0.1:{p}", flush=True)
    print("====================================================\n", flush=True)

    threading.Timer(1.0, lambda: webbrowser.open(f"http://127.0.0.1:{p}")).start()
    cfg = uvicorn.Config(app, host="0.0.0.0", port=p, log_level="warning")
    srv = uvicorn.Server(cfg)
    _server_ref["srv"] = srv
    srv.run()
