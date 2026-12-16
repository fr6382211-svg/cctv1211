"""Antarmuka Web & PWA Mobile-First CCTV Satpam: Login glassmorphic, Bottom Navigation 5-tab,
Live Command Center, Kejadian AI, Galeri Terpadu (24J/Klip/Foto), Analitik, Scan Kamera, & Bridge Android."""

ICON_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">'
    '<defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1">'
    '<stop offset="0%" stop-color="#3b82f6"/><stop offset="100%" stop-color="#6366f1"/>'
    '</linearGradient></defs>'
    '<rect width="64" height="64" rx="16" fill="url(#g)"/>'
    '<path d="M16 25a4 4 0 0 1 4-4h4l3-4h10l3 4h4a4 4 0 0 1 4 4v18a4 4 0 0 1-4 4H20a4 4 0 0 1-4-4V25z" '
    'fill="none" stroke="#fff" stroke-width="3.2" stroke-linejoin="round"/>'
    '<circle cx="32" cy="34" r="7" fill="none" stroke="#fff" stroke-width="3.2"/>'
    '<circle cx="43.5" cy="26.5" r="2.6" fill="#10b981"/>'
    '</svg>'
)

SW_JS = r"""const CACHE='cctv-satpam-v6';
self.addEventListener('install',e=>{self.skipWaiting()});
self.addEventListener('activate',e=>{e.waitUntil(self.clients.claim())});
self.addEventListener('fetch',e=>{
  if(e.request.method!=='GET')return;
  const u=new URL(e.request.url);
  if(u.pathname==='/manifest.webmanifest'||u.pathname==='/icon.svg'){
    e.respondWith(caches.open(CACHE).then(c=>c.match(e.request).then(r=>r||fetch(e.request).then(res=>{c.put(e.request,res.clone());return res}))));
  }
});
self.addEventListener('notificationclick',e=>{
  e.notification.close();
  e.waitUntil(self.clients.matchAll({type:'window',includeUncontrolled:true}).then(cs=>{
    for(const c of cs){if('focus' in c)return c.focus();}
    if(self.clients.openWindow)return self.clients.openWindow('/');
  }));
});
"""

LOGIN_HTML = r"""<!doctype html><html lang="id"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="theme-color" content="#070a0f">
<link rel="manifest" href="/manifest.webmanifest">
<link rel="icon" href="/icon.svg" type="image/svg+xml">
<title>Masuk - CCTV Satpam</title>
<style>
:root{
  --bg:#070a0f;--card:rgba(16,22,34,.86);--surf:#141c2c;--line:rgba(148,163,184,.16);
  --tx:#f1f5f9;--mut:#8b9bb4;--ac:#3b82f6;--ac2:#6366f1;--bad:#ef4444;--ok:#10b981;
}
[data-theme="light"]{
  --bg:#f1f5f9;--card:rgba(255,255,255,.94);--surf:#f8fafc;--line:#e2e8f0;
  --tx:#0f172a;--mut:#64748b;--ac:#2563eb;--ac2:#4f46e5;
}
*{box-sizing:border-box;-webkit-tap-highlight-color:transparent}
body{
  margin:0;min-height:100dvh;display:grid;place-items:center;
  padding:max(20px,env(safe-area-inset-top)) 18px max(24px,env(safe-area-inset-bottom));
  font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;color:var(--tx);
  background:
    radial-gradient(640px 420px at 12% -8%,rgba(59,130,246,.24),transparent 62%),
    radial-gradient(560px 420px at 95% 108%,rgba(99,102,241,.22),transparent 62%),
    var(--bg);
}
.box{
  width:100%;max-width:410px;background:var(--card);border:1px solid var(--line);
  border-radius:28px;padding:30px 24px 26px;backdrop-filter:blur(18px);
  box-shadow:0 24px 64px rgba(0,0,0,.42);animation:rise .45s cubic-bezier(.2,.8,.2,1) both;
}
@keyframes rise{from{opacity:0;transform:translateY(16px) scale(.98)}to{opacity:1;transform:none}}
.head{display:flex;flex-direction:column;align-items:center;text-align:center;gap:12px;margin-bottom:24px}
.logo{
  width:72px;height:72px;border-radius:22px;display:grid;place-items:center;color:#fff;
  background:linear-gradient(135deg,var(--ac),var(--ac2));
  box-shadow:0 14px 36px rgba(59,130,246,.38),inset 0 1px 1px rgba(255,255,255,.35);
}
.badge-pill{
  display:inline-flex;align-items:center;gap:6px;padding:4px 10px;border-radius:999px;
  font-size:11px;font-weight:700;letter-spacing:.4px;text-transform:uppercase;
  color:var(--ac);background:rgba(59,130,246,.12);border:1px solid rgba(59,130,246,.25);
}
h1{margin:0;font-size:24px;font-weight:800;letter-spacing:-.3px}
p.sub{margin:0;font-size:13.5px;color:var(--mut);line-height:1.45}
.fg{margin-bottom:14px}
label{display:block;font-size:12px;font-weight:700;color:var(--mut);margin-bottom:6px;letter-spacing:.2px}
.inp-wrap{position:relative;display:flex;align-items:center}
.inp-ico{position:absolute;left:13px;color:var(--mut);pointer-events:none;display:grid;place-items:center}
input{
  width:100%;padding:14px 14px 14px 42px;border-radius:14px;border:1px solid var(--line);
  background:var(--surf);color:var(--tx);font:inherit;font-size:16px;transition:.16s;
}
input:focus{outline:none;border-color:var(--ac);box-shadow:0 0 0 3px rgba(59,130,246,.2)}
.pw input{padding-right:48px}
.eye{
  position:absolute;right:5px;width:40px;height:40px;border:0;border-radius:11px;
  background:transparent;color:var(--mut);display:grid;place-items:center;cursor:pointer;
}
.eye:hover{color:var(--tx);background:rgba(148,163,184,.12)}
.submit{
  width:100%;margin-top:8px;padding:15px;border:0;border-radius:14px;color:#fff;
  font:inherit;font-size:15.5px;font-weight:700;cursor:pointer;
  background:linear-gradient(135deg,var(--ac),var(--ac2));
  box-shadow:0 10px 26px rgba(59,130,246,.35);transition:transform .14s,opacity .14s;
}
.submit:active{transform:scale(.98)}.submit:disabled{opacity:.65;cursor:wait}
.msg{margin-top:14px;padding:11px 13px;border-radius:12px;font-size:13px;font-weight:500;display:none}
.msg.bad{display:block;background:rgba(239,68,68,.14);border:1px solid rgba(239,68,68,.45);color:#fca5a5}
[data-theme="light"] .msg.bad{color:#b91c1c}
.msg.ok{display:block;background:rgba(16,185,129,.14);border:1px solid rgba(16,185,129,.45);color:#6ee7b7}
.foot-btn{
  display:flex;align-items:center;justify-content:center;gap:8px;width:100%;margin-top:14px;
  padding:12px;border-radius:14px;border:1px solid var(--line);background:var(--surf);
  color:var(--tx);text-decoration:none;font:inherit;font-size:13.5px;font-weight:600;cursor:pointer;
}
.foot-btn:hover{border-color:var(--ac)}
</style></head><body>
<div class="box">
  <div class="head">
    <div class="logo">
      <svg width="34" height="34" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M23 19a2 2 0 0 1-2 2H3a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h4l2-3h6l2 3h4a2 2 0 0 1 2 2z"/><circle cx="12" cy="13" r="4"/></svg>
    </div>
    <span class="badge-pill" id="login-ver-pill">Keamanan Rumah AI · v6.0 Standalone</span>
    <div><h1 id="title">CCTV Satpam</h1><p class="sub" id="sub">Memeriksa status autentikasi...</p></div>
  </div>
  <form id="f">
    <div class="fg">
      <label id="lbl-user" for="email">Email</label>
      <div class="inp-wrap">
        <span class="inp-ico"><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M4 4h16c1.1 0 2 .9 2 2v12c0 1.1-.9 2-2 2H4c-1.1 0-2-.9-2-2V6c0-1.1.9-2 2-2z"/><polyline points="22,6 12,13 2,6"/></svg></span>
        <input id="email" type="email" autocomplete="username" placeholder="cctv@fathur.id" required>
      </div>
    </div>
    <div class="fg">
      <label for="pass">Password</label>
      <div class="inp-wrap pw">
        <span class="inp-ico"><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="3" y="11" width="18" height="11" rx="2" ry="2"/><path d="M7 11V7a5 5 0 0 1 10 0v4"/></svg></span>
        <input id="pass" type="password" autocomplete="current-password" placeholder="Masukkan password" required>
        <button type="button" class="eye" id="eye" aria-label="Lihat password">
          <svg width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z"/><circle cx="12" cy="12" r="3"/></svg>
        </button>
      </div>
    </div>
    <button class="submit" id="btn" type="submit">Masuk ke Dashboard</button>
  </form>
  <a class="foot-btn" id="apk-login" href="/CCTV-Satpam.apk" download="CCTV-Satpam.apk">
    <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="7 10 12 15 17 10"/><line x1="12" y1="15" x2="12" y2="3"/></svg>
    <span>Unduh Aplikasi Android v6.0 Standalone (.apk)</span>
  </a>
  <button type="button" class="foot-btn" id="srv-login" style="display:none">
    <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="2" y="2" width="20" height="8" rx="2"/><rect x="2" y="14" width="20" height="8" rx="2"/><line x1="6" y1="6" x2="6.01" y2="6"/><line x1="6" y1="18" x2="6.01" y2="18"/></svg>
    <span id="srv-login-lbl">Ganti Server (Cloud / Wi-Fi LAN)</span>
  </button>
  <div class="msg" id="msg"></div>
</div>
<script>
const IS_STANDALONE=location.hostname==='app.cctvsatpam.local';
if(!IS_STANDALONE&&'serviceWorker' in navigator)navigator.serviceWorker.register('/sw.js').catch(()=>{});
const $=i=>document.getElementById(i);
const savedT=localStorage.getItem('cctv_theme')||(matchMedia('(prefers-color-scheme:light)').matches?'light':'dark');
document.documentElement.setAttribute('data-theme',savedT);
if(window.AndroidBridge&&AndroidBridge.setTheme)try{AndroidBridge.setTheme(savedT==='light')}catch{}
const isApk=IS_STANDALONE||navigator.userAgent.includes('CCTVSatpamAndroid')||!!window.AndroidBridge;
function getApiBase(){
  if(!IS_STANDALONE)return '';
  try{if(window.AndroidBridge&&AndroidBridge.getServerUrl){const u=(AndroidBridge.getServerUrl()||'').trim().replace(/\/+$/,'');if(u)return u}}catch{}
  return (localStorage.getItem('cctv_server_url')||'https://cctv1211.vercel.app').replace(/\/+$/,'');
}
const API_BASE=getApiBase();
if(isApk){
  $('apk-login').style.display='none';
  if(window.AndroidBridge&&AndroidBridge.openServerSettings){
    $('srv-login').style.display='flex';
    $('srv-login-lbl').textContent='Server: '+API_BASE.replace(/^https?:\/\//,'')+' (Ganti)';
    $('srv-login').onclick=()=>AndroidBridge.openServerSettings();
  }
}
const savedEmail=localStorage.getItem('cctv_email')||'';
if(savedEmail)$('email').value=savedEmail;
$('eye').onclick=()=>{
  const p=$('pass');
  p.type=p.type==='password'?'text':'password';
  $('eye').style.color=p.type==='text'?'var(--ac)':'var(--mut)';
};
let mode='login',useSupa=true;
fetch(API_BASE+'/api/auth/state').then(r=>r.json()).then(st=>{
  useSupa=!!st.supabase;
  if(!useSupa){
    $('lbl-user').textContent='Username';
    $('email').type='text';$('email').placeholder='admin';
    $('sub').textContent='Login lokal CCTV Satpam';
  }else if(st.needs_admin){
    mode='bootstrap';
    $('title').textContent='Buat Akun Pemilik';
    $('sub').textContent='Daftarkan email & password sekali ini untuk mengamankan CCTV.';
    $('btn').textContent='Buat Akun & Masuk';
  }else{
    $('sub').textContent=IS_STANDALONE?'Aplikasi Standalone siap · Masuk untuk memantau kamera':'Pantau rumah, rekaman 24 jam & peringatan AI';
  }
}).catch(()=>{$('sub').textContent=IS_STANDALONE?'Server '+API_BASE.replace(/^https?:\/\//,'')+' belum terjangkau — cek internet atau ganti ke IP LAN':'Masuk untuk memantau kamera rumah'});
$('f').onsubmit=async e=>{
  e.preventDefault();const b=$('btn'),m=$('msg');
  b.disabled=true;b.textContent='Memproses...';m.className='msg';
  const ep=API_BASE+(mode==='bootstrap'?'/api/auth/bootstrap':'/api/auth/login');
  try{
    const em=$('email').value.trim();
    const r=await fetch(ep,{method:'POST',headers:{'Content-Type':'application/json'},
      credentials:IS_STANDALONE?'omit':'same-origin',
      body:JSON.stringify({email:em,password:$('pass').value})});
    const d=await r.json();
    if(r.ok&&d.ok){
      if(d.access_token){
        localStorage.setItem('cctv_access',d.access_token);
        if(d.refresh_token)localStorage.setItem('cctv_refresh',d.refresh_token);
        localStorage.setItem('cctv_email',d.email||em);
        localStorage.setItem('cctv_role',d.role||'admin');
        if(window.AndroidBridge&&AndroidBridge.setAuthSession){
          try{AndroidBridge.setAuthSession(d.access_token,d.refresh_token||'',d.email||em,d.role||'admin')}catch{}
        }
      }
      location.href=IS_STANDALONE?'https://app.cctvsatpam.local/':'/';
      return;
    }
    m.className='msg bad';m.textContent=d.detail||'Email atau password salah.';
  }catch{m.className='msg bad';m.textContent='Gagal menghubungi server ('+(API_BASE||location.host)+'). Cek koneksi internet atau ketuk Ganti Server.'}
  b.disabled=false;b.textContent=mode==='bootstrap'?'Buat Akun & Masuk':'Masuk ke Dashboard';
};
</script></body></html>"""


DASHBOARD_HTML = r"""<!doctype html><html lang="id"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="theme-color" content="#070a0f">
<meta name="apple-mobile-web-app-capable" content="yes">
<link rel="manifest" href="/manifest.webmanifest">
<link rel="icon" href="/icon.svg" type="image/svg+xml">
<title>CCTV Satpam</title>
<style>
:root{
  --bg:#070a0f;--bg2:#0d131f;--card:#101725;--surf:#172135;--surf2:#1e2b45;
  --line:rgba(148,163,184,.14);--line2:rgba(148,163,184,.24);
  --tx:#f1f5f9;--mut:#8b9bb4;--ac:#3b82f6;--ac2:#6366f1;
  --ok:#10b981;--warn:#f59e0b;--bad:#ef4444;--sky:#0ea5e9;
  --sh:0 12px 32px rgba(0,0,0,.35);--r:18px;
}
[data-theme="light"]{
  --bg:#f2f5fa;--bg2:#e9eef7;--card:#ffffff;--surf:#f4f7fb;--surf2:#e8eef6;
  --line:rgba(15,23,42,.09);--line2:rgba(15,23,42,.16);
  --tx:#0f172a;--mut:#64748b;--ac:#2563eb;--ac2:#4f46e5;
  --sh:0 8px 26px rgba(15,23,42,.07);
}
*{box-sizing:border-box;-webkit-tap-highlight-color:transparent}
html,body{margin:0;padding:0;min-height:100%}
body{
  font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;
  background:var(--bg);color:var(--tx);line-height:1.45;
  -webkit-font-smoothing:antialiased;overscroll-behavior-y:contain;
}
button,input,select{font:inherit;color:inherit}
svg{flex-shrink:0}

/* Top App Bar */
header{
  position:sticky;top:0;z-index:30;
  padding-top:env(safe-area-inset-top);
  background:color-mix(in srgb,var(--card) 86%,transparent);
  backdrop-filter:blur(18px);-webkit-backdrop-filter:blur(18px);
  border-bottom:1px solid var(--line);
}
.hdr-in{
  max-width:1280px;margin:auto;padding:10px 16px;
  display:flex;align-items:center;justify-content:space-between;gap:12px;
}
.brand{display:flex;align-items:center;gap:11px;min-width:0}
.logo{
  width:38px;height:38px;border-radius:12px;display:grid;place-items:center;color:#fff;
  background:linear-gradient(135deg,var(--ac),var(--ac2));
  box-shadow:0 6px 18px rgba(59,130,246,.32);flex-shrink:0;
}
.brand-txt{min-width:0}
.brand-row{display:flex;align-items:center;gap:7px}
.brand h1{font-size:16px;font-weight:800;margin:0;letter-spacing:-.2px;white-space:nowrap}
.siaga-tag{
  display:none;padding:2px 7px;border-radius:999px;font-size:10px;font-weight:800;
  background:rgba(239,68,68,.18);color:var(--bad);border:1px solid rgba(239,68,68,.4);
  letter-spacing:.4px;animation:pulse 1.6s infinite;
}
.siaga-tag.on{display:inline-flex}
.sub-line{
  display:flex;align-items:center;gap:6px;font-size:12px;color:var(--mut);
  white-space:nowrap;overflow:hidden;text-overflow:ellipsis;margin-top:1px;
}
.sdot{width:8px;height:8px;border-radius:50%;background:var(--bad);flex-shrink:0}
.sdot.ok{background:var(--ok);box-shadow:0 0 0 3px rgba(16,185,129,.22)}
.sdot.warn{background:var(--warn);box-shadow:0 0 0 3px rgba(245,158,11,.22)}

.hdr-acts{display:flex;align-items:center;gap:7px;flex-shrink:0}
.ibtn{
  height:38px;min-width:38px;padding:0 10px;border-radius:12px;border:1px solid var(--line);
  background:var(--surf);color:var(--tx);display:inline-flex;align-items:center;justify-content:center;
  gap:6px;cursor:pointer;font-size:12.5px;font-weight:600;text-decoration:none;transition:.15s;
}
.ibtn:hover{border-color:var(--ac);background:var(--surf2)}
.ibtn:active{transform:scale(.94)}
.ibtn.armed{border-color:rgba(239,68,68,.6);color:var(--bad);background:rgba(239,68,68,.14);box-shadow:0 0 0 3px rgba(239,68,68,.12)}
.ibtn.icon-only{width:38px;padding:0}
.ibtn .lbl-d{display:inline}

/* Desktop Pill Nav & Mobile 5-Tab Bottom Bar */
.nav-bar{
  max-width:1280px;margin:14px auto 0;padding:0 16px;
}
.nav-tabs{
  display:inline-flex;gap:4px;padding:5px;border-radius:16px;
  background:var(--card);border:1px solid var(--line);box-shadow:var(--sh);
}
.nav-tabs button{
  position:relative;border:0;background:transparent;color:var(--mut);
  padding:9px 16px;border-radius:12px;font-size:13.5px;font-weight:700;cursor:pointer;
  display:inline-flex;align-items:center;gap:8px;transition:.18s;
}
.nav-tabs button:hover{color:var(--tx);background:var(--surf)}
.nav-tabs button.on{
  background:linear-gradient(135deg,var(--ac),var(--ac2));color:#fff;
  box-shadow:0 6px 18px rgba(59,130,246,.32);
}
.nav-badge{
  position:absolute;top:5px;right:6px;min-width:8px;height:8px;border-radius:999px;
  background:var(--bad);box-shadow:0 0 0 2px var(--card);display:none;
}
.nav-badge.show{display:block}

/* Main Content */
.wrap{max-width:1280px;margin:auto;padding:16px}

.banner{
  display:none;background:rgba(245,158,11,.13);border:1px solid rgba(245,158,11,.45);
  border-radius:16px;padding:12px 14px;margin-bottom:14px;font-size:13px;
  align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;
}
.banner.show{display:flex}

/* Buttons & Chips */
.btn{
  border:1px solid var(--line2);background:var(--surf);color:var(--tx);
  padding:9px 14px;border-radius:12px;font-size:13px;font-weight:700;cursor:pointer;
  display:inline-flex;align-items:center;justify-content:center;gap:7px;text-decoration:none;transition:.15s;
}
.btn:hover{border-color:var(--ac);background:var(--surf2)}
.btn:active{transform:scale(.96)}
.btn.pri{background:linear-gradient(135deg,var(--ac),var(--ac2));border-color:transparent;color:#fff;box-shadow:0 6px 18px rgba(59,130,246,.28)}
.btn.bad{color:var(--bad);border-color:rgba(239,68,68,.35);background:rgba(239,68,68,.08)}
.btn.bad:hover{border-color:var(--bad);background:rgba(239,68,68,.16)}
.btn.ok{color:var(--ok);border-color:rgba(16,185,129,.4);background:rgba(16,185,129,.1)}
.btn:disabled{opacity:.55;cursor:wait}

.chip{
  border:1px solid var(--line);background:var(--card);color:var(--mut);
  padding:7px 13px;border-radius:999px;font-size:12.5px;font-weight:700;cursor:pointer;
  text-decoration:none;display:inline-flex;align-items:center;gap:6px;white-space:nowrap;transition:.15s;
}
.chip:hover{border-color:var(--ac);color:var(--tx)}
.chip:active{transform:scale(.95)}
.chip.on{background:rgba(59,130,246,.16);border-color:var(--ac);color:var(--ac)}
.chip.bad.on{background:rgba(239,68,68,.18);border-color:var(--bad);color:var(--bad)}

/* Segmented Control */
.seg{
  display:grid;grid-auto-flow:column;grid-auto-columns:1fr;gap:4px;
  background:var(--card);border:1px solid var(--line);border-radius:15px;padding:4px;
  margin-bottom:14px;box-shadow:var(--sh);
}
.seg button{
  border:0;background:transparent;color:var(--mut);padding:10px 8px;border-radius:11px;
  font-size:13px;font-weight:700;cursor:pointer;display:inline-flex;align-items:center;
  justify-content:center;gap:6px;transition:.16s;
}
.seg button.on{background:var(--surf2);color:var(--tx);box-shadow:0 2px 8px rgba(0,0,0,.15)}
[data-theme="light"] .seg button.on{background:var(--ac);color:#fff}
.seg .cnt-pill{
  font-size:11px;padding:1px 6px;border-radius:999px;background:rgba(148,163,184,.16);
}
[data-theme="light"] .seg button.on .cnt-pill{background:rgba(255,255,255,.22)}

/* LIVE COMMAND CENTER */
.live-shell{display:grid;grid-template-columns:1.55fr 1fr;gap:16px;align-items:start}
.live-stage{
  background:var(--card);border:1px solid var(--line);border-radius:22px;overflow:hidden;
  box-shadow:0 20px 54px rgba(0,0,0,.38);
}
.live-box{
  position:relative;aspect-ratio:16/9;background:#04060a;display:grid;place-items:center;overflow:hidden;
}
.live-box img{width:100%;height:100%;object-fit:contain;display:block}
.live-hud-top{
  position:absolute;top:12px;left:12px;right:12px;display:flex;align-items:center;justify-content:space-between;gap:8px;
  pointer-events:none;
}
.live-hud-top>*{pointer-events:auto}
.live-badge{
  display:inline-flex;align-items:center;gap:7px;padding:6px 12px;border-radius:999px;
  background:rgba(7,10,15,.72);backdrop-filter:blur(10px);border:1px solid rgba(255,255,255,.12);
  color:#fff;font-size:11.5px;font-weight:800;letter-spacing:.4px;
}
.live-badge i{width:8px;height:8px;border-radius:50%;background:var(--ok);animation:pulse 1.6s infinite}
.live-badge.paused i{background:var(--warn);animation:none}
.live-badge.off i{background:var(--bad);animation:none}
@keyframes pulse{0%,100%{opacity:1;transform:scale(1)}50%{opacity:.4;transform:scale(.88)}}
.hud-btn{
  width:34px;height:34px;border-radius:10px;border:1px solid rgba(255,255,255,.16);
  background:rgba(7,10,15,.68);backdrop-filter:blur(8px);color:#fff;
  display:grid;place-items:center;cursor:pointer;
}
.hud-btn:active{transform:scale(.92)}
.live-overlay{
  position:absolute;inset:0;display:none;flex-direction:column;align-items:center;justify-content:center;
  gap:10px;padding:22px;text-align:center;
  background:radial-gradient(circle at center,rgba(16,23,37,.88),rgba(7,10,15,.96));
}
.live-overlay.show{display:flex}
.live-overlay h3{margin:0;font-size:15.5px;font-weight:700;color:#fff}
.live-overlay p{margin:0;font-size:12.5px;color:#94a3b8;max-width:340px}
.live-meta-bar{
  display:flex;align-items:center;justify-content:space-between;gap:10px;
  padding:11px 16px;border-top:1px solid var(--line);font-size:12.5px;color:var(--mut);
}

/* Quick Actions Grid */
.qgrid{display:grid;grid-template-columns:repeat(4,1fr);gap:10px;margin-top:14px}
.qtile{
  border:1px solid var(--line);background:var(--card);border-radius:16px;padding:13px 8px;
  display:flex;flex-direction:column;align-items:center;justify-content:center;gap:7px;
  cursor:pointer;text-decoration:none;color:var(--tx);box-shadow:var(--sh);transition:.15s;
}
.qtile:hover{border-color:var(--ac);transform:translateY(-1px)}
.qtile:active{transform:scale(.95)}
.qtile .qi{
  width:38px;height:38px;border-radius:12px;display:grid;place-items:center;
  background:var(--surf);color:var(--ac);
}
.qtile span{font-size:11.5px;font-weight:700;text-align:center;line-height:1.2}
.qtile.danger-on{border-color:rgba(239,68,68,.55);background:rgba(239,68,68,.12)}
.qtile.danger-on .qi{background:var(--bad);color:#fff;box-shadow:0 6px 16px rgba(239,68,68,.38)}
.qtile.danger-on span{color:var(--bad)}

/* Telemetry Bento */
.bento{display:grid;grid-template-columns:1fr 1fr;gap:12px}
.tile{
  background:var(--card);border:1px solid var(--line);border-radius:18px;padding:14px;
  box-shadow:var(--sh);display:flex;flex-direction:column;gap:6px;min-width:0;
}
.tile.span2{grid-column:span 2}
.tile.tap{cursor:pointer;transition:.15s}
.tile.tap:hover{border-color:var(--ac)}
.tile.tap:active{transform:scale(.98)}
.tile-head{display:flex;align-items:center;justify-content:space-between;gap:6px}
.tile-lbl{font-size:11px;font-weight:700;text-transform:uppercase;letter-spacing:.45px;color:var(--mut)}
.tile-val{font-size:16px;font-weight:800;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.tile-sub{font-size:12px;color:var(--mut);line-height:1.35}
.stat-row{display:flex;flex-wrap:wrap;gap:8px;margin-top:4px}
.stat-chip{
  display:inline-flex;align-items:center;gap:6px;padding:5px 10px;border-radius:10px;
  background:var(--surf);border:1px solid var(--line);font-size:12px;font-weight:600;
}
.pbar{height:7px;border-radius:999px;background:var(--surf);overflow:hidden;margin-top:4px}
.pbar i{display:block;height:100%;border-radius:999px;background:linear-gradient(90deg,var(--ac),var(--ac2));transition:width .4s ease}
.pbar i.warn{background:var(--warn)}.pbar i.bad{background:var(--bad)}

.alert-callout{
  margin-top:12px;padding:13px 14px;border-radius:16px;cursor:pointer;
  background:linear-gradient(135deg,rgba(239,68,68,.15),rgba(239,68,68,.06));
  border:1px solid rgba(239,68,68,.4);display:none;align-items:center;justify-content:space-between;gap:10px;
}
.alert-callout.show{display:flex}
.alert-callout b{font-size:13px;color:var(--bad);display:block}
.alert-callout span{font-size:12px;color:var(--mut)}

/* Filters Bar */
.filter-panel{display:flex;flex-direction:column;gap:10px;margin-bottom:14px}
.search-wrap{position:relative;display:flex;align-items:center}
.search-wrap svg{position:absolute;left:13px;color:var(--mut);pointer-events:none}
.q-in{
  width:100%;padding:11px 14px 11px 40px;border-radius:14px;border:1px solid var(--line);
  background:var(--card);font-size:14.5px;box-shadow:var(--sh);
}
.q-in:focus{outline:none;border-color:var(--ac)}
.chip-row{
  display:flex;align-items:center;gap:7px;overflow-x:auto;padding-bottom:2px;scrollbar-width:none;
}
.chip-row::-webkit-scrollbar{display:none}
input[type=date].date-in{
  border:1px solid var(--line);background:var(--card);border-radius:999px;
  padding:6px 12px;font-size:12.5px;font-weight:600;flex-shrink:0;
}
.cnt-txt{font-size:12px;color:var(--mut);font-weight:600;margin-left:auto;white-space:nowrap}

/* Media & Event Cards Grid */
#g{display:grid;grid-template-columns:repeat(auto-fill,minmax(290px,1fr));gap:14px}
.c{
  background:var(--card);border:1px solid var(--line);border-radius:18px;overflow:hidden;
  box-shadow:var(--sh);display:flex;flex-direction:column;transition:transform .16s,border-color .16s;
}
.c:hover{transform:translateY(-2px);border-color:var(--line2)}
.c.sus{border-color:rgba(239,68,68,.6);box-shadow:0 0 0 1px rgba(239,68,68,.25),var(--sh)}
.media{position:relative;aspect-ratio:16/9;background:#04060a;overflow:hidden}
.media img,.media video{width:100%;height:100%;object-fit:cover;display:block}
.media img{cursor:pointer}
.tag{
  position:absolute;top:10px;left:10px;padding:4px 9px;border-radius:8px;
  background:rgba(7,10,15,.76);backdrop-filter:blur(6px);color:#fff;
  font-size:10.5px;font-weight:800;letter-spacing:.35px;pointer-events:none;
}
.tag.sus{background:var(--bad)}.tag.person{background:#059669}.tag.vehicle{background:#d97706}.tag.animal{background:#0284c7}
.conf-pill{
  position:absolute;top:10px;right:10px;padding:3px 8px;border-radius:8px;
  background:rgba(7,10,15,.7);color:#e2e8f0;font-size:11px;font-weight:700;pointer-events:none;
}
.c-body{padding:12px 14px 14px;flex:1;display:flex;flex-direction:column;gap:8px}
.c-top{display:flex;justify-content:space-between;align-items:center;gap:8px}
.c-time{font-size:13.5px;font-weight:700}
.c-size{font-size:11.5px;color:var(--mut);font-weight:600}
.badges{display:flex;flex-wrap:wrap;gap:5px}
.b{font-size:11.5px;padding:3px 8px;border-radius:8px;background:var(--surf);border:1px solid var(--line);font-weight:600}
.b.red{background:rgba(239,68,68,.15);border-color:rgba(239,68,68,.38);color:var(--bad)}
.ai-note{
  font-size:12.5px;color:var(--tx);background:var(--surf);border-left:3px solid var(--ac);
  border-radius:10px;padding:8px 10px;line-height:1.45;
}
.c-btns{display:flex;gap:7px;flex-wrap:wrap;margin-top:auto;padding-top:4px}
.mini{
  border:1px solid var(--line);background:var(--surf);color:var(--tx);
  padding:7px 11px;border-radius:10px;font-size:12px;font-weight:700;cursor:pointer;
  text-decoration:none;display:inline-flex;align-items:center;gap:5px;transition:.14s;
}
.mini:hover{border-color:var(--ac)}.mini:active{transform:scale(.95)}
.mini.pri{background:rgba(59,130,246,.16);border-color:rgba(59,130,246,.4);color:var(--ac)}
.mini.bad{color:var(--bad)}

/* Skeleton & Empty States */
.empty{
  background:var(--card);border:1px dashed var(--line2);border-radius:20px;
  padding:46px 22px;text-align:center;color:var(--mut);font-size:14px;
  display:flex;flex-direction:column;align-items:center;gap:10px;
}
.skel-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(280px,1fr));gap:14px}
.skel{
  height:230px;border-radius:18px;border:1px solid var(--line);
  background:linear-gradient(110deg,var(--card) 25%,var(--surf) 50%,var(--card) 75%);
  background-size:200% 100%;animation:shimmer 1.3s infinite linear;
}
@keyframes shimmer{from{background-position:200% 0}to{background-position:-200% 0}}
.more{display:flex;margin:18px auto 6px;padding:11px 24px}

/* Analytics */
.an-kpis{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:12px;margin-bottom:16px}
.an-grid{display:grid;grid-template-columns:1.35fr 1fr;gap:16px}
.panel{background:var(--card);border:1px solid var(--line);border-radius:20px;padding:18px;box-shadow:var(--sh)}
.panel h2{margin:0 0 4px;font-size:16px;font-weight:800;display:flex;align-items:center;gap:8px}
.panel p.hint{margin:0 0 14px;font-size:12.5px;color:var(--mut);line-height:1.45}
.bars{display:flex;align-items:flex-end;gap:4px;height:176px;padding:12px 2px 4px;border-bottom:1px solid var(--line)}
.bcol{flex:1;min-width:0;display:flex;flex-direction:column;align-items:center;height:100%;justify-content:flex-end;gap:5px;cursor:pointer}
.bstack{
  width:100%;max-width:26px;border-radius:6px 6px 2px 2px;position:relative;overflow:hidden;min-height:3px;
  background:linear-gradient(180deg,var(--ac),color-mix(in srgb,var(--ac) 35%,var(--surf)));
  transition:height .3s,opacity .15s;
}
.bstack i{position:absolute;left:0;right:0;bottom:0;background:var(--bad);display:block}
.blbl{font-size:10px;color:var(--mut);font-weight:600;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;max-width:100%}
.bar-tip{font-size:12px;color:var(--ac);font-weight:700;min-height:18px;margin-bottom:6px}
.tag-row{margin:10px 0}
.tag-head{display:flex;justify-content:space-between;font-size:12.5px;font-weight:600;margin-bottom:4px}

/* Settings */
.set-grid{display:grid;grid-template-columns:1.15fr 1fr;gap:16px;align-items:start}
.set-col{display:flex;flex-direction:column;gap:16px}
.roi-wrap{
  position:relative;aspect-ratio:16/9;background:#04060a;border-radius:14px;
  overflow:hidden;border:1px solid var(--line);touch-action:none;user-select:none;
}
.roi-wrap img{width:100%;height:100%;object-fit:fill;display:block;pointer-events:none}
.roi-wrap canvas{position:absolute;inset:0;width:100%;height:100%;cursor:crosshair}
.fld{margin:11px 0}
.fld label{display:block;font-size:12px;color:var(--mut);margin-bottom:5px;font-weight:700}
.fld input,.fld select{
  width:100%;padding:10px 12px;border-radius:12px;border:1px solid var(--line);
  background:var(--surf);font-size:14.5px;
}
.fld input:focus,.fld select:focus{outline:none;border-color:var(--ac)}
.row2{display:grid;grid-template-columns:1fr 1fr;gap:10px}

/* iOS-style Toggle Switches */
.sw-row{
  display:flex;align-items:center;justify-content:space-between;gap:12px;
  padding:11px 12px;border-radius:13px;background:var(--surf);border:1px solid var(--line);margin-bottom:8px;
}
.sw-row .sw-t{font-size:13.5px;font-weight:700}
.sw-row .sw-s{font-size:11.5px;color:var(--mut);margin-top:1px}
.switch{position:relative;width:46px;height:27px;flex-shrink:0}
.switch input{opacity:0;width:0;height:0}
.slider{
  position:absolute;inset:0;cursor:pointer;border-radius:999px;background:var(--surf2);
  border:1px solid var(--line2);transition:.2s;
}
.slider:before{
  content:"";position:absolute;height:21px;width:21px;left:2px;top:2px;border-radius:50%;
  background:#fff;box-shadow:0 2px 5px rgba(0,0,0,.3);transition:.2s;
}
.switch input:checked+.slider{background:var(--ac);border-color:var(--ac)}
.switch input:checked+.slider.red{background:var(--bad);border-color:var(--bad)}
.switch input:checked+.slider:before{transform:translateX(19px)}

/* Camera Scan List */
.diag-box{
  padding:11px 13px;border-radius:13px;font-size:12.5px;margin-bottom:12px;
  display:flex;align-items:center;gap:10px;border:1px solid var(--line);background:var(--surf);
}
.diag-box.ok{border-color:rgba(16,185,129,.4);background:rgba(16,185,129,.1)}
.diag-box.bad{border-color:rgba(239,68,68,.4);background:rgba(239,68,68,.1)}
.scan-list{display:flex;flex-direction:column;gap:8px;margin:10px 0}
.scan-item{
  display:flex;align-items:center;justify-content:space-between;gap:10px;padding:11px 12px;
  border-radius:13px;background:var(--surf);border:1px solid var(--line);cursor:pointer;transition:.14s;
}
.scan-item:hover{border-color:var(--ac)}
.scan-item b{font-size:13.5px;display:block}
.scan-item span{font-size:11.5px;color:var(--mut)}
.pill-sm{padding:3px 8px;border-radius:999px;font-size:11px;font-weight:700}
.pill-sm.ok{background:rgba(16,185,129,.16);color:var(--ok)}
.pill-sm.warn{background:rgba(245,158,11,.16);color:var(--warn)}

/* Modals & Bottom Sheets */
.modal{
  position:fixed;inset:0;background:rgba(0,0,0,.78);backdrop-filter:blur(6px);
  display:none;align-items:center;justify-content:center;z-index:60;padding:16px;
}
.modal.open{display:flex}
.lb-box{
  background:var(--card);border:1px solid var(--line);border-radius:20px;overflow:hidden;
  max-width:96vw;max-height:92vh;display:flex;flex-direction:column;box-shadow:0 24px 60px rgba(0,0,0,.6);
}
.sheet-grip{display:none;width:40px;height:4px;border-radius:99px;background:var(--line2);margin:10px auto 6px}
.lb-box img,.lb-box video{max-width:94vw;max-height:74vh;background:#000;display:block}
.lb-bar{
  display:flex;flex-wrap:wrap;gap:10px;align-items:center;justify-content:space-between;
  padding:12px 16px;border-top:1px solid var(--line);
}
.cm-box{
  background:var(--card);border:1px solid var(--line);border-radius:20px;padding:22px;
  max-width:400px;width:100%;box-shadow:var(--sh);
}
.cm-box h3{margin:0 0 8px;font-size:17px;font-weight:800}
.cm-box p{margin:0 0 18px;font-size:13px;color:var(--mut);word-break:break-word}
.cm-acts{display:flex;justify-content:flex-end;gap:8px}
.actions{display:flex;flex-wrap:wrap;gap:8px}

/* Toast */
#toast{
  position:fixed;left:50%;bottom:24px;transform:translateX(-50%) translateY(16px);
  background:var(--card);border:1px solid var(--line2);color:var(--tx);
  padding:11px 16px;border-radius:14px;font-size:13px;font-weight:600;
  box-shadow:0 16px 40px rgba(0,0,0,.45);z-index:80;opacity:0;pointer-events:none;
  max-width:min(92vw,420px);text-align:center;transition:opacity .2s,transform .2s;
}
#toast.show{opacity:1;transform:translateX(-50%) translateY(0)}
#toast.bad{border-color:var(--bad);background:color-mix(in srgb,var(--bad) 22%,var(--card))}

@media(max-width:960px){
  .live-shell,.set-grid,.an-grid{grid-template-columns:1fr}
  .an-kpis{grid-template-columns:repeat(2,1fr)}
}
@media(max-width:780px){
  body{padding-bottom:calc(80px + env(safe-area-inset-bottom))}
  .hdr-in{padding:9px 12px}
  .ibtn .lbl-d{display:none}
  .ibtn{width:38px;padding:0}
  .wrap{padding:12px 12px 10px}
  .nav-bar{margin:0;padding:0}
  .nav-tabs{
    position:fixed;left:0;right:0;bottom:0;z-index:45;width:100%;
    display:grid;grid-template-columns:repeat(5,1fr);gap:2px;
    border-radius:20px 20px 0 0;border:0;border-top:1px solid var(--line);
    padding:7px 8px calc(7px + env(safe-area-inset-bottom));
    background:color-mix(in srgb,var(--card) 93%,transparent);
    backdrop-filter:blur(20px);-webkit-backdrop-filter:blur(20px);
    box-shadow:0 -10px 30px rgba(0,0,0,.28);
  }
  .nav-tabs button{
    flex-direction:column;justify-content:center;gap:3px;padding:7px 4px;
    border-radius:13px;font-size:10.5px;font-weight:700;
  }
  .nav-tabs button.on{
    background:rgba(59,130,246,.16);color:var(--ac);box-shadow:none;
  }
  .nav-badge{top:5px;right:calc(50% - 14px)}
  .live-stage{margin:0 -12px;border-radius:0;border-left:0;border-right:0}
  .qgrid{gap:8px}
  .qtile{padding:11px 6px;border-radius:14px}
  .qtile .qi{width:36px;height:36px}
  .bento{gap:10px}
  .tile{padding:13px;border-radius:16px}
  #g{grid-template-columns:1fr;gap:12px}
  .panel{padding:15px;border-radius:18px}
  .fld input,.fld select{font-size:16px;padding:11px 12px}
  .row2{grid-template-columns:1fr}
  .modal{padding:0;align-items:flex-end}
  .sheet-grip{display:block}
  .lb-box{max-width:100vw;max-height:94dvh;width:100%;border-radius:22px 22px 0 0;border-width:1px 0 0}
  .lb-box img,.lb-box video{max-width:100vw;max-height:66dvh;width:100%}
  .lb-bar{padding-bottom:calc(14px + env(safe-area-inset-bottom))}
  .cm-box{border-radius:22px 22px 0 0;max-width:none;padding:14px 18px calc(22px + env(safe-area-inset-bottom))}
  #toast{bottom:calc(88px + env(safe-area-inset-bottom))}
}
/* AI Assistant, Live AI Card, Mini Feed & Integration Hub */
.ai-live-card{
  display:none;margin-top:12px;background:var(--card);border:1px solid rgba(59,130,246,.38);
  border-radius:18px;padding:14px 16px;box-shadow:var(--sh);
}
.ai-live-card.show{display:block;animation:rise .25s ease both}
.ai-live-head{display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:8px}
.risk-pill{padding:3px 9px;border-radius:999px;font-size:10.5px;font-weight:800;text-transform:uppercase;letter-spacing:.4px}
.risk-pill.normal{background:rgba(16,185,129,.16);color:var(--ok)}
.risk-pill.waspada{background:rgba(245,158,11,.18);color:var(--warn)}
.risk-pill.mencurigakan{background:rgba(239,68,68,.2);color:var(--bad)}
.mini-feed{margin-top:12px;background:var(--card);border:1px solid var(--line);border-radius:18px;padding:13px 14px;box-shadow:var(--sh)}
.mini-feed-head{display:flex;align-items:center;justify-content:space-between;margin-bottom:8px}
.mf-row{
  display:flex;align-items:center;gap:10px;padding:8px;border-radius:12px;cursor:pointer;
  transition:.14s;border:1px solid transparent;
}
.mf-row:hover{background:var(--surf);border-color:var(--line)}
.mf-row img{width:54px;height:36px;border-radius:8px;object-fit:cover;background:#04060a;flex-shrink:0}
.mf-meta{min-width:0;flex:1}
.mf-meta b{display:block;font-size:12.5px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.mf-meta span{display:block;font-size:11.5px;color:var(--mut);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.b.tap{cursor:pointer;transition:.14s}.b.tap:hover{border-color:var(--ac);color:var(--ac)}
.tag-row.tap{cursor:pointer;padding:6px 8px;margin:4px -8px;border-radius:10px;transition:.14s}
.tag-row.tap:hover{background:var(--surf)}
.ai-sheet{
  background:var(--card);border:1px solid var(--line);border-radius:22px;width:min(540px,100%);
  max-height:86dvh;display:flex;flex-direction:column;overflow:hidden;box-shadow:0 24px 64px rgba(0,0,0,.6);
}
.ai-head{display:flex;align-items:center;justify-content:space-between;gap:10px;padding:14px 16px;border-bottom:1px solid var(--line)}
.ai-head h3{margin:0;font-size:15.5px;font-weight:800;display:flex;align-items:center;gap:8px}
.ai-prompts{display:flex;gap:6px;overflow-x:auto;padding:10px 14px 4px;scrollbar-width:none}
.ai-prompts::-webkit-scrollbar{display:none}
.ai-log{flex:1;overflow-y:auto;padding:12px 14px;display:flex;flex-direction:column;gap:10px;min-height:180px}
.amsg{max-width:90%;padding:10px 13px;border-radius:15px;font-size:13.5px;line-height:1.5;white-space:pre-wrap;word-break:break-word}
.amsg.u{align-self:flex-end;background:linear-gradient(135deg,var(--ac),var(--ac2));color:#fff;border-bottom-right-radius:5px}
.amsg.a{align-self:flex-start;background:var(--surf);border:1px solid var(--line);border-bottom-left-radius:5px}
.amsg .aprov{display:block;font-size:10.5px;color:var(--mut);margin-top:5px;font-weight:700}
.ai-form{display:flex;gap:8px;padding:10px 12px calc(12px + env(safe-area-inset-bottom));border-top:1px solid var(--line);background:var(--bg2)}
.ai-form input{flex:1;padding:10px 13px;border-radius:12px;border:1px solid var(--line);background:var(--card);font-size:14.5px}
.ai-form input:focus{outline:none;border-color:var(--ac)}
.int-card{padding:12px;border-radius:14px;background:var(--surf);border:1px solid var(--line);margin-bottom:10px}
.int-head{display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:8px}
.int-head b{font-size:13.5px;display:flex;align-items:center;gap:7px}
.ibtn.ai-btn{background:linear-gradient(135deg,rgba(59,130,246,.18),rgba(99,102,241,.22));border-color:rgba(99,102,241,.45);color:var(--ac)}
.lb-ai{font-size:12.5px;color:var(--tx);background:var(--surf);padding:8px 14px;border-top:1px solid var(--line);display:none}
.lb-ai.show{display:block}
/* Fase 2, 3, 4: Multi-Kamera, WebRTC/MJPEG, PTZ, Timeline 24J, Wajah Keluarga, Otomasi, Role */
.role-tag{
  display:none;padding:2px 7px;border-radius:999px;font-size:10px;font-weight:800;
  background:rgba(14,165,233,.16);color:var(--sky);border:1px solid rgba(14,165,233,.4);letter-spacing:.35px;
}
.role-tag.on{display:inline-flex}
.cam-bar{display:flex;align-items:center;gap:7px;overflow-x:auto;margin-bottom:10px;padding-bottom:2px;scrollbar-width:none}
.cam-bar::-webkit-scrollbar{display:none}
.cam-grid{display:grid;grid-template-columns:1fr 1fr;gap:8px;padding:8px;background:#04060a}
.cam-cell{position:relative;aspect-ratio:16/9;border-radius:12px;overflow:hidden;background:#0c121e;border:1px solid var(--line);cursor:pointer}
.cam-cell img{width:100%;height:100%;object-fit:cover;display:block}
.cam-cell .cam-cap{position:absolute;left:8px;bottom:8px;padding:3px 8px;border-radius:8px;background:rgba(7,10,15,.78);color:#fff;font-size:11px;font-weight:700}
.live-box video{width:100%;height:100%;object-fit:contain;display:none;background:#000}
.mode-pills{display:inline-flex;gap:3px;padding:3px;border-radius:10px;background:var(--surf);border:1px solid var(--line)}
.mode-pills button{border:0;background:transparent;color:var(--mut);padding:4px 9px;border-radius:7px;font-size:11px;font-weight:700;cursor:pointer;transition:.14s}
.mode-pills button.on{background:var(--ac);color:#fff}
.ptz-card{display:none;margin-top:12px;background:var(--card);border:1px solid var(--line);border-radius:18px;padding:14px 16px;box-shadow:var(--sh)}
.ptz-card.show{display:block}
.ptz-layout{display:flex;align-items:center;justify-content:space-between;gap:14px;flex-wrap:wrap}
.ptz-pad{display:grid;grid-template-columns:repeat(3,44px);gap:6px}
.ptz-btn{width:44px;height:44px;border-radius:12px;border:1px solid var(--line2);background:var(--surf);color:var(--tx);display:grid;place-items:center;cursor:pointer;font-size:15px;font-weight:800;transition:.12s}
.ptz-btn:hover{border-color:var(--ac);background:var(--surf2)}
.ptz-btn:active{transform:scale(.92);background:var(--ac);color:#fff}
.ptz-btn.stop{background:rgba(239,68,68,.14);border-color:rgba(239,68,68,.4);color:var(--bad)}
.ptz-zoom{display:flex;flex-direction:column;gap:6px}
.ptz-presets{flex:1;min-width:180px}
/* Timeline 24 Jam */
.tl-card{background:var(--card);border:1px solid var(--line);border-radius:20px;overflow:hidden;box-shadow:var(--sh);margin-bottom:14px}
.tl-player{position:relative;aspect-ratio:16/9;background:#04060a;display:grid;place-items:center}
.tl-player video{width:100%;height:100%;object-fit:contain;display:block;background:#000}
.tl-ctrl{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:8px;padding:11px 14px;border-top:1px solid var(--line);background:var(--bg2)}
.tl-wrap{padding:12px 14px 16px;border-top:1px solid var(--line)}
.tl-track{position:relative;height:48px;border-radius:12px;background:var(--surf);border:1px solid var(--line);cursor:pointer;overflow:hidden;user-select:none;touch-action:none}
.tl-seg{position:absolute;top:10px;bottom:10px;background:linear-gradient(180deg,rgba(59,130,246,.72),rgba(99,102,241,.55));border-radius:4px;min-width:2px}
.tl-seg.active{background:linear-gradient(180deg,#10b981,#059669);box-shadow:0 0 8px rgba(16,185,129,.45)}
.tl-pin{position:absolute;top:4px;width:6px;height:6px;border-radius:50%;background:var(--ok);transform:translateX(-50%);pointer-events:auto;cursor:pointer;z-index:2}
.tl-pin.sus{background:var(--bad);width:8px;height:8px;top:3px;box-shadow:0 0 0 2px rgba(239,68,68,.35)}
.tl-head{position:absolute;top:0;bottom:0;width:2px;background:#fff;box-shadow:0 0 6px #fff;z-index:3;pointer-events:none}
.tl-ticks{display:flex;justify-content:space-between;font-size:10.5px;color:var(--mut);font-weight:700;margin-top:5px;font-variant-numeric:tabular-nums}
/* Face Cards & Automation Rules */
.face-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(130px,1fr));gap:10px;margin:10px 0}
.face-card{background:var(--surf);border:1px solid var(--line);border-radius:14px;padding:10px;text-align:center;display:flex;flex-direction:column;align-items:center;gap:6px}
.face-card img{width:64px;height:64px;border-radius:50%;object-fit:cover;border:2px solid var(--ac);background:#04060a}
.face-card b{font-size:12.5px;display:block;max-width:100%;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.face-card span{font-size:11px;color:var(--mut)}
.rule-card{padding:12px;border-radius:14px;background:var(--surf);border:1px solid var(--line);margin-bottom:10px}
.rule-head{display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:8px}
/* Plat Nomor & Kendaraan */
.plate-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(310px,1fr));gap:14px}
.plate-card{background:var(--card);border:1px solid var(--line);border-radius:18px;padding:14px;box-shadow:var(--sh);display:flex;flex-direction:column;gap:10px}
.plate-card.watch{border-color:rgba(239,68,68,.65);box-shadow:0 0 0 1px rgba(239,68,68,.25),var(--sh)}
.plate-card.trust{border-color:rgba(16,185,129,.45)}
.plate-top{display:flex;align-items:center;justify-content:space-between;gap:10px}
.plate-box{
  display:inline-flex;align-items:center;gap:6px;padding:5px 12px;border-radius:9px;
  background:#090d16;color:#f8fafc;border:2px solid #cbd5e1;
  font-family:ui-monospace,SFMono-Regular,Consolas,monospace;font-size:15.5px;font-weight:900;
  letter-spacing:1.3px;box-shadow:inset 0 0 0 1px rgba(255,255,255,.15);
}
.plate-card.watch .plate-box{border-color:var(--bad)}
.plate-card.trust .plate-box{border-color:var(--ok)}
.rank-pill{padding:3px 9px;border-radius:999px;font-size:11px;font-weight:800;background:rgba(59,130,246,.16);color:var(--ac)}
.rank-pill.gold{background:rgba(245,158,11,.2);color:var(--warn)}
.plate-row{display:flex;gap:12px;align-items:center}
.plate-row img{width:84px;height:58px;border-radius:10px;object-fit:cover;background:#04060a;flex-shrink:0;cursor:pointer;border:1px solid var(--line)}
.plate-form{display:none;margin-bottom:14px}
.plate-form.show{display:block}
/* v5.0 Pro: PiP Full-Bleed, Zoom 2.5x, Pull-to-Refresh, Update Banner, & Motion */
@keyframes viewIn{from{opacity:0;transform:translateY(6px)}to{opacity:1;transform:none}}
main#v>*{animation:viewIn .2s cubic-bezier(.2,.8,.2,1) both}
.qgrid.five{grid-template-columns:repeat(5,1fr)}
.zoom-stage{position:relative;overflow:hidden;touch-action:manipulation;width:100%;display:grid;place-items:center}
.zoom-stage img,.zoom-stage video{transition:transform .16s cubic-bezier(.2,.8,.2,1);transform-origin:center center;will-change:transform}
.zoom-stage.zooming img,.zoom-stage.zooming video{transition:none}
.zoom-reset{
  position:absolute;right:12px;bottom:12px;z-index:8;display:none;align-items:center;gap:5px;
  padding:6px 11px;border-radius:999px;border:1px solid rgba(255,255,255,.28);
  background:rgba(7,10,15,.82);color:#fff;font-size:11.5px;font-weight:800;cursor:pointer;backdrop-filter:blur(8px);
}
.zoom-reset.show{display:inline-flex}
.ptr-pill{
  position:fixed;top:calc(62px + env(safe-area-inset-top));left:50%;transform:translate(-50%,-16px) scale(.9);
  opacity:0;pointer-events:none;z-index:95;padding:7px 14px;border-radius:999px;
  background:rgba(15,23,42,.92);color:#fff;border:1px solid rgba(59,130,246,.5);
  font-size:12px;font-weight:700;backdrop-filter:blur(10px);transition:opacity .15s,transform .15s;
  box-shadow:0 10px 26px rgba(0,0,0,.35);
}
.ptr-pill.show{opacity:1;transform:translate(-50%,0) scale(1)}
.upd-banner{border-color:rgba(59,130,246,.55);background:linear-gradient(135deg,rgba(59,130,246,.16),rgba(99,102,241,.14))}
.off-banner{border-color:rgba(245,158,11,.5);background:rgba(245,158,11,.14)}
.nav-tabs.cols4{grid-template-columns:repeat(4,1fr)}
body.pip-mode header,body.pip-mode .nav-bar,body.pip-mode .cam-bar,body.pip-mode .live-meta-bar,
body.pip-mode .qgrid,body.pip-mode .ptz-card,body.pip-mode .ai-live-card,body.pip-mode .bento,
body.pip-mode .alert-callout,body.pip-mode .mini-feed,body.pip-mode .banner,body.pip-mode .hud-btn{display:none!important}
body.pip-mode,body.pip-mode .wrap,body.pip-mode .live-shell,body.pip-mode .live-stage{
  margin:0!important;padding:0!important;max-width:none!important;border:0!important;border-radius:0!important;background:#000!important;
}
body.pip-mode .live-box{width:100vw!important;height:100vh!important;aspect-ratio:auto!important;border-radius:0!important}
@media(max-width:780px){
  .ai-sheet{width:100%;max-height:90dvh;border-radius:22px 22px 0 0;border-width:1px 0 0}
  .ai-form input{font-size:16px}
  .cam-grid,.plate-grid{grid-template-columns:1fr}
  .qgrid.five{grid-template-columns:repeat(3,1fr)}
  .nav-tabs.cols4{grid-template-columns:repeat(4,1fr)}
}
@media(prefers-reduced-motion:reduce){*{transition:none!important;animation:none!important}}
</style></head><body>

<div class="ptr-pill" id="ptr-pill">Tarik untuk menyegarkan...</div>

<header><div class="hdr-in">
  <div class="brand">
    <div class="logo">
      <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round"><path d="M23 19a2 2 0 0 1-2 2H3a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h4l2-3h6l2 3h4a2 2 0 0 1 2 2z"/><circle cx="12" cy="13" r="4"/></svg>
    </div>
    <div class="brand-txt">
      <div class="brand-row">
        <h1>CCTV Satpam</h1>
        <span class="siaga-tag" id="siaga-tag">SIAGA</span>
        <span class="role-tag" id="role-tag">VIEW-ONLY</span>
      </div>
      <div class="sub-line"><i class="sdot" id="hdr-dot"></i><span id="sub-hdr">Menghubungkan...</span></div>
    </div>
  </div>
  <div class="hdr-acts">
    <button class="ibtn ai-btn" id="ai-open-btn" title="Tanya Asisten AI Satpam (DeepSeek)">
      <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 2l2.4 7.2L22 12l-7.6 2.8L12 22l-2.4-7.2L2 12l7.6-2.8z"/></svg>
      <span class="lbl-d">Tanya AI</span>
    </button>
    <button class="ibtn" id="siren-btn" title="Sirene peringatan saat ada kejadian mencurigakan">
      <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M18 8A6 6 0 0 0 6 8c0 7-3 9-3 9h18s-3-2-3-9"/><path d="M13.73 21a2 2 0 0 1-3.46 0"/></svg>
      <span class="lbl-d" id="siren-lbl">Bisu</span>
    </button>
    <button class="ibtn icon-only" id="srv-hdr-btn" style="display:none" title="Ganti Server (Cloud Vercel / Wi-Fi LAN / Tailscale)">
      <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="2" y="2" width="20" height="8" rx="2"/><rect x="2" y="14" width="20" height="8" rx="2"/><line x1="6" y1="6" x2="6.01" y2="6"/><line x1="6" y1="18" x2="6.01" y2="18"/></svg>
    </button>
    <a class="ibtn" id="apk-btn" href="/CCTV-Satpam.apk" download="CCTV-Satpam.apk" title="Unduh Aplikasi Android v6.0 Standalone (.apk)">
      <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="7 10 12 15 17 10"/><line x1="12" y1="15" x2="12" y2="3"/></svg>
      <span class="lbl-d">APK v6</span>
    </a>
    <button class="ibtn icon-only" id="theme-btn" title="Ganti tema terang/gelap"></button>
    <button class="ibtn icon-only" id="logout-btn" title="Keluar">
      <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4"/><polyline points="16 17 21 12 16 7"/><line x1="21" y1="12" x2="9" y2="12"/></svg>
    </button>
  </div>
</div></header>

<nav class="nav-bar" aria-label="Menu utama">
  <div class="nav-tabs" id="nav-tabs" role="tablist">
    <button data-k="live" class="on">
      <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><polygon points="23 7 16 12 23 17 23 7"/><rect x="1" y="5" width="15" height="14" rx="2"/></svg>
      <span>Live</span>
    </button>
    <button data-k="events">
      <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/><line x1="12" y1="8" x2="12" y2="12"/><line x1="12" y1="16" x2="12.01" y2="16"/></svg>
      <span>Kejadian</span>
      <i class="nav-badge" id="ev-badge"></i>
    </button>
    <button data-k="galeri">
      <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="2" y="2" width="20" height="20" rx="2.18"/><line x1="7" y1="2" x2="7" y2="22"/><line x1="17" y1="2" x2="17" y2="22"/><line x1="2" y1="12" x2="22" y2="12"/></svg>
      <span>Galeri</span>
    </button>
    <button data-k="analytics">
      <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><line x1="18" y1="20" x2="18" y2="10"/><line x1="12" y1="20" x2="12" y2="4"/><line x1="6" y1="20" x2="6" y2="14"/></svg>
      <span>Analitik</span>
    </button>
    <button data-k="settings" id="nav-settings">
      <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 0 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 0 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 0 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 0 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 0 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z"/></svg>
      <span>Atur</span>
    </button>
  </div>
</nav>

<div class="wrap">
  <div class="banner off-banner" id="offline-banner">
    <span id="offline-txt">Mode Offline Standalone · Menampilkan data terakhir tersimpan di HP.</span>
    <div class="actions">
      <button class="btn" id="off-srv" type="button" style="display:none">Ganti Server</button>
      <button class="btn pri" id="off-retry" type="button">Coba Lagi</button>
    </div>
  </div>
  <div class="banner upd-banner" id="upd-banner">
    <span id="upd-txt">Pembaruan Aplikasi Android <b>v6.0 Standalone</b> tersedia (Buka instan offline, Patroli Putar PTZ 21:00–05:00 &amp; Mode View-Only)!</span>
    <div class="actions">
      <a class="btn pri" id="upd-dl" href="/CCTV-Satpam.apk" download="CCTV-Satpam.apk">Perbarui APK v6.0</a>
      <button class="btn" id="upd-dismiss" type="button">Nanti</button>
    </div>
  </div>
  <div class="banner" id="sql-banner">
    <span>Database Supabase perlu sinkronisasi tabel &amp; storage. Salin SQL terbaru lalu jalankan 1x di Supabase SQL Editor.</span>
    <div class="actions">
      <button class="btn" id="copy-sql">Salin SQL</button>
      <a class="btn pri" id="open-sql" target="_blank" rel="noopener">Buka SQL Editor</a>
    </div>
  </div>
  <main id="v"></main>
</div>

<div class="modal" id="lb">
  <div class="lb-box">
    <div class="sheet-grip"></div>
    <div class="zoom-stage" id="lb-zstage">
      <img id="lbi" alt="Foto deteksi" style="display:none">
      <button type="button" class="zoom-reset" id="lb-zreset">1× Reset Zoom</button>
    </div>
    <video id="lbv" controls playsinline style="display:none"></video>
    <div class="lb-ai" id="lb-ai"></div>
    <div class="lb-bar">
      <span id="lb-cap" style="font-size:13px;color:var(--mut);font-weight:600"></span>
      <div class="actions">
        <button class="btn" id="lb-share" type="button">Bagikan</button>
        <button class="btn" id="lb-gal" type="button" style="display:none">Galeri</button>
        <a class="btn" id="lb-dl" download>Unduh</a>
        <button class="btn bad" id="lb-del">Hapus</button>
        <button class="btn pri" id="lb-close">Tutup</button>
      </div>
    </div>
  </div>
</div>

<div class="modal" id="cm">
  <div class="cm-box">
    <div class="sheet-grip"></div>
    <h3>Hapus Permanen?</h3>
    <p id="cm-name"></p>
    <div class="cm-acts">
      <button class="btn" id="cm-cancel">Batal</button>
      <button class="btn bad" id="cm-ok">Ya, Hapus</button>
    </div>
  </div>
</div>

<div class="modal" id="ai-modal">
  <div class="ai-sheet">
    <div class="sheet-grip"></div>
    <div class="ai-head">
      <h3><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" style="color:var(--ac)"><path d="M12 2l2.4 7.2L22 12l-7.6 2.8L12 22l-2.4-7.2L2 12l7.6-2.8z"/></svg> Asisten AI Satpam</h3>
      <button class="btn" id="ai-close" style="padding:6px 11px">Tutup</button>
    </div>
    <div class="ai-prompts">
      <button class="chip" data-aip="Ringkas keamanan rumah hari ini dan kejadian terpenting.">Ringkas hari ini</button>
      <button class="chip" data-aip="Apakah ada aktivitas mencurigakan akhir-akhir ini? Jelaskan singkat.">Cek mencurigakan</button>
      <button class="chip" data-aip="Bagaimana kesehatan kamera, disk penyimpanan, dan status siaga saat ini?">Cek sistem &amp; disk</button>
      <button class="chip" data-aip="Plat nomor dan jenis mobil/motor apa yang paling sering lewat rumah?">Plat paling sering</button>
      <button class="chip" data-aip="Kapan jam paling ramai dan ciri objek yang paling sering muncul 7 hari terakhir?">Pola jam ramai</button>
    </div>
    <div class="ai-log" id="ai-log">
      <div class="amsg a">Halo! Saya Asisten AI Satpam (terhubung langsung ke data kamera, kejadian, plat kendaraan, dan analitik rumahmu). Ketuk tombol cepat di atas atau tulis pertanyaanmu di bawah.</div>
    </div>
    <form class="ai-form" id="ai-form">
      <input type="text" id="ai-in" placeholder="Tanya soal keamanan rumah hari ini..." autocomplete="off">
      <button class="btn pri" type="submit" id="ai-send">Kirim</button>
    </form>
  </div>
</div>

<div id="toast"></div>

<script>
const IS_STANDALONE=location.hostname==='app.cctvsatpam.local';
if(!IS_STANDALONE&&'serviceWorker' in navigator)navigator.serviceWorker.register('/sw.js').catch(()=>{});
const $=i=>document.getElementById(i);
const isApk=IS_STANDALONE||navigator.userAgent.includes('CCTVSatpamAndroid')||!!window.AndroidBridge;
if(isApk)$('apk-btn').style.display='none';

function getApiBase(){
  if(!IS_STANDALONE)return '';
  try{if(window.AndroidBridge&&AndroidBridge.getServerUrl){const u=(AndroidBridge.getServerUrl()||'').trim().replace(/\/+$/,'');if(u)return u}}catch{}
  return (localStorage.getItem('cctv_server_url')||'https://cctv1211.vercel.app').replace(/\/+$/,'');
}
let API_BASE=getApiBase();
function getAuthToken(){
  try{if(window.AndroidBridge&&AndroidBridge.getAuthToken){const t=AndroidBridge.getAuthToken();if(t)return t}}catch{}
  return localStorage.getItem('cctv_access')||'';
}
function getRefreshToken(){
  try{if(window.AndroidBridge&&AndroidBridge.getRefreshToken){const t=AndroidBridge.getRefreshToken();if(t)return t}}catch{}
  return localStorage.getItem('cctv_refresh')||'';
}
function saveSessionTokens(acc,ref,em,rl){
  if(acc)localStorage.setItem('cctv_access',acc);
  if(ref)localStorage.setItem('cctv_refresh',ref);
  if(em)localStorage.setItem('cctv_email',em);
  if(rl)localStorage.setItem('cctv_role',rl);
  if(window.AndroidBridge&&AndroidBridge.setAuthSession){
    try{AndroidBridge.setAuthSession(acc||'',ref||'',em||localStorage.getItem('cctv_email')||'',rl||localStorage.getItem('cctv_role')||'admin')}catch{}
  }
}
function clearSessionTokens(){
  localStorage.removeItem('cctv_access');localStorage.removeItem('cctv_refresh');
  if(window.AndroidBridge&&AndroidBridge.clearAuthSession){try{AndroidBridge.clearAuthSession()}catch{}}
}
function loginHref(){return IS_STANDALONE?'https://app.cctvsatpam.local/login':'/login'}
if(IS_STANDALONE&&!getAuthToken()){location.replace(loginHref())}

function apiUrl(u){
  if(!u)return u;
  if(/^https?:\/\//i.test(u))return u;
  return API_BASE+(u.startsWith('/')?u:'/'+u);
}
function mediaUrl(u){
  if(!u)return '';
  if(/^https?:\/\//i.test(u))return u;
  let full=API_BASE+(u.startsWith('/')?u:'/'+u);
  if(IS_STANDALONE){
    const tok=getAuthToken();
    if(tok&&!full.includes('access_token=')&&!full.includes('b_sig=')){
      full+=(full.includes('?')?'&':'?')+'access_token='+encodeURIComponent(tok);
    }
  }
  return full;
}

if(window.AndroidBridge&&AndroidBridge.openServerSettings){
  $('srv-hdr-btn').style.display='';
  $('srv-hdr-btn').onclick=()=>{haptic(12);AndroidBridge.openServerSettings()};
  $('off-srv').style.display='';
  $('off-srv').onclick=()=>{haptic(12);AndroidBridge.openServerSettings()};
}
if($('upd-dl'))$('upd-dl').href=apiUrl('/CCTV-Satpam.apk');

let tab='live',galKind='rekaman',offset=0,livePaused=false,liveTimer=null,gridTimer=null,pendingDel=null,lbItem=null,toastTimer=null;
let evCat='',evSus=false,evQuery='',qTimer=null,curDate='',curDateChip='all',anDays=7;
let anSub='stats',plQ='',plType='',plStatus='',plSort='frequent',plQTimer=null;
let curCfg=null,lastStatus=null,isVercel=false,tunnelActive=false,userRole=localStorage.getItem('cctv_role')||'admin';
let cameras=[],activeCamId='',gridView=false,liveMode=localStorage.getItem('cctv_live_mode')||'snapshot',rtcPc=null,ptzOpen=false,webrtcReady=false;
let tlMode=true;
let sirenOn=localStorage.getItem('cctv_siren')==='1',audioCtx=null,lastSusUid=null;

function applyRoleLocks(){
  const isViewer=userRole==='viewer';
  const ns=$('nav-settings'),nt=$('nav-tabs');
  if(ns)ns.style.display=isViewer?'none':'';
  if(nt)nt.classList.toggle('cols4',isViewer);
  $('role-tag').classList.toggle('on',isViewer);
  if(isViewer&&tab==='settings'){
    tab='live';
    document.querySelectorAll('.nav-tabs button').forEach(x=>x.classList.toggle('on',x.dataset.k==='live'));
    show();
  }
}

const ICO={
  sun:'<svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="5"/><line x1="12" y1="1" x2="12" y2="3"/><line x1="12" y1="21" x2="12" y2="23"/><line x1="4.22" y1="4.22" x2="5.64" y2="5.64"/><line x1="18.36" y1="18.36" x2="19.78" y2="19.78"/><line x1="1" y1="12" x2="3" y2="12"/><line x1="21" y1="12" x2="23" y2="12"/><line x1="4.22" y1="19.78" x2="5.64" y2="18.36"/><line x1="18.36" y1="5.64" x2="19.78" y2="4.22"/></svg>',
  moon:'<svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z"/></svg>',
  shield:'<svg width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/></svg>',
  cam:'<svg width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M23 19a2 2 0 0 1-2 2H3a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h4l2-3h6l2 3h4a2 2 0 0 1 2 2z"/><circle cx="12" cy="13" r="4"/></svg>',
  pause:'<svg width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="6" y="4" width="4" height="16"/><rect x="14" y="4" width="4" height="16"/></svg>',
  play:'<svg width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><polygon points="5 3 19 12 5 21 5 3"/></svg>',
  fs:'<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><polyline points="15 3 21 3 21 9"/><polyline points="9 21 3 21 3 15"/><line x1="21" y1="3" x2="14" y2="10"/><line x1="3" y1="21" x2="10" y2="14"/></svg>',
  search:'<svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="11" cy="11" r="8"/><line x1="21" y1="21" x2="16.65" y2="16.65"/></svg>',
  wifi:'<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M5 12.55a11 11 0 0 1 14.08 0"/><path d="M1.42 9a16 16 0 0 1 21.16 0"/><path d="M8.53 16.11a6 6 0 0 1 6.95 0"/><line x1="12" y1="20" x2="12.01" y2="20"/></svg>',
  bell:'<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M18 8A6 6 0 0 0 6 8c0 7-3 9-3 9h18s-3-2-3-9"/><path d="M13.73 21a2 2 0 0 1-3.46 0"/></svg>',
  spark:'<svg width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 2l2.4 7.2L22 12l-7.6 2.8L12 22l-2.4-7.2L2 12l7.6-2.8z"/></svg>',
  plug:'<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 22v-5"/><path d="M9 8V2"/><path d="M15 8V2"/><path d="M18 8v5a4 4 0 0 1-4 4h-4a4 4 0 0 1-4-4V8Z"/></svg>',
  ptz:'<svg width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><polyline points="5 9 2 12 5 15"/><polyline points="9 5 12 2 15 5"/><polyline points="15 19 12 22 9 19"/><polyline points="19 9 22 12 19 15"/><line x1="2" y1="12" x2="22" y2="12"/><line x1="12" y1="2" x2="12" y2="22"/></svg>',
  users:'<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M17 21v-2a4 4 0 0 0-4-4H5a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M23 21v-2a4 4 0 0 0-3-3.87"/><path d="M16 3.13a4 4 0 0 1 0 7.75"/></svg>',
  cloud:'<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M18 10h-1.26A8 8 0 1 0 9 20h9a5 5 0 0 0 0-10z"/></svg>',
  bolt:'<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2"/></svg>',
  chev:'<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><polyline points="9 18 15 12 9 6"/></svg>',
  pip:'<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="2" y="3" width="20" height="14" rx="2"/><rect x="12" y="9" width="8" height="6" rx="1" fill="currentColor"/></svg>',
  share:'<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="18" cy="5" r="3"/><circle cx="6" cy="12" r="3"/><circle cx="18" cy="19" r="3"/><line x1="8.59" y1="13.51" x2="15.42" y2="17.49"/><line x1="15.41" y1="6.51" x2="8.59" y2="10.49"/></svg>',
  plate:'<svg width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="2" y="6" width="20" height="12" rx="2.5"/><line x1="6" y1="11" x2="18" y2="11"/><line x1="8" y1="14.5" x2="16" y2="14.5"/></svg>',
  lock:'<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="3" y="11" width="18" height="11" rx="2"/><path d="M7 11V7a5 5 0 0 1 10 0v4"/></svg>',
};

function esc(s){return String(s??'').replace(/&/g,'&amp;').replace(/"/g,'&quot;').replace(/</g,'&lt;')}
function haptic(ms=15){if(window.AndroidBridge&&AndroidBridge.vibrate)try{AndroidBridge.vibrate(ms)}catch{}}
function toast(msg,isBad=false){
  const t=$('toast');t.textContent=msg;t.className=isBad?'show bad':'show';
  if(isBad)haptic(60);
  clearTimeout(toastTimer);toastTimer=setTimeout(()=>t.className='',isBad?5500:3000);
}
function localDateStr(daysAgo=0){const dt=new Date(Date.now()-daysAgo*86400000);return `${dt.getFullYear()}-${String(dt.getMonth()+1).padStart(2,'0')}-${String(dt.getDate()).padStart(2,'0')}`}
function fmtIso(s){try{return new Date(s).toLocaleString('id-ID',{day:'2-digit',month:'short',hour:'2-digit',minute:'2-digit',second:'2-digit'})}catch{return s||'-'}}
function fmtSec(sec){const s=Math.max(0,Math.floor(sec||0));const h=Math.floor(s/3600),m=Math.floor((s%3600)/60),ss=s%60;return `${String(h).padStart(2,'0')}:${String(m).padStart(2,'0')}:${String(ss).padStart(2,'0')}`}
function stopRtc(){if(rtcPc){try{rtcPc.close()}catch{}rtcPc=null}clearTimeout(gridTimer)}

async function shareContent(title,text,imageUrl=''){
  haptic(15);
  const absImg=imageUrl?mediaUrl(imageUrl):'';
  if(window.AndroidBridge&&AndroidBridge.shareEvent){
    try{AndroidBridge.shareEvent(title||'CCTV Satpam',text||title||'CCTV Satpam',absImg||'');return}catch{}
  }
  const fullText=[title,text,absImg||''].filter(Boolean).join('\n');
  if(navigator.share){
    try{await navigator.share({title:title||'CCTV Satpam',text:text||'',url:absImg||location.href});return}catch{}
  }
  try{
    if(navigator.clipboard&&navigator.clipboard.writeText){await navigator.clipboard.writeText(fullText);toast('Info kejadian disalin — siap ditempel ke WhatsApp!');return}
  }catch{}
  toast('Gunakan tombol Unduh untuk menyimpan bukti.');
}
function saveToGallery(url,filename){
  haptic(15);
  const abs=mediaUrl(url);
  if(window.AndroidBridge&&AndroidBridge.saveImageToGallery){
    try{AndroidBridge.saveImageToGallery(abs,filename||'cctv.jpg');return}catch{}
  }
  const a=document.createElement('a');a.href=abs+(abs.includes('?')?'&dl=1':'?dl=1');a.download=filename||'cctv.jpg';a.click();
}
function attachZoom(box,target,resetBtn){
  if(!box||!target)return{reset:()=>{}};
  let scale=1,tx=0,ty=0,lastTap=0,pinchDist=0,pinchScale=1,dragging=false,sx=0,sy=0;
  const clamp=()=>{
    const mx=(scale-1)*box.clientWidth*0.5,my=(scale-1)*box.clientHeight*0.5;
    tx=Math.max(-mx,Math.min(mx,tx));ty=Math.max(-my,Math.min(my,ty));
  };
  const apply=()=>{
    target.style.transform=scale>1.01?`translate(${tx.toFixed(1)}px,${ty.toFixed(1)}px) scale(${scale.toFixed(2)})`:'';
    if(resetBtn){
      resetBtn.classList.toggle('show',scale>1.05);
      resetBtn.textContent=scale.toFixed(1)+'× Reset';
    }
  };
  const reset=()=>{scale=1;tx=0;ty=0;box.classList.remove('zooming');apply()};
  if(resetBtn)resetBtn.onclick=e=>{e.stopPropagation();haptic(10);reset()};
  const dist=ts=>Math.hypot(ts[0].clientX-ts[1].clientX,ts[0].clientY-ts[1].clientY);
  box.addEventListener('touchstart',e=>{
    if(e.target.closest('button,a'))return;
    if(e.touches.length===2){
      pinchDist=dist(e.touches);pinchScale=scale;box.classList.add('zooming');
    }else if(e.touches.length===1){
      const now=Date.now();
      if(now-lastTap<280){
        e.preventDefault();haptic(12);
        if(scale>1.2){reset()}else{scale=2.5;tx=0;ty=0;apply()}
        lastTap=0;return;
      }
      lastTap=now;
      if(scale>1.05){dragging=true;sx=e.touches[0].clientX-tx;sy=e.touches[0].clientY-ty;box.classList.add('zooming')}
    }
  },{passive:false});
  box.addEventListener('touchmove',e=>{
    if(e.touches.length===2&&pinchDist>0){
      e.preventDefault();
      scale=Math.max(1,Math.min(4,pinchScale*(dist(e.touches)/pinchDist)));
      if(scale<=1.02){scale=1;tx=0;ty=0}else clamp();
      apply();
    }else if(dragging&&e.touches.length===1&&scale>1.05){
      e.preventDefault();tx=e.touches[0].clientX-sx;ty=e.touches[0].clientY-sy;clamp();apply();
    }
  },{passive:false});
  box.addEventListener('touchend',()=>{dragging=false;pinchDist=0;box.classList.remove('zooming')});
  box.addEventListener('dblclick',e=>{
    if(e.target.closest('button,a'))return;
    if(scale>1.2)reset();else{scale=2.5;tx=0;ty=0;apply()}
  });
  return{reset};
}

function ensureAudio(){
  const AC=window.AudioContext||window.webkitAudioContext;
  if(!AC)return null;
  if(!audioCtx)audioCtx=new AC();
  if(audioCtx.state==='suspended')audioCtx.resume();
  return audioCtx;
}
function playSiren(pulses=3){
  const ctx=ensureAudio();if(!ctx)return;
  const now=ctx.currentTime;
  for(let i=0;i<pulses;i++){
    const o=ctx.createOscillator(),g=ctx.createGain();
    o.type='sawtooth';
    o.frequency.setValueAtTime(880,now+i*0.42);
    o.frequency.setValueAtTime(640,now+i*0.42+0.2);
    g.gain.setValueAtTime(0.14,now+i*0.42);
    g.gain.exponentialRampToValueAtTime(0.001,now+i*0.42+0.39);
    o.connect(g);g.connect(ctx.destination);
    o.start(now+i*0.42);o.stop(now+i*0.42+0.4);
  }
}
function syncSirenBtn(){
  const b=$('siren-btn');
  b.classList.toggle('armed',sirenOn);
  $('siren-lbl').textContent=sirenOn?'Sirene ON':'Bisu';
}
syncSirenBtn();
$('siren-btn').onclick=async()=>{
  haptic(20);
  sirenOn=!sirenOn;
  localStorage.setItem('cctv_siren',sirenOn?'1':'0');
  syncSirenBtn();
  if(sirenOn){
    playSiren(1);
    if('Notification' in window&&Notification.permission==='default'){try{await Notification.requestPermission()}catch{}}
    toast('Sirene aktif! Akan berbunyi saat terdeteksi mencurigakan.');
  }else toast('Sirene dibisukan.');
};

function applyTheme(t){
  document.documentElement.setAttribute('data-theme',t);
  localStorage.setItem('cctv_theme',t);
  $('theme-btn').innerHTML=t==='light'?ICO.moon:ICO.sun;
  const mc=document.querySelector('meta[name="theme-color"]');
  if(mc)mc.setAttribute('content',t==='light'?'#ffffff':'#070a0f');
  if(window.AndroidBridge&&AndroidBridge.setTheme)try{AndroidBridge.setTheme(t==='light')}catch{}
}
applyTheme(localStorage.getItem('cctv_theme')||(matchMedia('(prefers-color-scheme:light)').matches?'light':'dark'));
$('theme-btn').onclick=()=>{haptic(12);applyTheme(document.documentElement.getAttribute('data-theme')==='light'?'dark':'light')};
$('logout-btn').onclick=async()=>{
  try{await fetch(apiUrl('/api/auth/logout'),{method:'POST',headers:getAuthToken()?{'Authorization':'Bearer '+getAuthToken()}:{}})}catch{}
  clearSessionTokens();
  location.href=loginHref();
};
if($('off-retry'))$('off-retry').onclick=()=>{haptic(15);loadStatus();show()};

let refreshPromise=null;
async function tryRefreshAuth(){
  const rt=getRefreshToken();
  if(!rt)return false;
  if(refreshPromise)return refreshPromise;
  refreshPromise=(async()=>{
    try{
      const r=await fetch(apiUrl('/api/auth/refresh'),{
        method:'POST',headers:{'Content-Type':'application/json'},
        credentials:IS_STANDALONE?'omit':'same-origin',
        body:JSON.stringify({refresh_token:rt}),
      });
      if(!r.ok)return false;
      const d=await r.json();
      if(d&&d.access_token){
        saveSessionTokens(d.access_token,d.refresh_token||rt,d.email||'',d.role||'');
        return true;
      }
    }catch{}
    return false;
  })();
  const ok=await refreshPromise;
  refreshPromise=null;
  return ok;
}

async function apiFetch(url,opts){
  const full=apiUrl(url);
  const buildOpts=()=>{
    const o=Object.assign({},opts||{});
    const h=Object.assign({},o.headers||{});
    const tok=getAuthToken();
    if(tok&&!h['Authorization']&&!h['authorization'])h['Authorization']='Bearer '+tok;
    o.headers=h;
    if(IS_STANDALONE)o.credentials='omit';
    return o;
  };
  let r=await fetch(full,buildOpts());
  if(r.status===401){
    const refreshed=await tryRefreshAuth();
    if(refreshed)r=await fetch(full,buildOpts());
  }
  if(r.status===401){
    clearSessionTokens();
    location.href=loginHref();
    throw new Error('auth');
  }
  return r;
}

$('copy-sql').onclick=async()=>{
  try{
    const txt=await(await apiFetch('/api/schema-sql')).text();
    await navigator.clipboard.writeText(txt);
    toast('SQL disalin! Tempel di Supabase SQL Editor lalu klik Run.');
  }catch{toast('Gagal menyalin SQL',true)}
};

function updateLiveTelemetry(){
  const s=lastStatus;
  if(!s)return;
  const hd=$('hdr-dot'),sh=$('sub-hdr');
  $('siaga-tag').classList.toggle('on',!!s.instant_alarm);
  applyRoleLocks();
  if(s.stream){
    hd.className='sdot ok';
    sh.textContent=(isVercel&&tunnelActive?'Terhubung · Tunnel Cepat':!isVercel?'Terhubung · Lokal':'Mode Cloud')+(s.fps?` · ${Math.round(s.fps)} FPS`:'');
  }else if(s.detektor||tunnelActive){
    hd.className='sdot warn';
    sh.textContent='Laptop Aktif · Kamera Menunggu';
  }else{
    hd.className='sdot';
    sh.textContent=isVercel?'Mode Cloud (Laptop Offline)':'Menunggu Kamera...';
  }

  if(tab!=='live')return;
  const dCam=$('d-cam'),dRec=$('d-rec'),dDet=$('d-det'),dPat=$('d-pat');
  if(dCam){
    dCam.className='sdot'+(s.stream?' ok':'');
    dRec.className='sdot'+(s.perekam?' ok':'');
    dDet.className='sdot'+(s.detektor?' ok':'');
    const pt=s.ptz_patrol||{};
    if(dPat)dPat.className='sdot'+(pt.enabled?(pt.active_window?' ok':' warn'):'');
    const patLbl=$('t-patrol');
    if(patLbl){
      patLbl.textContent=pt.enabled?`Patroli Putar PTZ: ${pt.time_start||'21:00'}–${pt.time_end||'05:00'} · tiap ${pt.interval_min||25} menit${pt.active_window?' (Aktif Malam Ini)':''}${pt.last_time?' · Terakhir '+pt.last_time:''}`:'Patroli Putar PTZ: Nonaktif';
    }
    $('t-last').textContent=s.last_person||'Belum ada deteksi';
    $('t-counts').textContent=(isVercel&&!tunnelActive)?`${s.isi.foto.n} kejadian di cloud`:`${s.isi.foto.n} foto · ${s.isi.klip.n} klip · ${s.isi.rekaman.n} rekaman`;
    const pct=Math.min(100,Math.round(100*(s.disk_total_gb-s.disk_free_gb)/Math.max(1,s.disk_total_gb)));
    $('t-disk').textContent=`${s.disk_free_gb} GB kosong`;
    const bar=$('t-bar');bar.style.width=pct+'%';bar.className=pct>90||s.disk_free_gb<3?'bad':pct>75||s.disk_free_gb<6?'warn':'';
    $('t-ret').textContent=`Dari ${s.disk_total_gb} GB · Retensi ${s.retensi_hari} hari`;
    const sb=s.supabase||{};
    $('t-net').textContent=isVercel?(tunnelActive?'Tunnel Aktif':'Cloud Only'):(tunnelActive?'Lokal + Tunnel':'Wi-Fi Lokal');
    const aiTxt=s.ai_label&&s.ai_label!=='Off'?`${s.ai_label} ON`:(s.gemini_on?'AI ON':'Lokal');
    $('t-ai').textContent=`DB: ${sb.schema_ready?'Aktif':'Perlu SQL'} · AI: ${aiTxt}`+(s.tailscale_ip?` · TS: ${s.tailscale_ip}`:'');
    const tSet=$('tile-set');
    if(tSet){
      tSet.classList.toggle('tap',userRole!=='viewer');
      const chev=tSet.querySelector('svg');
      if(chev)chev.style.display=userRole==='viewer'?'none':'';
    }
    const qa=$('qa-alarm');
    if(qa){
      qa.classList.toggle('danger-on',!!s.instant_alarm);
      qa.querySelector('span').textContent=s.instant_alarm?'Siaga: ON':'Siaga Penuh';
    }
    const diag=s.camera_diag||{};
    const hostEl=$('cam-host-pill');
    if(hostEl&&diag.host)hostEl.textContent=diag.host;
    const ov=$('live-ov'),ovm=$('lov-msg');
    if(ov&&ovm&&!s.stream&&diag.message)ovm.textContent=diag.message;
    const ac=$('alert-callout');
    if(ac){
      const ls=s.latest_suspicious;
      if(ls&&ls.uid){
        ac.classList.add('show');
        $('ac-title').textContent=`Mencurigakan: ${ls.label}`+(ls.reasons&&ls.reasons.length?` (${ls.reasons[0]})`:'');
        $('ac-time').textContent=fmtIso(ls.detected_at);
      }else ac.classList.remove('show');
    }
  }
}

async function loadStatus(){
  try{
    const s=await(await apiFetch('/api/status')).json();
    $('offline-banner').classList.remove('show');
    try{localStorage.setItem('cctv_cache_status',JSON.stringify(s))}catch{}
    const prevCamCount=cameras.length;
    const prevRole=userRole;
    lastStatus=s;
    isVercel=!!s.is_vercel;
    tunnelActive=!!s.tunnel_active;
    userRole=s.user_role||'admin';
    localStorage.setItem('cctv_role',userRole);
    webrtcReady=!!s.webrtc_ready;
    if(Array.isArray(s.cameras)&&s.cameras.length){
      cameras=s.cameras.filter(c=>c.enabled!==false);
      if(!activeCamId||!cameras.some(c=>c.id===activeCamId))activeCamId=cameras[0].id;
    }
    const sb=s.supabase||{};
    $('sql-banner').classList.toggle('show',!!(userRole!=='viewer'&&sb.configured&&!sb.schema_ready));
    if(sb.sql_editor_url)$('open-sql').href=sb.sql_editor_url;
    applyRoleLocks();
    updateLiveTelemetry();
    if(tab==='live'&&(prevRole!==userRole||(cameras.length!==prevCamCount&&cameras.length>1)))renderLive();

    const ls=s.latest_suspicious;
    if(ls&&ls.uid){
      if(lastSusUid!==null&&ls.uid!==lastSusUid){
        const rsn=(ls.reasons&&ls.reasons.length)?` (${ls.reasons.join(', ')})`:'';
        toast(`PERINGATAN: ${ls.label}${rsn}`,true);
        if(tab!=='events')$('ev-badge').classList.add('show');
        if(sirenOn)playSiren(3);
        if('Notification' in window&&Notification.permission==='granted'){
          try{new Notification('CCTV Satpam: Mencurigakan!',{body:`${ls.label}${rsn}`,icon:'/icon.svg',tag:ls.uid})}catch{}
        }
      }
      lastSusUid=ls.uid;
    }else if(lastSusUid===null){
      lastSusUid='';
    }
  }catch(e){
    if(e.message!=='auth'){
      $('hdr-dot').className='sdot';
      $('sub-hdr').textContent='Offline · Memakai cache tersimpan';
      if(!lastStatus){
        try{
          const cached=JSON.parse(localStorage.getItem('cctv_cache_status')||'null');
          if(cached){
            lastStatus=cached;
            isVercel=!!cached.is_vercel;
            userRole=cached.user_role||userRole;
            applyRoleLocks();
            updateLiveTelemetry();
          }
        }catch{}
      }
      if(IS_STANDALONE)$('offline-banner').classList.add('show');
    }
  }
}

/* ---------- TAB 1: LIVE COMMAND CENTER (WebRTC + MJPEG + Snapshot + PTZ + Multi-Kamera) ---------- */
function renderLive(){
  clearTimeout(liveTimer);
  stopRtc();
  const isAdmin=userRole!=='viewer';
  const camQs=activeCamId?`&camera_id=${encodeURIComponent(activeCamId)}`:'';
  const snapHref=mediaUrl(`/live.jpg?t=${Date.now()}${camQs}`);
  const camBarHtml=cameras.length>1?`
    <div class="cam-bar" id="cam-bar">
      ${cameras.map(c=>`<button type="button" class="chip ${!gridView&&activeCamId===c.id?'on':''}" data-cam="${esc(c.id)}">${esc(c.name)}</button>`).join('')}
      <button type="button" class="chip ${gridView?'on':''}" id="btn-grid22">Grid 2×2 (${cameras.length})</button>
    </div>`:'';

  const stageBody=gridView&&cameras.length>1?`
    <div class="cam-grid" id="cam-grid">
      ${cameras.slice(0,4).map(c=>`
        <div class="cam-cell" data-focuscam="${esc(c.id)}">
          <img data-gcam="${esc(c.id)}" src="${esc(mediaUrl(`/live.jpg?camera_id=${encodeURIComponent(c.id)}&t=${Date.now()}`))}" alt="${esc(c.name)}">
          <span class="cam-cap">${esc(c.name)}</span>
        </div>`).join('')}
    </div>`:`
    <div class="live-box zoom-stage" id="live-box">
      <video id="live-vid" autoplay playsinline muted></video>
      <img id="live" alt="Siaran langsung CCTV" style="display:none">
      <button type="button" class="zoom-reset" id="live-zreset">1× Reset</button>
      <div class="live-overlay show" id="live-ov">
        <div style="width:48px;height:48px;border-radius:15px;background:rgba(59,130,246,.16);color:var(--ac);display:grid;place-items:center">${ICO.cam}</div>
        <h3 id="lov-title">Menghubungkan ke Kamera...</h3>
        <p id="lov-msg">Mengambil gambar langsung dari kamera rumah.</p>
        <div class="actions" style="margin-top:4px">
          ${isAdmin?`<button class="btn pri" id="lov-scan">${ICO.wifi} Pindai Kamera</button>`:''}
          <button class="btn" id="lov-retry">Muat Ulang</button>
        </div>
      </div>
      <div class="live-hud-top">
        <div class="live-badge off" id="lbadge"><i></i><span id="lstate">MEMUAT</span></div>
        <div style="display:flex;gap:6px;align-items:center">
          <span class="live-badge" id="cam-host-pill" style="font-weight:700;display:none"></span>
          ${(window.AndroidBridge&&AndroidBridge.isPiPSupported&&AndroidBridge.isPiPSupported())?`<button class="hud-btn" id="hud-pip" title="Jendela melayang (PiP)">${ICO.pip}</button>`:''}
          <button class="hud-btn" id="hud-fs" title="Layar penuh">${ICO.fs}</button>
        </div>
      </div>
    </div>`;

  $('v').innerHTML=`
  <div class="live-shell">
    <div>
      ${camBarHtml}
      <div class="live-stage">
        ${stageBody}
        <div class="live-meta-bar">
          <span id="lmeta" style="min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">Menunggu frame...</span>
          <div style="display:flex;align-items:center;gap:8px;flex-shrink:0">
            ${gridView?'':`<div class="mode-pills" id="mode-pills" title="Mode streaming video">
              <button type="button" data-lm="webrtc" class="${liveMode==='webrtc'?'on':''}">WebRTC</button>
              <button type="button" data-lm="mjpeg" class="${liveMode==='mjpeg'?'on':''}">MJPEG</button>
              <button type="button" data-lm="snapshot" class="${liveMode==='snapshot'?'on':''}">Hemat</button>
            </div>`}
            <span id="lclock" style="font-variant-numeric:tabular-nums;font-weight:700"></span>
          </div>
        </div>
      </div>

      <div class="qgrid five">
        ${isAdmin?`<button class="qtile" id="qa-alarm"><div class="qi">${ICO.shield}</div><span>Siaga Penuh</span></button>`:`<button class="qtile" id="qa-events"><div class="qi">${ICO.shield}</div><span>Kejadian</span></button>`}
        <button class="qtile" id="qa-ai">
          <div class="qi">${ICO.spark}</div>
          <span>Analisis AI</span>
        </button>
        <button class="qtile" id="qa-plate">
          <div class="qi">${ICO.plate}</div>
          <span>Scan Plat</span>
        </button>
        ${isAdmin?`<button class="qtile ${ptzOpen?'danger-on':''}" id="qa-ptz"><div class="qi">${ICO.ptz}</div><span>Geser PTZ</span></button>`:`<a class="qtile" href="${esc(snapHref)}" download="cctv_snapshot.jpg" id="qa-snap"><div class="qi">${ICO.cam}</div><span>Simpan Foto</span></a>`}
        <button class="qtile" id="qa-pause">
          <div class="qi" id="qa-pause-i">${livePaused?ICO.play:ICO.pause}</div>
          <span id="qa-pause-t">${livePaused?'Lanjutkan':'Jeda Live'}</span>
        </button>
      </div>

      ${isAdmin?`
      <div class="ptz-card ${ptzOpen?'show':''}" id="ptz-card">
        <div class="ai-live-head">
          <b style="font-size:13.5px;display:flex;align-items:center;gap:6px">${ICO.ptz} Kontrol Geser PTZ (ONVIF)</b>
          <div class="actions">
            <a class="mini" href="${esc(snapHref)}" download="cctv_snapshot.jpg">Simpan Foto</a>
            <button class="mini" type="button" id="ptz-load-pre">Muat Preset</button>
          </div>
        </div>
        <div class="ptz-layout">
          <div class="ptz-pad">
            <div></div><button type="button" class="ptz-btn" data-ptz="up" title="Geser Atas">▲</button><div></div>
            <button type="button" class="ptz-btn" data-ptz="left" title="Geser Kiri">◀</button>
            <button type="button" class="ptz-btn stop" data-ptz="stop" title="Berhenti">■</button>
            <button type="button" class="ptz-btn" data-ptz="right" title="Geser Kanan">▶</button>
            <div></div><button type="button" class="ptz-btn" data-ptz="down" title="Geser Bawah">▼</button><div></div>
          </div>
          <div class="ptz-zoom">
            <button type="button" class="ptz-btn" data-ptz="zoom_in" title="Perbesar (Zoom In)">+</button>
            <button type="button" class="ptz-btn" data-ptz="zoom_out" title="Perkecil (Zoom Out)">−</button>
          </div>
          <div class="ptz-presets">
            <div style="font-size:11.5px;color:var(--mut);font-weight:700;margin-bottom:6px">Preset Posisi Kamera</div>
            <div class="actions" id="ptz-pre-list"><span style="font-size:12px;color:var(--mut)">Ketuk "Muat Preset" untuk membaca preset ONVIF kamera.</span></div>
            <div style="display:flex;gap:6px;margin-top:8px">
              <input id="ptz-pre-name" type="text" placeholder="Nama posisi (mis. Pagar)" style="flex:1;padding:6px 10px;border-radius:10px;border:1px solid var(--line);background:var(--surf);font-size:12.5px">
              <button class="mini pri" type="button" id="ptz-save-pre">+ Simpan</button>
            </div>
          </div>
        </div>
      </div>`:''}

      <div class="ai-live-card" id="live-ai-card">
        <div class="ai-live-head">
          <b style="font-size:13.5px;display:flex;align-items:center;gap:6px">${ICO.spark} <span id="lac-prov">Analisis AI Live</span></b>
          <span class="risk-pill normal" id="lac-risk">NORMAL</span>
        </div>
        <div id="lac-sum" style="font-size:13.5px;line-height:1.5"></div>
        <div class="badges" id="lac-tags" style="margin-top:8px"></div>
        <div class="actions" style="margin-top:10px;justify-content:space-between;align-items:center">
          <span id="lac-ts" style="font-size:11.5px;color:var(--mut)"></span>
          <button class="mini pri" type="button" id="lac-ask">Tanya AI Lebih Lanjut →</button>
        </div>
      </div>
    </div>

    <div>
      <div class="bento">
        <div class="tile span2">
          <div class="tile-head"><span class="tile-lbl">Kesehatan Sistem &amp; Patroli</span></div>
          <div class="stat-row">
            <span class="stat-chip"><i class="sdot" id="d-cam"></i>Kamera</span>
            <span class="stat-chip"><i class="sdot" id="d-rec"></i>Rekam 24J</span>
            <span class="stat-chip"><i class="sdot" id="d-det"></i>Detektor AI</span>
            <span class="stat-chip"><i class="sdot" id="d-pat"></i>Patroli PTZ</span>
          </div>
          <div class="tile-sub" id="t-patrol" style="margin-top:7px">Patroli Putar PTZ: 21:00–05:00</div>
        </div>
        <div class="tile span2 tap" id="tile-ev">
          <div class="tile-head"><span class="tile-lbl">Deteksi Terakhir</span>${ICO.chev}</div>
          <div class="tile-val" id="t-last">Memuat...</div>
          <div class="tile-sub" id="t-counts">-</div>
        </div>
        <div class="tile">
          <div class="tile-lbl">Penyimpanan</div>
          <div class="tile-val" id="t-disk">-</div>
          <div class="pbar"><i id="t-bar" style="width:0"></i></div>
          <div class="tile-sub" id="t-ret">-</div>
        </div>
        <div class="tile ${isAdmin?'tap':''}" id="tile-set">
          <div class="tile-head"><span class="tile-lbl">Jaringan &amp; AI</span>${isAdmin?ICO.chev:''}</div>
          <div class="tile-val" id="t-net">-</div>
          <div class="tile-sub" id="t-ai">-</div>
        </div>
      </div>

      <div class="alert-callout" id="alert-callout">
        <div><b id="ac-title">Aktivitas Mencurigakan</b><span id="ac-time">-</span></div>
        ${ICO.chev}
      </div>

      <div class="mini-feed" id="live-recent">
        <div class="mini-feed-head">
          <span class="tile-lbl">Kejadian Terbaru</span>
          <button class="mini" type="button" id="mf-all">Lihat Semua →</button>
        </div>
        <div id="mf-rows"><span class="tile-sub">Memuat kejadian terbaru...</span></div>
      </div>
    </div>
  </div>`;

  // Wire Multi-Camera Switcher & Grid 2x2
  document.querySelectorAll('#cam-bar [data-cam]').forEach(b=>b.onclick=()=>{
    haptic(10);activeCamId=b.dataset.cam;gridView=false;renderLive();
  });
  if($('btn-grid22'))$('btn-grid22').onclick=()=>{haptic(12);gridView=!gridView;renderLive()};
  document.querySelectorAll('[data-focuscam]').forEach(el=>el.onclick=()=>{
    haptic(12);activeCamId=el.dataset.focuscam;gridView=false;renderLive();
  });

  if(gridView&&cameras.length>1){
    const tickGrid=()=>{
      if(tab!=='live'||!gridView||livePaused)return;
      const now=Date.now();
      document.querySelectorAll('#cam-grid img[data-gcam]').forEach(gimg=>{
        gimg.src=mediaUrl(`/live.jpg?camera_id=${encodeURIComponent(gimg.dataset.gcam)}&t=${now}`);
      });
      if($('lmeta'))$('lmeta').textContent=`Grid ${cameras.length} Kamera · Ketuk untuk perbesar`;
      if($('lclock'))$('lclock').textContent=new Date().toLocaleTimeString('id-ID');
      gridTimer=setTimeout(tickGrid,1500);
    };
    tickGrid();
  }else{
    const im=$('live'),vid=$('live-vid'),ov=$('live-ov'),badge=$('lbadge'),st=$('lstate'),meta=$('lmeta');
    const tickSnap=()=>{
      if(tab==='live'&&!livePaused&&liveMode==='snapshot'){
        im.src=mediaUrl(`/live.jpg?t=${Date.now()}${camQs}`);
      }
    };
    const startMjpeg=()=>{
      stopRtc();clearTimeout(liveTimer);
      vid.style.display='none';im.style.display='block';ov.classList.remove('show');
      badge.className='live-badge';st.textContent='MJPEG LIVE';
      meta.textContent='Streaming MJPEG Mulus';
      im.onload=()=>{ov.classList.remove('show');im.style.display='block';if($('lclock'))$('lclock').textContent=new Date().toLocaleTimeString('id-ID')};
      im.onerror=()=>{
        liveMode='snapshot';localStorage.setItem('cctv_live_mode','snapshot');
        document.querySelectorAll('#mode-pills button').forEach(x=>x.classList.toggle('on',x.dataset.lm==='snapshot'));
        toast('MJPEG belum tersedia, beralih ke mode Hemat.');
        startLiveStream();
      };
      im.src=mediaUrl(`/api/live/mjpeg?t=${Date.now()}${camQs}`);
    };
    const startWebRtc=async()=>{
      stopRtc();clearTimeout(liveTimer);
      if(!window.RTCPeerConnection){liveMode='mjpeg';startMjpeg();return}
      im.style.display='none';vid.style.display='block';ov.classList.add('show');
      if($('lov-title'))$('lov-title').textContent='Menyambung Video WebRTC...';
      if($('lov-msg'))$('lov-msg').textContent='Negosiasi streaming 30 FPS dengan go2rtc laptop rumah.';
      try{
        const pc=new RTCPeerConnection({iceServers:[{urls:'stun:stun.l.google.com:19302'}]});
        rtcPc=pc;
        pc.addTransceiver('video',{direction:'recvonly'});
        pc.addTransceiver('audio',{direction:'recvonly'});
        pc.ontrack=ev=>{
          if(ev.streams&&ev.streams[0])vid.srcObject=ev.streams[0];
          else{const ms=new MediaStream([ev.track]);vid.srcObject=ms}
          vid.play().catch(()=>{});
          ov.classList.remove('show');
          badge.className='live-badge';st.textContent='WEBRTC 30FPS';
          meta.textContent='Video Real-Time WebRTC Aktif';
        };
        const offer=await pc.createOffer();
        await pc.setLocalDescription(offer);
        await new Promise(res=>{
          if(pc.iceGatheringState==='complete')return res();
          const t=setTimeout(res,1800);
          pc.onicegatheringstatechange=()=>{if(pc.iceGatheringState==='complete'){clearTimeout(t);res()}};
        });
        const r=await apiFetch('/api/rtc/offer',{
          method:'POST',headers:{'Content-Type':'application/json'},
          body:JSON.stringify({sdp:pc.localDescription.sdp,type:'offer',camera_id:activeCamId}),
        });
        const d=await r.json();
        if(!r.ok||!d.sdp)throw new Error(d.detail||'WebRTC belum aktif');
        await pc.setRemoteDescription({type:'answer',sdp:d.sdp});
      }catch(e){
        stopRtc();
        if(e.message!=='auth'){
          toast((e.message||'WebRTC belum siap')+' · Beralih otomatis ke Hemat.');
          liveMode='snapshot';localStorage.setItem('cctv_live_mode','snapshot');
          document.querySelectorAll('#mode-pills button').forEach(x=>x.classList.toggle('on',x.dataset.lm==='snapshot'));
          startLiveStream();
        }
      }
    };
    const startLiveStream=()=>{
      if(livePaused){badge.className='live-badge paused';st.textContent='JEDA';return}
      if(liveMode==='webrtc'){startWebRtc();return}
      if(liveMode==='mjpeg'){startMjpeg();return}
      stopRtc();vid.style.display='none';
      im.onload=()=>{
        ov.classList.remove('show');im.style.display='block';
        const modeLbl=!isVercel?'LIVE LOKAL':(tunnelActive?'LIVE TUNNEL':'MODE CLOUD');
        const delayMs=!isVercel?950:(tunnelActive?1300:5000);
        if(!livePaused){badge.className='live-badge';st.textContent=modeLbl}
        meta.textContent=`${modeLbl} · Aktif`;
        if($('lclock'))$('lclock').textContent=new Date().toLocaleTimeString('id-ID');
        clearTimeout(liveTimer);liveTimer=setTimeout(tickSnap,delayMs);
      };
      im.onerror=()=>{
        im.style.display='none';ov.classList.add('show');
        badge.className='live-badge off';st.textContent='OFFLINE';
        meta.textContent='Menunggu gambar dari kamera';
        const d=(lastStatus&&lastStatus.camera_diag)||{};
        if($('lov-title'))$('lov-title').textContent=tunnelActive||!isVercel?'Kamera Tidak Merespons':'Laptop Server Offline';
        if($('lov-msg'))$('lov-msg').textContent=d.message||'Pastikan kamera menyala di Wi-Fi rumah, lalu ketuk Pindai Kamera.';
        clearTimeout(liveTimer);liveTimer=setTimeout(tickSnap,3500);
      };
      tickSnap();
    };

    document.querySelectorAll('#mode-pills button').forEach(b=>b.onclick=()=>{
      haptic(10);liveMode=b.dataset.lm;localStorage.setItem('cctv_live_mode',liveMode);
      document.querySelectorAll('#mode-pills button').forEach(x=>x.classList.toggle('on',x===b));
      livePaused=false;
      if($('qa-pause-i'))$('qa-pause-i').innerHTML=ICO.pause;
      if($('qa-pause-t'))$('qa-pause-t').textContent='Jeda Live';
      startLiveStream();
    });
    const toggleFs=()=>{const b=$('live-box');if(document.fullscreenElement)document.exitFullscreen();else if(b.requestFullscreen)b.requestFullscreen()};
    $('hud-fs').onclick=toggleFs;
    if($('hud-pip'))$('hud-pip').onclick=()=>{haptic(15);try{AndroidBridge.enterPiP()}catch{}};
    attachZoom($('live-box'),im,$('live-zreset'));
    $('lov-retry').onclick=()=>{haptic(12);startLiveStream()};
    if($('lov-scan'))$('lov-scan').onclick=()=>{haptic(15);window.openTab('settings')};
    $('qa-pause').onclick=()=>{
      haptic(12);livePaused=!livePaused;
      $('qa-pause-i').innerHTML=livePaused?ICO.play:ICO.pause;
      $('qa-pause-t').textContent=livePaused?'Lanjutkan':'Jeda Live';
      if(livePaused){badge.className='live-badge paused';st.textContent='JEDA';clearTimeout(liveTimer);stopRtc();if(liveMode==='mjpeg')im.src=''}
      else startLiveStream();
    };
    if(lastStatus&&lastStatus.camera_diag&&lastStatus.camera_diag.host){
      $('cam-host-pill').style.display='inline-flex';
      $('cam-host-pill').textContent=lastStatus.camera_diag.host;
    }
    startLiveStream();
  }

  // Wire PTZ ONVIF controls (Admin)
  if(isAdmin&&$('qa-ptz')){
    $('qa-ptz').onclick=()=>{
      haptic(12);ptzOpen=!ptzOpen;
      $('qa-ptz').classList.toggle('danger-on',ptzOpen);
      $('ptz-card').classList.toggle('show',ptzOpen);
    };
    document.querySelectorAll('[data-ptz]').forEach(btn=>btn.onclick=async()=>{
      haptic(18);btn.disabled=true;
      try{
        const r=await apiFetch('/api/ptz/move',{
          method:'POST',headers:{'Content-Type':'application/json'},
          body:JSON.stringify({camera_id:activeCamId,direction:btn.dataset.ptz,speed:0.55,duration:0.45}),
        });
        const d=await r.json();
        toast(d.message||d.error||(d.ok?'Kamera digeser!':'PTZ gagal.'),!d.ok);
      }catch(e){if(e.message!=='auth')toast('Gagal mengirim perintah PTZ',true)}
      btn.disabled=false;
    });
    const loadPresets=async()=>{
      const box=$('ptz-pre-list');if(!box)return;
      box.innerHTML='<span style="font-size:12px;color:var(--mut)">Memuat preset ONVIF...</span>';
      try{
        const r=await apiFetch(`/api/ptz/presets?camera_id=${encodeURIComponent(activeCamId)}`);
        const d=await r.json();
        if(!d.ok){box.innerHTML=`<span style="font-size:12px;color:var(--mut)">${esc(d.error||'ONVIF belum aktif di kamera.')}</span>`;return}
        const ps=d.presets||[];
        if(!ps.length){box.innerHTML='<span style="font-size:12px;color:var(--mut)">Belum ada preset. Arahkan kamera lalu klik + Simpan.</span>';return}
        box.innerHTML=ps.map(p=>`<button type="button" class="chip" data-ptzgoto="${esc(p.token)}">${esc(p.name)}</button>`).join('');
        box.querySelectorAll('[data-ptzgoto]').forEach(b=>b.onclick=async()=>{
          haptic(15);
          const rr=await apiFetch('/api/ptz/preset',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({camera_id:activeCamId,action:'goto',token:b.dataset.ptzgoto})});
          const dd=await rr.json();
          toast(dd.message||dd.error||'Menuju preset...',!dd.ok);
        });
      }catch{box.innerHTML='<span style="font-size:12px;color:var(--mut)">Gagal membaca preset.</span>'}
    };
    if($('ptz-load-pre'))$('ptz-load-pre').onclick=()=>{haptic(12);loadPresets()};
    if($('ptz-save-pre'))$('ptz-save-pre').onclick=async()=>{
      const nm=$('ptz-pre-name').value.trim();if(!nm){toast('Isi nama preset terlebih dahulu',true);return}
      haptic(15);
      const r=await apiFetch('/api/ptz/preset',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({camera_id:activeCamId,action:'set',name:nm})});
      const d=await r.json();
      toast(d.message||d.error||'Preset disimpan',!d.ok);
      if(d.ok){$('ptz-pre-name').value='';loadPresets()}
    };
  }

  $('tile-ev').onclick=()=>{haptic(12);window.openTab('events')};
  if($('tile-set'))$('tile-set').onclick=()=>{if(userRole==='viewer')return;haptic(12);window.openTab('settings')};
  $('mf-all').onclick=()=>{haptic(12);window.openTab('events')};
  $('alert-callout').onclick=()=>{haptic(15);evSus=true;window.openTab('events')};
  if($('qa-events'))$('qa-events').onclick=()=>{haptic(12);window.openTab('events')};
  $('lac-ask').onclick=()=>{haptic(12);openAiDrawer('Berdasarkan kondisi kamera sekarang dan kejadian hari ini, apakah rumah aman?')};
  if($('qa-plate'))$('qa-plate').onclick=async()=>{
    haptic(18);
    const btn=$('qa-plate'),lbl=btn.querySelector('span');
    btn.disabled=true;lbl.textContent='Memindai...';
    try{
      const r=await apiFetch(`/api/plates/scan-live?camera_id=${encodeURIComponent(activeCamId)}`,{method:'POST'});
      const d=await r.json();
      if(!r.ok){toast(d.detail||'Scan plat gagal',true)}
      else{
        const res=d.result||{};
        $('lac-prov').textContent='Scan Plat & Kendaraan Live';
        $('lac-risk').textContent=res.has_vehicle?(res.plate_number?'TERBACA':'KENDARAAN'):'KOSONG';
        $('lac-risk').className='risk-pill '+(res.plate_number?'normal':'waspada');
        if(!res.has_vehicle){
          $('lac-sum').textContent='Tidak ada mobil atau motor terlihat di frame kamera saat ini.';
          $('lac-tags').innerHTML='';
        }else{
          const model=[res.vehicle_type,res.vehicle_brand,res.vehicle_model,res.vehicle_color].filter(Boolean).join(' ');
          $('lac-sum').textContent=(model||'Kendaraan terdeteksi')+(res.notes?` — ${res.notes}`:'')+(d.saved?` · Tersimpan ke database plat (kunjungan ke-${d.saved.visit_count}).`:'');
          const tgs=[];
          if(res.plate_number)tgs.push(`<span class="plate-box" style="font-size:13px;padding:3px 9px">${esc(res.plate_number)}</span>`);
          if(res.vehicle_type)tgs.push(`<span class="b">${esc(res.vehicle_type)}</span>`);
          if(res.vehicle_brand||res.vehicle_model)tgs.push(`<span class="b">${esc([res.vehicle_brand,res.vehicle_model].filter(Boolean).join(' '))}</span>`);
          if(res.vehicle_color)tgs.push(`<span class="b">${esc(res.vehicle_color)}</span>`);
          tgs.push('<button type="button" class="mini pri" onclick="window.openTab(\'plates\')">Buka Ranking Plat →</button>');
          $('lac-tags').innerHTML=tgs.join('');
          if(d.saved)toast(`Plat ${d.saved.plate_number} (${model}) masuk database!`);
        }
        $('lac-ts').textContent='Dipindai pukul '+(d.checked_at||new Date().toLocaleTimeString('id-ID'));
        $('live-ai-card').classList.add('show');
      }
    }catch(e){if(e.message!=='auth')toast('Gagal memindai plat live',true)}
    btn.disabled=false;lbl.textContent='Scan Plat';
  };
  $('qa-ai').onclick=async()=>{
    haptic(18);
    const btn=$('qa-ai'),lbl=btn.querySelector('span');
    btn.disabled=true;lbl.textContent='Menganalisis...';
    try{
      const r=await apiFetch('/api/ai/analyze-live',{method:'POST'});
      const d=await r.json();
      if(!r.ok){toast(d.detail||'Analisis AI gagal',true)}
      else{
        const a=d.analysis||{};
        const rk=(a.risk_level||'normal').toLowerCase();
        $('lac-prov').textContent=a.provider||'Analisis AI Live';
        $('lac-risk').textContent=rk.toUpperCase();
        $('lac-risk').className='risk-pill '+(rk==='mencurigakan'?'mencurigakan':rk==='waspada'?'waspada':'normal');
        $('lac-sum').textContent=a.summary||'Tidak ada ringkasan.';
        const tgs=[];
        if(a.plate_number&&a.plate_number!=='-')tgs.push(`<span class="b" style="border-color:var(--ac);color:var(--ac)">Plat: ${esc(a.plate_number)}</span>`);
        if(a.clothing_desc&&a.clothing_desc!=='-')tgs.push(`<span class="b">Pakaian: ${esc(a.clothing_desc)}</span>`);
        if(a.vehicle_desc&&a.vehicle_desc!=='-')tgs.push(`<span class="b">Kendaraan: ${esc(a.vehicle_desc)}</span>`);
        if(a.age_range&&a.age_range!=='Tidak jelas')tgs.push(`<span class="b">Usia: ${esc(a.age_range)}</span>`);
        $('lac-tags').innerHTML=tgs.join('');
        $('lac-ts').textContent='Dianalisis pukul '+(d.checked_at||new Date().toLocaleTimeString('id-ID'));
        $('live-ai-card').classList.add('show');
      }
    }catch(e){if(e.message!=='auth')toast('Gagal menjalankan analisis AI live',true)}
    btn.disabled=false;lbl.textContent='Analisis AI';
  };
  if($('qa-alarm'))$('qa-alarm').onclick=async()=>{
    haptic(25);
    const next=!(lastStatus&&lastStatus.instant_alarm);
    try{
      const r=await apiFetch('/api/alarm',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({instant_alarm:next})});
      if(r.ok){
        if(lastStatus)lastStatus.instant_alarm=next;
        updateLiveTelemetry();
        toast(next?'Mode Siaga Penuh AKTIF! Semua orang langsung ditandai mencurigakan.':'Mode Siaga Penuh dimatikan.');
      }else{const d=await r.json().catch(()=>({}));toast(d.detail||'Gagal mengubah mode siaga',true)}
    }catch{toast('Gagal mengubah mode siaga',true)}
  };
  updateLiveTelemetry();

  const renderRecentRows=items=>{
    const box=$('mf-rows');if(!box)return;
    if(!items.length){box.innerHTML='<span class="tile-sub">Belum ada kejadian tercatat.</span>';return}
    box.innerHTML=items.map(e=>{
      const pUrl=e.photo_url?mediaUrl(e.photo_url):'';
      const th=pUrl?`<img src="${esc(pUrl)}" loading="lazy" alt="">`:`<div style="width:54px;height:36px;border-radius:8px;background:var(--surf);display:grid;place-items:center;font-size:11px;color:var(--mut)">AI</div>`;
      const sub=e.ai_summary||(e.colors&&e.colors.length?e.colors.join(' · '):fmtIso(e.detected_at));
      return `<div class="mf-row" ${pUrl?`data-lb="${esc(pUrl)}" data-cap="${esc(fmtIso(e.detected_at))}" data-name="${esc(e.local_photo||'kejadian.jpg')}" data-ev="${esc(e.uid)}" data-ai="${esc(e.ai_summary||'')}"`:''}>
        ${th}
        <div class="mf-meta">
          <b style="color:${e.suspicious?'var(--bad)':'var(--tx)'}">${e.suspicious?'MENCURIGAKAN · ':''}${esc(e.label)} · ${esc(fmtIso(e.detected_at))}</b>
          <span>${esc(sub)}</span>
        </div>
        ${ICO.chev}
      </div>`;
    }).join('');
  };
  apiFetch('/api/events?limit=3').then(r=>r.json()).then(res=>{
    const items=res.items||[];
    try{localStorage.setItem('cctv_cache_recent',JSON.stringify(items))}catch{}
    renderRecentRows(items);
  }).catch(()=>{
    try{const cached=JSON.parse(localStorage.getItem('cctv_cache_recent')||'null');if(cached)renderRecentRows(cached)}catch{}
  });
}

/* ---------- TAB 2: KEJADIAN AI & TAB 3: GALERI TERPADU + TIMELINE 24 JAM ---------- */
function eventCardHtml(e){
  const isAdmin=userRole!=='viewer';
  const tagCls=e.suspicious?'sus':e.category;
  const tagTxt=e.suspicious?'MENCURIGAKAN':(e.label||'ORANG').toUpperCase();
  const pUrl=e.photo_url?mediaUrl(e.photo_url):'';
  const cUrl=e.clip_url?mediaUrl(e.clip_url):'';
  const img=pUrl
    ?`<img loading="lazy" src="${esc(pUrl)}" data-lb="${esc(pUrl)}" data-cap="${esc(fmtIso(e.detected_at))}" data-name="${esc(e.local_photo||'kejadian.jpg')}" data-ev="${esc(e.uid)}" data-ai="${esc(e.ai_summary||'')}">`
    :`<div class="empty" style="border:0;padding:30px;height:100%;justify-content:center">Tanpa foto</div>`;
  const badges=[];
  if(e.reasons&&e.reasons.length)e.reasons.forEach(r=>badges.push(`<span class="b red tap" data-filterq="${esc(r)}" title="Filter kejadian ini">${esc(r)}</span>`));
  if(e.colors&&e.colors.length)e.colors.forEach(c=>badges.push(`<span class="b tap" data-filterq="${esc(c)}" title="Cari ciri ini">${esc(c)}</span>`));
  if(e.est_height_cm)badges.push(`<span class="b">~${e.est_height_cm} cm</span>`);
  if(e.ai_age_range&&e.ai_age_range!=='Tidak jelas')badges.push(`<span class="b tap" data-filterq="${esc(e.ai_age_range)}">Usia: ${esc(e.ai_age_range)}</span>`);
  const aiBox=e.ai_summary?`<div class="ai-note">${esc(e.ai_summary)}</div>`:'';
  const shareTxt=`${e.suspicious?'[MENCURIGAKAN] ':''}${e.label||'Aktivitas'} · ${fmtIso(e.detected_at)}${e.ai_summary?'\n'+e.ai_summary:''}${e.colors&&e.colors.length?'\nCiri: '+e.colors.join(', '):''}`;
  const clipBtn=cUrl?`<button class="mini pri" data-vid="${esc(cUrl)}" data-cap="${esc(fmtIso(e.detected_at))}" data-name="${esc(e.local_clip||'klip.mp4')}" data-ai="${esc(e.ai_summary||'')}">Putar Klip</button>`:'';
  const shareBtn=`<button class="mini" data-share-t="${esc('CCTV Satpam: '+(e.label||'Kejadian'))}" data-share-b="${esc(shareTxt)}" data-share-u="${esc(pUrl||'')}">Bagikan</button>`;
  const dlBtn=pUrl?`<a class="mini" href="${esc(pUrl)}${pUrl.includes('?')?'&dl=1':'?dl=1'}" download="${esc(e.local_photo||'foto.jpg')}">Unduh</a>`:'';
  const delBtn=isAdmin?`<button class="mini bad" data-del-ev="${esc(e.uid)}">Hapus</button>`:'';
  return `<div class="c ${e.suspicious?'sus':''}">
    <div class="media">${img}<span class="tag ${tagCls}">${esc(tagTxt)}</span><span class="conf-pill">${Math.round((e.confidence||0)*100)}%</span></div>
    <div class="c-body">
      <div class="c-top"><div class="c-time">${esc(fmtIso(e.detected_at))}</div></div>
      ${badges.length?`<div class="badges">${badges.join('')}</div>`:''}
      ${aiBox}
      <div class="c-btns">${clipBtn}${shareBtn}${dlBtn}${delBtn}</div>
    </div></div>`;
}

function mediaCardHtml(f){
  const isAdmin=userRole!=='viewer';
  const u=mediaUrl(f.url||('/files/'+galKind+'/'+encodeURIComponent(f.name)));
  const th=mediaUrl(f.thumb_url||('/thumb/'+galKind+'/'+encodeURIComponent(f.name)));
  const dlHref=u+(u.includes('?')?'&dl=1':'?dl=1');
  const label=galKind==='foto'?'FOTO':galKind==='klip'?'KLIP':'24 JAM';
  const delAttr=(f.url&&f.uid)?`data-del-ev="${esc(f.uid)}"`:`data-del="${esc(f.name)}"`;
  const m=galKind==='foto'
    ?`<img loading="lazy" src="${f.thumb?esc(th):esc(u)}" data-lb="${esc(u)}" data-cap="${esc(f.time+(f.mb?' · '+f.mb+' MB':''))}" data-name="${esc(f.name)}" data-ev="${esc(f.url&&f.uid?f.uid:'')}">`
    :`<video controls preload="none" playsinline ${f.thumb?`poster="${esc(th)}"`:''} src="${esc(u)}"></video>`;
  return `<div class="c"><div class="media">${m}<span class="tag">${label}</span></div>
    <div class="c-body"><div class="c-top"><div class="c-time">${esc(f.time)}</div><div class="c-size">${f.mb?f.mb+' MB':'Cloud'}</div></div>
    <div class="c-btns"><a class="mini" href="${esc(dlHref)}" download="${esc(f.name)}">Unduh</a>${isAdmin?`<button class="mini bad" ${delAttr}>Hapus</button>`:''}</div></div></div>`;
}

function renderListShell(){
  const isEv=tab==='events';
  const isi=(lastStatus&&lastStatus.isi)||{foto:{n:0},klip:{n:0},rekaman:{n:0}};
  const segHtml=isEv?'':`
    <div class="seg" id="gal-seg">
      <button data-gk="rekaman" class="${galKind==='rekaman'?'on':''}">24 Jam <span class="cnt-pill">${isi.rekaman?isi.rekaman.n:0}</span></button>
      <button data-gk="klip" class="${galKind==='klip'?'on':''}">Klip <span class="cnt-pill">${isi.klip?isi.klip.n:0}</span></button>
      <button data-gk="foto" class="${galKind==='foto'?'on':''}">Foto <span class="cnt-pill">${isi.foto?isi.foto.n:0}</span></button>
    </div>`;
  const searchHtml=isEv?`
    <div class="search-wrap">${ICO.search}<input type="search" class="q-in" id="q" value="${esc(evQuery)}" placeholder="Cari kejadian: baju merah, motor, malam..."></div>`:'';
  const catChips=isEv?`
    <button class="chip bad ${evSus?'on':''}" data-cat="sus">Mencurigakan</button>
    <button class="chip ${evCat==='person'?'on':''}" data-cat="person">Orang</button>
    <button class="chip ${evCat==='vehicle'?'on':''}" data-cat="vehicle">Kendaraan</button>
    <button class="chip ${evCat==='animal'?'on':''}" data-cat="animal">Hewan</button>`:'';
  const tlToggle=(!isEv&&galKind==='rekaman')?`<button class="chip ${tlMode?'on':''}" id="tl-toggle">Timeline 24J</button>`:'';
  const csvBtn=isEv?`<a class="chip" href="${esc(mediaUrl('/api/events/export.csv?days=30'))}" download>Unduh CSV</a>`:'';
  $('v').innerHTML=`
    ${segHtml}
    <div class="filter-panel">
      ${searchHtml}
      <div class="chip-row">
        ${tlToggle}
        <button class="chip ${curDateChip==='all'?'on':''}" data-q="all">Semua</button>
        ${catChips}
        <button class="chip ${curDateChip==='today'?'on':''}" data-q="today">Hari Ini</button>
        <button class="chip ${curDateChip==='yest'?'on':''}" data-q="yest">Kemarin</button>
        <input type="date" class="date-in" id="d" value="${esc(curDate)}" title="Pilih tanggal">
        ${csvBtn}
        <span class="cnt-txt" id="cnt"></span>
      </div>
    </div>
    <div id="tl-host"></div>
    <div id="list-body"></div>`;

  if(!isEv){
    document.querySelectorAll('#gal-seg button').forEach(b=>b.onclick=()=>{
      haptic(10);galKind=b.dataset.gk;renderListShell();
    });
  }
  if($('tl-toggle'))$('tl-toggle').onclick=()=>{haptic(10);tlMode=!tlMode;renderListShell()};
  document.querySelectorAll('.chip[data-q]').forEach(c=>c.onclick=()=>{
    haptic(10);curDateChip=c.dataset.q;
    curDate=curDateChip==='today'?localDateStr(0):curDateChip==='yest'?localDateStr(1):'';
    $('d').value=curDate;
    document.querySelectorAll('.chip[data-q]').forEach(x=>x.classList.toggle('on',x.dataset.q===curDateChip));
    if(!isEv&&galKind==='rekaman'&&tlMode)loadTimeline();
    loadList(false);
  });
  document.querySelectorAll('.chip[data-cat]').forEach(c=>c.onclick=()=>{
    haptic(10);const v=c.dataset.cat;
    if(v==='sus'){evSus=!evSus;c.classList.toggle('on',evSus)}
    else{evCat=evCat===v?'':v;document.querySelectorAll('.chip[data-cat]:not([data-cat="sus"])').forEach(x=>x.classList.toggle('on',x.dataset.cat===evCat))}
    loadList(false);
  });
  $('d').onchange=()=>{
    curDate=$('d').value;curDateChip='';
    document.querySelectorAll('.chip[data-q]').forEach(c=>c.classList.remove('on'));
    if(!isEv&&galKind==='rekaman'&&tlMode)loadTimeline();
    loadList(false);
  };
  if($('q'))$('q').oninput=()=>{clearTimeout(qTimer);qTimer=setTimeout(()=>{evQuery=$('q').value.trim();loadList(false)},300)};
  if(!isEv&&galKind==='rekaman'&&tlMode)loadTimeline();
  loadList(false);
}

async function loadTimeline(){
  const host=$('tl-host');if(!host)return;
  const day=curDate||localDateStr(0);
  host.innerHTML='<div class="skel" style="height:260px;margin-bottom:14px"></div>';
  try{
    const qs=`date=${encodeURIComponent(day)}`+(activeCamId?`&camera_id=${encodeURIComponent(activeCamId)}`:'');
    const d=await(await apiFetch(`/api/timeline?${qs}`)).json();
    const segs=d.segments||[],evs=d.events||[];
    if(!segs.length){
      host.innerHTML=`<div class="tl-card"><div class="tl-wrap"><b style="font-size:14px">Timeline 24 Jam (${esc(day)})</b><p class="hint" style="margin:6px 0 0">${d.tunnel_active?'Belum ada segmen rekaman 24 jam pada tanggal ini. Pilih tanggal lain di atas.':'Tunnel laptop rumah sedang offline — nyalakan run_all.bat di laptop rumah untuk memutar timeline 24 jam.'}</p></div></div>`;
      return;
    }
    const segHtml=segs.map((s,idx)=>{
      const left=(s.start_sec/86400)*100;
      const wid=Math.max(0.35,((s.end_sec-s.start_sec)/86400)*100);
      return `<div class="tl-seg" data-sidx="${idx}" style="left:${left.toFixed(3)}%;width:${wid.toFixed(3)}%" title="${esc(s.time)} (${s.mb} MB)"></div>`;
    }).join('');
    const pinHtml=evs.map((e,idx)=>{
      const left=(e.sec/86400)*100;
      return `<div class="tl-pin ${e.suspicious?'sus':''}" data-eidx="${idx}" style="left:${left.toFixed(3)}%" title="${fmtSec(e.sec)} · ${esc(e.label)}"></div>`;
    }).join('');
    host.innerHTML=`
      <div class="tl-card">
        <div class="tl-player"><video id="tl-vid" controls playsinline></video></div>
        <div class="tl-ctrl">
          <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap">
            <b id="tl-now" style="font-size:13.5px;font-variant-numeric:tabular-nums">--:--:--</b>
            <span id="tl-seg-lbl" style="font-size:12px;color:var(--mut)">${segs.length} segmen · ${evs.length} kejadian AI</span>
          </div>
          <div class="actions">
            <button type="button" class="mini" id="tl-bk">−15d</button>
            <button type="button" class="mini" id="tl-fw">+15d</button>
            <button type="button" class="mini on" data-spd="1">1×</button>
            <button type="button" class="mini" data-spd="2">2×</button>
            <button type="button" class="mini" data-spd="4">4×</button>
            <a class="mini pri" id="tl-dl" download>Unduh</a>
          </div>
        </div>
        <div class="tl-wrap">
          <div class="tl-track" id="tl-track">
            ${segHtml}${pinHtml}
            <div class="tl-head" id="tl-head" style="left:0%"></div>
          </div>
          <div class="tl-ticks"><span>00:00</span><span>04:00</span><span>08:00</span><span>12:00</span><span>16:00</span><span>20:00</span><span>24:00</span></div>
          <div id="tl-ev-info" style="font-size:12px;color:var(--mut);margin-top:8px">Ketuk garis biru (rekaman) atau titik merah/hijau (kejadian AI) untuk langsung melompat ke menit tersebut.</div>
        </div>
      </div>`;

    const vid=$('tl-vid'),head=$('tl-head'),nowLbl=$('tl-now'),dlBtn=$('tl-dl');
    let curIdx=segs.length-1,curRate=1;
    const playSeg=(idx,seekOffset=0,autoPlay=true)=>{
      if(idx<0||idx>=segs.length)return;
      curIdx=idx;const s=segs[idx];
      const segUrl=mediaUrl(s.url);
      document.querySelectorAll('#tl-track .tl-seg').forEach(el=>el.classList.toggle('active',+el.dataset.sidx===idx));
      vid.src=segUrl;vid.playbackRate=curRate;
      dlBtn.href=segUrl+(segUrl.includes('?')?'&dl=1':'?dl=1');dlBtn.download=s.name;
      const applySeek=()=>{
        if(seekOffset>0&&isFinite(vid.duration))vid.currentTime=Math.min(Math.max(0,seekOffset),Math.max(0,vid.duration-1));
        if(autoPlay)vid.play().catch(()=>{});
      };
      vid.onloadedmetadata=applySeek;
      const secNow=s.start_sec+seekOffset;
      nowLbl.textContent=`${day} · ${fmtSec(secNow)}`;
      head.style.left=((secNow/86400)*100).toFixed(3)+'%';
    };
    vid.ontimeupdate=()=>{
      const s=segs[curIdx];if(!s)return;
      const secNow=Math.min(86399,s.start_sec+(vid.currentTime||0));
      nowLbl.textContent=`${day} · ${fmtSec(secNow)}`;
      head.style.left=((secNow/86400)*100).toFixed(3)+'%';
    };
    vid.onended=()=>{if(curIdx+1<segs.length)playSeg(curIdx+1,0,true)};
    $('tl-bk').onclick=()=>{vid.currentTime=Math.max(0,(vid.currentTime||0)-15)};
    $('tl-fw').onclick=()=>{vid.currentTime=(vid.currentTime||0)+15};
    host.querySelectorAll('[data-spd]').forEach(b=>b.onclick=()=>{
      curRate=+b.dataset.spd;vid.playbackRate=curRate;
      host.querySelectorAll('[data-spd]').forEach(x=>x.classList.toggle('pri',x===b));
    });
    const jumpToSec=(sec)=>{
      let bestIdx=segs.findIndex(s=>sec>=s.start_sec&&sec<=s.end_sec);
      if(bestIdx<0){
        bestIdx=0;let bestDist=1e9;
        segs.forEach((s,i)=>{const dist=Math.abs(s.start_sec-sec);if(dist<bestDist){bestDist=dist;bestIdx=i}});
      }
      const off=Math.max(0,sec-segs[bestIdx].start_sec);
      playSeg(bestIdx,off,true);
    };
    $('tl-track').onclick=e=>{
      const pin=e.target.closest('.tl-pin');
      if(pin){
        const ev=evs[+pin.dataset.eidx];
        if(ev){
          haptic(15);
          $('tl-ev-info').innerHTML=`<b style="color:${ev.suspicious?'var(--bad)':'var(--ok)'}">${fmtSec(ev.sec)} · ${esc(ev.label)}${ev.suspicious?' (MENCURIGAKAN)':''}</b> — ${esc(ev.ai_summary||(ev.colors||[]).join(', ')||'Kejadian terdeteksi AI')}`;
          jumpToSec(Math.max(0,ev.sec-4));
        }
        return;
      }
      const rect=$('tl-track').getBoundingClientRect();
      const frac=Math.max(0,Math.min(1,(e.clientX-rect.left)/Math.max(1,rect.width)));
      jumpToSec(Math.round(frac*86400));
    };
    playSeg(segs.length-1,0,false);
  }catch(e){
    if(e.message!=='auth')host.innerHTML='<div class="empty" style="margin-bottom:14px">Gagal memuat Timeline 24 Jam.</div>';
  }
}

async function loadList(append=false){
  const body=$('list-body');if(!body)return;
  if(!append){
    offset=0;if($('cnt'))$('cnt').textContent='';
    body.innerHTML='<div class="skel-grid"><div class="skel"></div><div class="skel"></div><div class="skel"></div></div>';
  }
  const renderListResult=res=>{
    const a=res.items||[];
    if($('cnt'))$('cnt').textContent=res.total?`${Math.min(offset+a.length,res.total)} / ${res.total}`:'';
    if(!append&&!a.length){
      body.innerHTML=(res.is_vercel&&tab==='galeri'&&galKind==='rekaman'&&!res.tunnel_active)
        ?'<div class="empty"><b>Tunnel Laptop Rumah Offline</b><span>Nyalakan <b>run_all.bat</b> di laptop rumah agar rekaman 24 jam bisa diputar langsung di aplikasi.</span></div>'
        :'<div class="empty"><b>Belum Ada Data</b><span>Belum ada rekaman atau kejadian pada filter ini.</span></div>';
      return;
    }
    if(!append)body.innerHTML='<div id="g"></div>';
    $('g').insertAdjacentHTML('beforeend',a.map(tab==='events'?eventCardHtml:mediaCardHtml).join(''));
    offset+=a.length;const old=$('more');if(old)old.remove();
    if(res.has_more){
      const b=document.createElement('button');b.id='more';b.className='btn more';
      b.textContent=`Muat lebih banyak (${offset} / ${res.total})`;b.onclick=()=>loadList(true);body.appendChild(b);
    }
  };
  try{
    const url=tab==='events'
      ?`/api/events?offset=${offset}&limit=50`+(evCat?`&category=${evCat}`:'')+(evSus?'&suspicious=1':'')+(curDate?`&date=${curDate}`:'')+(evQuery?`&q=${encodeURIComponent(evQuery)}`:'')
      :`/api/list/${galKind}?offset=${offset}&limit=100`+(curDate?`&date=${curDate}`:'');
    const res=await(await apiFetch(url)).json();
    if(!append&&tab==='events'&&!evCat&&!evSus&&!curDate&&!evQuery){
      try{localStorage.setItem('cctv_cache_events',JSON.stringify(res))}catch{}
    }
    renderListResult(res);
  }catch(e){
    if(e.message!=='auth'){
      if(!append&&tab==='events'){
        try{
          const cached=JSON.parse(localStorage.getItem('cctv_cache_events')||'null');
          if(cached){renderListResult(cached);return}
        }catch{}
      }
      body.innerHTML='<div class="empty">Gagal memuat data. Tarik ke bawah untuk menyegarkan atau cek koneksi server.</div>';
    }
  }
}

/* ---------- TAB 4: ANALITIK + DATABASE PLAT NOMOR & KENDARAAN ---------- */
function anSegHtml(){
  return `<div class="seg" id="an-seg">
    <button type="button" data-ans="stats" class="${anSub==='stats'?'on':''}">Statistik</button>
    <button type="button" data-ans="plates" class="${anSub==='plates'?'on':''}">Plat &amp; Kendaraan</button>
  </div>`;
}
function wireAnSeg(){
  document.querySelectorAll('#an-seg button').forEach(b=>b.onclick=()=>{
    haptic(10);anSub=b.dataset.ans;renderAnalytics();
  });
}

async function renderPlates(){
  const isAdmin=userRole!=='viewer';
  $('v').innerHTML=anSegHtml()+'<div class="skel-grid"><div class="skel" style="height:120px"></div><div class="skel" style="height:120px"></div></div>';
  wireAnSeg();
  try{
    const qs=`sort=${encodeURIComponent(plSort)}&limit=150`
      +(plQ?`&q=${encodeURIComponent(plQ)}`:'')
      +(plType?`&vehicle_type=${encodeURIComponent(plType)}`:'')
      +(plStatus?`&status=${encodeURIComponent(plStatus)}`:'');
    let res;
    try{
      res=await(await apiFetch(`/api/plates?${qs}`)).json();
      if(!plQ&&!plType&&!plStatus)try{localStorage.setItem('cctv_cache_plates',JSON.stringify(res))}catch{}
    }catch(fetchErr){
      if(fetchErr.message==='auth')throw fetchErr;
      const cached=JSON.parse(localStorage.getItem('cctv_cache_plates')||'null');
      if(!cached)throw fetchErr;
      res=cached;
    }
    const items=res.items||[],st=res.stats||{};
    const top=st.top_plate;
    const topTxt=top?`${top.plate_number}`:'-';
    const topSub=top?`${top.visit_count}× · ${top.full_model||top.vehicle_type}${top.owner_label?' ('+top.owner_label+')':''}`:'Belum ada kendaraan tercatat';

    const cardsHtml=items.length?`<div class="plate-grid">${items.map(p=>{
      const cls=p.status==='watchlist'?'watch':p.status==='trusted'?'trust':'';
      const stPill=p.status==='watchlist'?'<span class="pill-sm" style="background:rgba(239,68,68,.18);color:var(--bad)">Watchlist</span>'
        :p.status==='trusted'?'<span class="pill-sm ok">Dikenal</span>':'';
      const modelTxt=[p.vehicle_type,p.full_model,p.vehicle_color].filter(Boolean).join(' · ')||'Kendaraan';
      const pPhoto=p.photo_url?mediaUrl(p.photo_url):'';
      const photoHtml=pPhoto?`<img src="${esc(pPhoto)}" loading="lazy" alt="${esc(p.plate_number)}" data-lb="${esc(pPhoto)}" data-cap="${esc(p.plate_number+' · '+modelTxt)}" data-name="plat_${esc(p.plate_number.replace(/\s+/g,'_'))}.jpg">`:'';
      return `<div class="plate-card ${cls}">
        <div class="plate-top">
          <span class="plate-box">${esc(p.plate_number)}</span>
          <div style="display:flex;align-items:center;gap:5px;flex-wrap:wrap;justify-content:flex-end">
            ${p.rank?`<span class="rank-pill ${p.rank<=3?'gold':''}">#${p.rank} · ${p.visit_count}×</span>`:''}
            ${stPill}
          </div>
        </div>
        <div class="plate-row">
          ${photoHtml}
          <div style="min-width:0;flex:1">
            <b style="font-size:13.5px;display:block">${esc(modelTxt)}</b>
            ${p.owner_label?`<span class="b" style="margin-top:4px;display:inline-block;border-color:var(--ac);color:var(--ac)">${esc(p.owner_label)}</span>`:''}
            <div style="font-size:11.5px;color:var(--mut);margin-top:4px">Terakhir: ${esc(fmtIso(p.last_seen))}</div>
            ${p.notes?`<div style="font-size:11.5px;color:var(--mut);margin-top:2px">${esc(p.notes)}</div>`:''}
          </div>
        </div>
        <div class="c-btns">
          <button type="button" class="mini pri" data-filterq="${esc(p.plate_number)}">Lihat Kejadian →</button>
          ${isAdmin?`<button type="button" class="mini" data-editplate="${esc(p.plate_number)}" data-powner="${esc(p.owner_label)}" data-pstatus="${esc(p.status)}" data-ptype="${esc(p.vehicle_type)}" data-pbrand="${esc(p.vehicle_brand)}" data-pmodel="${esc(p.vehicle_model)}" data-pcolor="${esc(p.vehicle_color)}" data-pnotes="${esc(p.notes)}">Edit Label</button>`:''}
          ${isAdmin?`<button type="button" class="mini bad" data-delplate="${esc(p.plate_number)}">Hapus</button>`:''}
        </div>
      </div>`;
    }).join('')}</div>`:`<div class="empty"><b>Belum Ada Plat Nomor Tercatat</b><span>Saat motor atau mobil melintas di kamera (atau saat Anda klik <b>Scan Plat Live</b>), AI Vision otomatis membaca plat nomor &amp; mengenali merek/modelnya lalu menyusun peringkat paling sering lewat di sini.</span></div>`;

    $('v').innerHTML=`
      ${anSegHtml()}
      <div class="an-kpis">
        <div class="tile"><span class="tile-lbl">Plat Terdaftar</span><div class="tile-val" style="font-size:24px">${st.total_plates||0}</div><span class="tile-sub">${st.trusted_count||0} dikenal · ${st.watchlist_count||0} watchlist</span></div>
        <div class="tile"><span class="tile-lbl">Total Kunjungan</span><div class="tile-val" style="font-size:24px;color:var(--ac)">${st.total_visits||0}</div><span class="tile-sub">Lintasan kendaraan tercatat</span></div>
        <div class="tile"><span class="tile-lbl">Motor / Mobil</span><div class="tile-val" style="font-size:22px;color:var(--ok)">${st.motor_count||0} / ${st.mobil_count||0}</div><span class="tile-sub">${st.other_count||0} truk/lainnya</span></div>
        <div class="tile"><span class="tile-lbl">Paling Sering #1</span><div class="tile-val" style="font-size:19px;color:var(--warn)">${esc(topTxt)}</div><span class="tile-sub">${esc(topSub)}</span></div>
      </div>

      <div class="actions" style="margin-bottom:12px;justify-content:space-between;align-items:center">
        <div class="actions">
          <button type="button" class="btn pri" id="pl-scan-live">${ICO.spark} Scan Plat &amp; Model Live</button>
          ${isAdmin?'<button type="button" class="btn" id="pl-toggle-form">+ Daftar / Edit Plat</button>':''}
        </div>
        <a class="btn" href="${esc(mediaUrl('/api/plates/export.csv'))}" download>Unduh CSV Plat</a>
      </div>

      <div id="pl-scan-res" class="ai-live-card" style="margin:0 0 14px"></div>

      ${isAdmin?`
      <div class="panel plate-form" id="pl-form-box">
        <h2 style="margin-bottom:10px">Daftarkan / Ubah Data Plat Nomor</h2>
        <div class="row2">
          <div class="fld"><label>Plat Nomor (contoh: B 1234 ABC)</label><input id="pf-num" type="text" placeholder="B 1234 ABC" style="text-transform:uppercase;font-weight:700"></div>
          <div class="fld"><label>Label Pemilik (opsional)</label><input id="pf-own" type="text" placeholder="Motor Ayah / Mobil Keluarga / Kurir"></div>
        </div>
        <div class="row2">
          <div class="fld"><label>Status Kendaraan</label>
            <select id="pf-st">
              <option value="normal">Normal</option>
              <option value="trusted">Kendaraan Dikenal (Trusted)</option>
              <option value="watchlist">Watchlist (Alarm Langsung Jika Lewat!)</option>
            </select>
          </div>
          <div class="fld"><label>Jenis Kendaraan</label>
            <select id="pf-type">
              <option value="Motor">Motor</option>
              <option value="Mobil">Mobil</option>
              <option value="Truk/Pick-up">Truk / Pick-up</option>
              <option value="Lainnya">Lainnya</option>
            </select>
          </div>
        </div>
        <div class="row2">
          <div class="fld"><label>Merek (Honda, Yamaha, Toyota, dll.)</label><input id="pf-brand" type="text" placeholder="Honda / Toyota"></div>
          <div class="fld"><label>Model / Tipe (Vario 125, Avanza, NMAX, dll.)</label><input id="pf-model" type="text" placeholder="Vario 125 / Avanza"></div>
        </div>
        <div class="row2">
          <div class="fld"><label>Warna</label><input id="pf-color" type="text" placeholder="Hitam / Putih"></div>
          <div class="fld"><label>Catatan</label><input id="pf-notes" type="text" placeholder="Ciri khusus (opsional)"></div>
        </div>
        <div class="actions">
          <button type="button" class="btn ok" id="pf-save" style="flex:1">Simpan Plat ke Database</button>
          <button type="button" class="btn" id="pf-cancel">Tutup</button>
        </div>
      </div>`:''}

      <div class="filter-panel">
        <div class="search-wrap">${ICO.search}<input type="search" class="q-in" id="pl-q" value="${esc(plQ)}" placeholder="Cari plat, merek, model, warna, pemilik (mis. B 1234, Vario, Avanza)..."></div>
        <div class="chip-row">
          <button class="chip ${plSort==='frequent'?'on':''}" data-plsort="frequent">Paling Sering</button>
          <button class="chip ${plSort==='recent'?'on':''}" data-plsort="recent">Terbaru</button>
          <button class="chip ${!plType&&!plStatus?'on':''}" data-plflt="all">Semua</button>
          <button class="chip ${plType==='motor'?'on':''}" data-pltype="motor">Motor</button>
          <button class="chip ${plType==='mobil'?'on':''}" data-pltype="mobil">Mobil</button>
          <button class="chip ${plStatus==='trusted'?'on':''}" data-plst="trusted">Dikenal</button>
          <button class="chip bad ${plStatus==='watchlist'?'on':''}" data-plst="watchlist">Watchlist</button>
        </div>
      </div>
      ${cardsHtml}`;

    wireAnSeg();
    if($('pl-q'))$('pl-q').oninput=()=>{clearTimeout(plQTimer);plQTimer=setTimeout(()=>{plQ=$('pl-q').value.trim();renderPlates()},300)};
    document.querySelectorAll('[data-plsort]').forEach(b=>b.onclick=()=>{haptic(10);plSort=b.dataset.plsort;renderPlates()});
    document.querySelectorAll('[data-plflt]').forEach(b=>b.onclick=()=>{haptic(10);plType='';plStatus='';renderPlates()});
    document.querySelectorAll('[data-pltype]').forEach(b=>b.onclick=()=>{haptic(10);plType=plType===b.dataset.pltype?'':b.dataset.pltype;renderPlates()});
    document.querySelectorAll('[data-plst]').forEach(b=>b.onclick=()=>{haptic(10);plStatus=plStatus===b.dataset.plst?'':b.dataset.plst;renderPlates()});

    if($('pl-toggle-form'))$('pl-toggle-form').onclick=()=>{haptic(10);$('pl-form-box').classList.toggle('show')};
    if($('pf-cancel'))$('pf-cancel').onclick=()=>$('pl-form-box').classList.remove('show');
    if($('pf-save'))$('pf-save').onclick=async()=>{
      haptic(15);const b=$('pf-save');b.disabled=true;
      const payload={
        plate_number:$('pf-num').value.trim(),owner_label:$('pf-own').value.trim(),status:$('pf-st').value,
        vehicle_type:$('pf-type').value,vehicle_brand:$('pf-brand').value.trim(),
        vehicle_model:$('pf-model').value.trim(),vehicle_color:$('pf-color').value.trim(),notes:$('pf-notes').value.trim(),
      };
      try{
        const r=await apiFetch('/api/plates',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});
        const d=await r.json();
        if(r.ok){toast(`Plat ${d.plate.plate_number} disimpan!`);renderPlates()}
        else toast(d.detail||'Gagal menyimpan plat',true);
      }catch(e){if(e.message!=='auth')toast('Gagal menyimpan plat',true)}
      b.disabled=false;
    };
    document.querySelectorAll('[data-editplate]').forEach(btn=>btn.onclick=()=>{
      haptic(12);const box=$('pl-form-box');if(!box)return;
      box.classList.add('show');
      $('pf-num').value=btn.dataset.editplate||'';
      $('pf-own').value=btn.dataset.powner||'';
      $('pf-st').value=btn.dataset.pstatus||'normal';
      $('pf-type').value=btn.dataset.ptype||'Motor';
      $('pf-brand').value=btn.dataset.pbrand||'';
      $('pf-model').value=btn.dataset.pmodel||'';
      $('pf-color').value=btn.dataset.pcolor||'';
      $('pf-notes').value=btn.dataset.pnotes||'';
      box.scrollIntoView({behavior:'smooth',block:'center'});
    });
    document.querySelectorAll('[data-delplate]').forEach(btn=>btn.onclick=async()=>{
      haptic(15);const pn=btn.dataset.delplate;btn.disabled=true;
      const r=await apiFetch(`/api/plates/${encodeURIComponent(pn)}`,{method:'DELETE'});
      if(r.ok){toast(`Plat ${pn} dihapus`);renderPlates()}else toast('Gagal menghapus plat',true);
    });
    $('pl-scan-live').onclick=async()=>{
      haptic(18);const b=$('pl-scan-live'),out=$('pl-scan-res');
      b.disabled=true;b.textContent='Memindai Kamera Live...';
      try{
        const r=await apiFetch(`/api/plates/scan-live?camera_id=${encodeURIComponent(activeCamId)}`,{method:'POST'});
        const d=await r.json();
        if(!r.ok){toast(d.detail||'Scan plat gagal',true)}
        else{
          const res=d.result||{};
          if(!res.has_vehicle){
            out.innerHTML='<b style="font-size:13.5px">Tidak ada kendaraan terdeteksi di frame kamera live saat ini.</b>';
            out.classList.add('show');
          }else{
            const model=[res.vehicle_type,res.vehicle_brand,res.vehicle_model,res.vehicle_color].filter(Boolean).join(' · ');
            const phtml=res.plate_number?`<span class="plate-box" style="margin-right:8px">${esc(res.plate_number)}</span>`:'<span class="pill-sm warn">Plat belum terbaca jelas</span>';
            out.innerHTML=`<div class="ai-live-head"><b style="font-size:13.5px">${ICO.spark} Hasil Scan Kendaraan Live (${esc(d.checked_at||'')})</b><span class="pill-sm ok">${esc(res.confidence||'sedang')}</span></div>
              <div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap;margin-top:6px">${phtml}<b>${esc(model)}</b></div>
              ${res.notes?`<div style="font-size:12px;color:var(--mut);margin-top:6px">${esc(res.notes)}</div>`:''}
              ${d.saved?`<div style="font-size:12px;color:var(--ok);margin-top:6px;font-weight:700">✓ Otomatis dicatat ke database plat (kunjungan ke-${d.saved.visit_count})!</div>`:''}`;
            out.classList.add('show');
            if(d.saved){toast(`Plat ${d.saved.plate_number} (${model}) dicatat!`);setTimeout(renderPlates,1400)}
          }
        }
      }catch(e){if(e.message!=='auth')toast('Gagal memindai kendaraan live',true)}
      b.disabled=false;b.innerHTML=ICO.spark+' Scan Plat &amp; Model Live';
    };
  }catch(e){if(e.message!=='auth')$('v').innerHTML=anSegHtml()+'<div class="empty">Gagal memuat database plat kendaraan.</div>';wireAnSeg()}
}

async function renderAnalytics(){
  if(anSub==='plates'){return renderPlates()}
  $('v').innerHTML=anSegHtml()+'<div class="skel-grid"><div class="skel" style="height:120px"></div><div class="skel" style="height:120px"></div></div>';
  wireAnSeg();
  try{
    const a=await(await apiFetch(`/api/analytics?days=${anDays}`)).json();
    const maxHr=Math.max(1,...a.by_hour.map(x=>x.total));
    const maxDay=Math.max(1,...a.by_day.map(x=>x.total));
    const maxTag=Math.max(1,...(a.top_tags.length?a.top_tags.map(x=>x.count):[1]));
    const hrBars=a.by_hour.map(x=>{
      const hPct=Math.round((x.total/maxHr)*100);
      const sPct=x.total?Math.round((x.suspicious/x.total)*100):0;
      const tip=`Jam ${String(x.hour).padStart(2,'0')}:00 — ${x.total} kejadian (${x.suspicious} mencurigakan)`;
      return `<div class="bcol" data-tip="${esc(tip)}" data-target="hr-tip" title="${esc(tip)}">
        <div class="bstack" style="height:${Math.max(3,hPct)}%"><i style="height:${sPct}%"></i></div>
        <span class="blbl">${String(x.hour).padStart(2,'0')}</span></div>`;
    }).join('');
    const dayBars=a.by_day.map(x=>{
      const hPct=Math.round((x.total/maxDay)*100);
      const sPct=x.total?Math.round((x.suspicious/x.total)*100):0;
      const tip=`${x.date} — ${x.total} kejadian (${x.suspicious} mencurigakan)`;
      return `<div class="bcol" data-tip="${esc(tip)}" data-target="day-tip" data-day="${esc(x.date)}" title="${esc(tip)}">
        <div class="bstack" style="height:${Math.max(3,hPct)}%"><i style="height:${sPct}%"></i></div>
        <span class="blbl">${esc(x.label)}</span></div>`;
    }).join('');
    const tagsHtml=a.top_tags.length?a.top_tags.map(t=>{
      const cleanQ=t.name.replace(/^⚠️\s*/,'');
      return `<div class="tag-row tap" data-tagjump="${esc(cleanQ)}" title="Ketuk untuk melihat semua kejadian '${esc(cleanQ)}'">
      <div class="tag-head"><span>${esc(t.name)}</span><b>${t.count} →</b></div>
      <div class="pbar"><i class="${t.name.startsWith('⚠️')?'bad':''}" style="width:${Math.round((t.count/maxTag)*100)}%"></i></div>
    </div>`;
    }).join(''):'<p class="hint">Belum ada data ciri/warna pada rentang ini.</p>';

    $('v').innerHTML=`
      ${anSegHtml()}
      <div class="actions" style="margin-bottom:14px;justify-content:space-between;align-items:center">
        <div class="actions">${[7,14,30].map(d=>`<button class="chip ${anDays===d?'on':''}" data-andays="${d}">${d} Hari</button>`).join('')}</div>
        <div class="actions">
          <button class="btn pri" type="button" id="an-ai-btn">${ICO.spark} Ringkas AI</button>
          <a class="btn" href="${esc(mediaUrl(`/api/events/export.csv?days=${anDays}`))}" download>CSV</a>
        </div>
      </div>
      <div class="an-kpis">
        <div class="tile tap" id="ak-all"><span class="tile-lbl">Total Kejadian</span><div class="tile-val" style="font-size:24px">${a.total}</div><span class="tile-sub">${anDays} hari terakhir</span></div>
        <div class="tile tap" id="ak-sus"><span class="tile-lbl">Mencurigakan</span><div class="tile-val" style="font-size:24px;color:var(--bad)">${a.suspicious}</div><span class="tile-sub">Ketuk untuk lihat →</span></div>
        <div class="tile tap" id="ak-per"><span class="tile-lbl">Orang</span><div class="tile-val" style="font-size:24px;color:var(--ok)">${a.by_category.person||0}</div><span class="tile-sub">Tamu &amp; pejalan</span></div>
        <div class="tile tap" id="ak-veh"><span class="tile-lbl">Kendaraan &amp; Hewan</span><div class="tile-val" style="font-size:24px;color:var(--warn)">${(a.by_category.vehicle||0)+(a.by_category.animal||0)}</div><span class="tile-sub">${a.by_category.vehicle||0} kend. · ${a.by_category.animal||0} hewan</span></div>
      </div>
      <div class="an-grid">
        <div class="set-col">
          <div class="panel">
            <h2>Aktivitas per Jam (00 – 23)</h2>
            <p class="hint">Ketuk batang grafik untuk melihat jumlah kejadian &amp; mencurigakan (merah).</p>
            <div class="bar-tip" id="hr-tip"></div>
            <div class="bars">${hrBars}</div>
          </div>
          <div class="panel">
            <h2>Tren Harian (${anDays} Hari)</h2>
            <p class="hint">Ketuk batang tanggal untuk langsung membuka daftar kejadian pada tanggal tersebut.</p>
            <div class="bar-tip" id="day-tip"></div>
            <div class="bars">${dayBars}</div>
          </div>
        </div>
        <div class="panel">
          <h2>Warna, Ciri &amp; Pemicu Teratas</h2>
          <p class="hint">Ketuk item mana saja untuk langsung menyaring kejadian di tab Kejadian.</p>
          ${tagsHtml}
        </div>
      </div>`;
    wireAnSeg();
    document.querySelectorAll('[data-andays]').forEach(b=>b.onclick=()=>{haptic(10);anDays=+b.dataset.andays;renderAnalytics()});
    $('an-ai-btn').onclick=()=>{haptic(15);openAiDrawer(`Ringkas pola keamanan rumah selama ${anDays} hari terakhir: jam paling ramai, jumlah mencurigakan, dan rekomendasi keamanan singkat.`,anDays)};
    $('ak-all').onclick=()=>{evSus=false;evCat='';evQuery='';curDate='';curDateChip='all';window.openTab('events')};
    $('ak-sus').onclick=()=>{evSus=true;evCat='';evQuery='';curDate='';curDateChip='all';window.openTab('events')};
    $('ak-per').onclick=()=>{evSus=false;evCat='person';evQuery='';window.openTab('events')};
    $('ak-veh').onclick=()=>{evSus=false;evCat='vehicle';evQuery='';window.openTab('events')};
    document.querySelectorAll('.bcol[data-tip]').forEach(c=>c.onclick=()=>{
      const t=$(c.dataset.target);if(t)t.textContent=c.dataset.tip;
      if(c.dataset.day){
        haptic(12);curDate=c.dataset.day;curDateChip='';evQuery='';evSus=false;evCat='';
        toast('Membuka kejadian tanggal '+c.dataset.day);window.openTab('events');
      }
    });
    document.querySelectorAll('[data-tagjump]').forEach(el=>el.onclick=()=>{
      haptic(12);evQuery=el.dataset.tagjump;evSus=false;evCat='';curDate='';curDateChip='all';
      window.openTab('events');
    });
  }catch(e){if(e.message!=='auth')$('v').innerHTML=anSegHtml()+'<div class="empty">Gagal memuat analitik.</div>';wireAnSeg()}
}

/* ---------- TAB 5: PENGATURAN LENGKAP KHUSUS ADMIN (FASE 1-4 + PATROLI PTZ + VIEW-ONLY RBAC) ---------- */
async function renderSettings(){
  if(userRole==='viewer'){
    toast('Menu Atur hanya untuk Admin. Akun Anda dalam Mode View-Only.',true);
    window.openTab('live');
    return;
  }
  $('v').innerHTML='<div class="skel-grid"><div class="skel"></div><div class="skel"></div></div>';

  let androidCard='';
  if(window.AndroidBridge){
    let srvUrl='https://cctv1211.vercel.app',nMode='sus',nGranted=true,appVer='4.0',appCode=4,standaloneOn=IS_STANDALONE;
    let lockOn=false,lockAvail=false,awakeOn=true,pipAvail=false,autoPip=false;
    try{srvUrl=AndroidBridge.getServerUrl()||srvUrl}catch{}
    try{const nc=JSON.parse(AndroidBridge.getNotifConfig());nMode=nc.mode||'sus';nGranted=!!nc.granted}catch{}
    try{if(AndroidBridge.getAppVersion)appVer=AndroidBridge.getAppVersion()||'4.0'}catch{}
    try{if(AndroidBridge.getAppVersionCode)appCode=+AndroidBridge.getAppVersionCode()||4}catch{}
    try{if(AndroidBridge.isStandalone)standaloneOn=!!AndroidBridge.isStandalone()}catch{}
    try{if(AndroidBridge.getAppLock)lockOn=!!AndroidBridge.getAppLock()}catch{}
    try{if(AndroidBridge.isLockAvailable)lockAvail=!!AndroidBridge.isLockAvailable()}catch{}
    try{if(AndroidBridge.getKeepScreenOn)awakeOn=!!AndroidBridge.getKeepScreenOn()}catch{}
    try{if(AndroidBridge.isPiPSupported)pipAvail=!!AndroidBridge.isPiPSupported()}catch{}
    try{if(AndroidBridge.getAutoPiP)autoPip=!!AndroidBridge.getAutoPiP()}catch{}
    const v5Controls=appCode>=5?`
      <div class="sw-row"><div><div class="sw-t">Kunci Aplikasi (Sidik Jari / PIN HP)</div><div class="sw-s">${lockAvail?'Minta verifikasi sidik jari/PIN saat membuka aplikasi':'Aktifkan kunci layar/PIN di Pengaturan HP terlebih dahulu'}</div></div>
        <label class="switch"><input type="checkbox" id="ab-lock" ${lockOn?'checked':''}><span class="slider"></span></label></div>
      <div class="sw-row"><div><div class="sw-t">Layar Tetap Menyala saat Live</div><div class="sw-s">Mencegah layar HP mati otomatis saat memantau kamera langsung</div></div>
        <label class="switch"><input type="checkbox" id="ab-awake" ${awakeOn?'checked':''}><span class="slider"></span></label></div>
      ${pipAvail?`<div class="sw-row"><div><div class="sw-t">Jendela Melayang (PiP) Otomatis</div><div class="sw-s">Kecilkan kamera jadi layar melayang saat menekan tombol Home</div></div>
        <label class="switch"><input type="checkbox" id="ab-autopip" ${autoPip?'checked':''}><span class="slider"></span></label></div>`:''}`:`
      <div class="diag-box" style="margin:8px 0">
        <i class="sdot"></i>
        <span>Anda masih memakai APK v${esc(appVer)}. <a href="${esc(apiUrl('/CCTV-Satpam.apk'))}" download="CCTV-Satpam.apk" style="color:var(--ac);font-weight:700">Unduh APK v6.0 Standalone</a> untuk Mesin Offline &amp; Patroli PTZ!</span>
      </div>`;
    androidCard=`
    <div class="panel">
      <h2>${ICO.bell} Aplikasi Android <span class="pill-sm ${appCode>=7?'ok':'warn'}" style="margin-left:auto">v${esc(appVer)}${standaloneOn?' Standalone':(appCode>=5?' Pro':'')}</span></h2>
      <p class="hint">${standaloneOn?'Mesin Standalone Native aktif: seluruh UI dimuat instan dari dalam APK (<0.2 detik) lengkap dengan cache offline &amp; push notifikasi latar belakang.':'Push notifikasi berjalan di latar belakang lengkap dengan foto kamera &amp; tombol aksi cepat.'}</p>
      <div class="diag-box ${nGranted?'ok':'bad'}">
        <i class="sdot ${nGranted?'ok':''}"></i>
        <span>${nGranted?'Izin notifikasi Android aktif':'Izin notifikasi belum aktif — ketuk tombol Izin di bawah'}</span>
      </div>
      <div class="fld"><label>Mode Pemicu Push Notifikasi</label>
        <div class="seg" id="nmode-seg" style="margin-bottom:4px">
          <button type="button" data-nm="sus" class="${nMode==='sus'?'on':''}">Mencurigakan</button>
          <button type="button" data-nm="person" class="${nMode==='person'?'on':''}">Orang</button>
          ${appCode>=5?`<button type="button" data-nm="all" class="${nMode==='all'?'on':''}">Semua (+Plat)</button>`:''}
        </div>
      </div>
      ${v5Controls}
      <div class="actions" style="margin-top:10px">
        <button class="btn pri" type="button" id="ab-test">Tes Push Notifikasi</button>
        ${pipAvail?`<button class="btn" type="button" id="ab-pip">${ICO.pip} Mode PiP</button>`:''}
        <button class="btn" type="button" id="ab-bat">Baterai (Anti-Mati)</button>
        <button class="btn" type="button" id="ab-notif">Izin Notifikasi</button>
      </div>
      <div class="fld" style="margin-top:14px;padding-top:12px;border-top:1px solid var(--line)">
        <label>Alamat Server Aktif (Cloud Vercel / Direct Wi-Fi LAN / Tailscale)</label>
        <div style="display:flex;gap:8px;align-items:center">
          <input type="text" value="${esc(srvUrl)}" readonly style="flex:1;opacity:.85">
          <button class="btn" type="button" id="ab-srv">Ganti</button>
        </div>
      </div>
    </div>`;
  }

  const wireAndroid=()=>{
    if(!window.AndroidBridge)return;
    document.querySelectorAll('#nmode-seg button').forEach(b=>b.onclick=()=>{
      haptic(12);
      document.querySelectorAll('#nmode-seg button').forEach(x=>x.classList.toggle('on',x===b));
      const m=b.dataset.nm;
      const msg=m==='all'?'Notifikasi untuk semua aktivitas (orang, mobil/motor & plat) aktif!':(m==='person'?'Notifikasi untuk semua orang & mencurigakan aktif!':'Notifikasi hanya untuk kejadian mencurigakan & plat pantauan.');
      try{AndroidBridge.setNotifMode(m);toast(msg)}catch{}
    });
    if($('ab-lock'))$('ab-lock').onchange=()=>{haptic(15);const v=$('ab-lock').checked;try{AndroidBridge.setAppLock(v);toast(v?'Kunci Sidik Jari / PIN HP aktif!':'Kunci aplikasi dimatikan')}catch{}};
    if($('ab-awake'))$('ab-awake').onchange=()=>{haptic(12);const v=$('ab-awake').checked;try{AndroidBridge.setKeepScreenOn(v);toast(v?'Layar tetap menyala saat Live':'Layar mengikuti timer HP')}catch{}};
    if($('ab-autopip'))$('ab-autopip').onchange=()=>{haptic(12);const v=$('ab-autopip').checked;try{AndroidBridge.setAutoPiP(v);toast(v?'PiP otomatis saat tekan Home aktif':'PiP otomatis dimatikan')}catch{}};
    if($('ab-pip'))$('ab-pip').onclick=()=>{haptic(15);window.openTab('live');setTimeout(()=>{try{AndroidBridge.enterPiP()}catch{}},250)};
    if($('ab-test'))$('ab-test').onclick=()=>{haptic(20);try{AndroidBridge.testNotification();toast('Tes notifikasi dikirim! Cek bar notifikasi HP.')}catch{}};
    if($('ab-bat'))$('ab-bat').onclick=()=>{try{AndroidBridge.openBatterySettings()}catch{}};
    if($('ab-notif'))$('ab-notif').onclick=()=>{try{AndroidBridge.openNotifSettings()}catch{}};
    if($('ab-srv'))$('ab-srv').onclick=()=>{try{AndroidBridge.openServerSettings()}catch{}};
  };

  let cfg,camCfg,intCfg,camListRes,faceRes,r2Res,gdRes,autoRes,rolesRes,gdQuota,aiCfg;
  try{
    [cfg,camCfg,intCfg,camListRes,faceRes,r2Res,gdRes,autoRes,rolesRes,gdQuota,aiCfg]=await Promise.all([
      apiFetch('/api/settings').then(r=>{if(r.status===403)throw new Error('forbidden');return r.json()}),
      apiFetch('/api/camera/config').then(r=>r.json()).catch(()=>({tunnel_active:false,diag:{}})),
      apiFetch('/api/integrations').then(r=>r.json()).catch(()=>({telegram:{},discord:{},ntfy:{},whatsapp:{},webhook:{}})),
      apiFetch('/api/cameras').then(r=>r.json()).catch(()=>({cameras:[],tunnel_active:false})),
      apiFetch('/api/faces').then(r=>r.json()).catch(()=>({enabled:true,members:[],tunnel_active:false})),
      apiFetch('/api/backup/r2').then(r=>r.json()).catch(()=>({configured:false,mode:'suspicious'})),
      apiFetch('/api/backup/gdrive').then(r=>r.json()).catch(()=>({configured:false,mode:'all_with_24h',apps_script_code:''})),
      apiFetch('/api/automation').then(r=>r.json()).catch(()=>({daily_report_enabled:false,daily_report_time:'07:00',ptz_patrol:{},rules:[]})),
      apiFetch('/api/users/roles').then(r=>r.json()).catch(()=>({admin_emails:'',viewer_emails:'',users:[]})),
      apiFetch('/api/gdrive/quota').then(r=>r.json()).catch(()=>({ok:false,used_gb:0,limit_gb:100,pct:0})),
      apiFetch('/api/ai/config').then(r=>r.json()).catch(()=>({ai_provider:'auto',deepseek_base_url:'https://tokenai.lingkarmaya.id/v1',deepseek_model:'deepseek-hemat:fast',gemini_model:'gemini-3.5-flash-lite'})),
    ]);
  }catch(err){
    if(err&&err.message==='forbidden'){
      userRole='viewer';localStorage.setItem('cctv_role','viewer');applyRoleLocks();
      toast('Menu Atur hanya dapat diakses oleh Admin.',true);
      return;
    }
    $('v').innerHTML=`<div class="set-col">${androidCard}<div class="empty"><b>Server Tidak Terjangkau</b><span>Periksa koneksi internet atau ketuk Ganti Server di atas.</span></div></div>`;
    wireAndroid();
    return;
  }
  curCfg=JSON.parse(JSON.stringify(cfg));
  const diag=camCfg.diag||{};
  const allCams=camListRes.cameras||[];
  const faceMembers=faceRes.members||[];
  let autoRules=JSON.parse(JSON.stringify(autoRes.rules||[]));
  const ptCfg=Object.assign({enabled:true,time_start:'21:00',time_end:'05:00',interval_min:25,mode:'sweep',step_sec:1.2,pause_on_person:true},autoRes.ptz_patrol||{});
  const ptStat=autoRes.patrol_status||(lastStatus&&lastStatus.ptz_patrol)||{};

  const camItemsHtml=allCams.map(c=>`
    <div class="scan-item" style="cursor:default">
      <div><b>${esc(c.name)} ${c.primary?'<span class="pill-sm ok">Utama</span>':''}</b><span>${esc(c.masked_url||c.id)}</span></div>
      ${c.primary?'':`<button type="button" class="mini bad" data-delcam="${esc(c.id)}">Hapus</button>`}
    </div>`).join('')||'<p class="hint">Kamera utama aktif.</p>';

  const faceItemsHtml=faceMembers.length?`<div class="face-grid">${faceMembers.map(m=>`
    <div class="face-card">
      <img src="${esc(mediaUrl(`/api/faces/photo/${encodeURIComponent(m.id)}?t=${Date.now()}`))}" alt="${esc(m.name)}" onerror="this.style.visibility='hidden'">
      <b>${esc(m.name)}</b>
      <span>${esc(m.role)} · ${m.whitelist?'Whitelist':'Pantau'}</span>
      <button type="button" class="mini bad" data-delface="${esc(m.id)}" style="margin-top:2px">Hapus</button>
    </div>`).join('')}</div>`:'<p class="hint">Belum ada wajah keluarga terdaftar. Daftar sekarang agar sistem tidak memicu alarm palsu saat keluarga pulang malam.</p>';

  const userListHtml=(rolesRes.users&&rolesRes.users.length)?`
    <div class="scan-list" style="margin-bottom:10px">${rolesRes.users.map(u=>`
      <div class="scan-item" style="cursor:default">
        <div><b>${esc(u.email)}</b><span>Terdaftar ${esc(u.created_at||'-')}</span></div>
        <span class="pill-sm ${u.role==='admin'?'ok':'warn'}">${u.role==='admin'?'Admin Penuh':'View-Only'}</span>
      </div>`).join('')}</div>`:'';

  $('v').innerHTML=`<div class="set-grid">
    <div class="set-col">
      ${androidCard}
      <div class="panel">
        <h2>${ICO.wifi} Kamera Utama &amp; Pemindai Wi-Fi</h2>
        <p class="hint">Jika kamera offline karena IP router berubah (Error -138), ketuk <b>Pindai Kamera</b> untuk menemukan IP barunya otomatis.</p>
        <div class="diag-box ${diag.ok?'ok':'bad'}" id="cam-diag-box">
          <i class="sdot ${diag.ok?'ok':''}"></i>
          <span>${esc(diag.message||(camCfg.host?`Kamera: ${camCfg.host}:${camCfg.port}`:'Status kamera belum tersedia'))}</span>
        </div>
        <div class="actions" style="margin-bottom:10px">
          <button class="btn pri" type="button" id="btn-scan" ${camCfg.tunnel_active?'':'disabled'}>${ICO.wifi} Pindai Kamera di Wi-Fi</button>
          <button class="btn" type="button" id="btn-cam-test" ${camCfg.tunnel_active?'':'disabled'}>Tes Koneksi</button>
        </div>
        <div class="scan-list" id="scan-list"></div>
        <div class="row2">
          <div class="fld"><label>IP Kamera</label><input id="cam-host" type="text" value="${esc(camCfg.host||'')}" placeholder="192.168.1.7"></div>
          <div class="fld"><label>Transport RTSP</label>
            <select id="cam-tr">
              <option value="auto" ${(camCfg.transport||'auto')==='auto'?'selected':''}>Otomatis (TCP → UDP)</option>
              <option value="tcp" ${camCfg.transport==='tcp'?'selected':''}>TCP Saja</option>
              <option value="udp" ${camCfg.transport==='udp'?'selected':''}>UDP Saja</option>
            </select>
          </div>
        </div>
        <div class="row2">
          <div class="fld"><label>Path Stream</label><input id="cam-path" type="text" value="${esc(camCfg.path||'/h264_stream')}" placeholder="/h264_stream"></div>
          <div class="fld"><label>Port RTSP</label><input id="cam-port" type="number" value="${camCfg.port||554}"></div>
        </div>
        <div class="fld"><label>URL RTSP Lengkap (opsional — kosongkan jika hanya ganti IP)</label>
          <input id="cam-full" type="text" placeholder="${esc(camCfg.masked_url||'rtsp://admin:KODE@192.168.1.7:554/h264_stream')}">
        </div>
        <button class="btn ok" type="button" id="btn-cam-save" style="width:100%" ${camCfg.tunnel_active?'':'disabled'}>Simpan &amp; Sambungkan Kamera</button>
      </div>

      <div class="panel">
        <h2>${ICO.ptz} Patroli Putar Kamera Otomatis (PTZ Terjadwal)</h2>
        <p class="hint">Putar kamera secara otomatis pada jam malam (default <b>21:00 – 05:00</b>) setiap <b>20–30 menit</b> sekali untuk menyapu area halaman tanpa titik buta.</p>
        <div class="diag-box ${ptCfg.enabled?'ok':''}" id="pt-diag-box">
          <i class="sdot ${ptCfg.enabled?'ok':''}"></i>
          <span id="pt-diag-txt">${ptCfg.enabled?`Jadwal aktif ${esc(ptCfg.time_start)}–${esc(ptCfg.time_end)} · tiap ${ptCfg.interval_min} menit${ptStat.active_window?' · Sedang dalam jam patroli':''}${ptStat.last_time?' · Terakhir: '+esc(ptStat.last_time)+' ('+esc(ptStat.last_msg||'OK')+')':''}`:'Patroli putar otomatis sedang dimatikan'}</span>
        </div>
        <div class="sw-row"><div><div class="sw-t">Aktifkan Patroli Putar Otomatis</div><div class="sw-s">Kamera berputar sendiri sesuai jadwal &amp; interval di bawah</div></div>
          <label class="switch"><input type="checkbox" id="pt-en" ${ptCfg.enabled?'checked':''}><span class="slider"></span></label></div>
        <div class="row2" style="margin-top:8px">
          <div class="fld"><label>Jam Mulai Patroli</label><input id="pt-start" type="time" value="${esc(ptCfg.time_start||'21:00')}"></div>
          <div class="fld"><label>Jam Selesai Patroli</label><input id="pt-end" type="time" value="${esc(ptCfg.time_end||'05:00')}"></div>
        </div>
        <div class="row2">
          <div class="fld"><label>Interval Putar (menit · rekomen 20–30)</label><input id="pt-int" type="number" min="1" max="240" value="${ptCfg.interval_min||25}"></div>
          <div class="fld"><label>Pola Gerakan Kamera</label>
            <select id="pt-mode">
              <option value="sweep" ${ptCfg.mode==='sweep'?'selected':''}>Sapuan Kiri → Kanan → Tengah</option>
              <option value="presets" ${ptCfg.mode==='presets'?'selected':''}>Keliling Preset ONVIF Kamera</option>
              <option value="step" ${ptCfg.mode==='step'?'selected':''}>Bergantian Arah tiap Interval</option>
            </select>
          </div>
        </div>
        <div class="row2" style="align-items:center">
          <div class="fld"><label>Durasi Geser per Langkah (detik)</label><input id="pt-step" type="number" min="0.3" max="4.0" step="0.1" value="${ptCfg.step_sec||1.2}"></div>
          <div class="sw-row" style="padding-top:14px"><div><div class="sw-t">Tunda saat Ada Orang</div><div class="sw-s">Jangan geser kamera saat merekam orang</div></div>
            <label class="switch"><input type="checkbox" id="pt-pause" ${ptCfg.pause_on_person!==false?'checked':''}><span class="slider"></span></label></div>
        </div>
        <div class="actions" style="margin-top:6px">
          <button class="btn ok" type="button" id="pt-save" style="flex:1">Simpan Jadwal Patroli</button>
          <button class="btn pri" type="button" id="pt-test">${ICO.ptz} Tes Putar Sekarang</button>
        </div>
      </div>

      <div class="panel">
        <h2>${ICO.cam} Multi-Kamera (Hingga 4 Kamera · Grid 2×2)</h2>
        <p class="hint">Tambahkan kamera garasi, halaman belakang, atau ruang tamu. Begitu disimpan, tombol <b>Grid 2×2</b> langsung muncul di tab Live.</p>
        <div class="scan-list">${camItemsHtml}</div>
        <div class="row2" style="margin-top:8px">
          <div class="fld"><label>Nama Kamera Baru</label><input id="mc-name" type="text" placeholder="Garasi / Belakang"></div>
          <div class="fld"><label>URL RTSP Kamera Baru</label><input id="mc-url" type="text" placeholder="rtsp://admin:PASS@192.168.1.4:554/h264_stream"></div>
        </div>
        <button class="btn pri" type="button" id="mc-add" style="width:100%" ${camListRes.tunnel_active?'':'disabled'}>+ Tambah Kamera</button>
      </div>

      <div class="panel">
        <h2>Zona Deteksi &amp; Kalibrasi Tinggi</h2>
        <p class="hint">Seret langsung di atas gambar kamera untuk mengatur area deteksi, zona terlarang, atau patokan tinggi.</p>
        <div class="seg" style="margin-bottom:10px">
          <button type="button" class="on" id="mode-roi">Deteksi (Biru)</button>
          <button type="button" id="mode-danger">Terlarang (Merah)</button>
          <button type="button" id="mode-height">Tinggi (Hijau)</button>
        </div>
        <div class="roi-wrap"><img id="roi-img" src="${esc(mediaUrl(`/live.jpg?${Date.now()}`))}" alt="Preview kamera"><canvas id="roi-cv"></canvas></div>
        <div class="actions" style="margin-top:10px;align-items:center">
          <button class="btn" type="button" id="clr-danger">Hapus Terlarang</button>
          <button class="btn" type="button" id="clr-height">Hapus Tinggi</button>
          <label style="font-size:12px;color:var(--mut);display:inline-flex;align-items:center;gap:6px;margin-left:auto">Patokan (cm):
            <input id="ref-cm" type="number" min="30" max="400" value="${cfg.height_ref?cfg.height_ref[4]:200}" style="width:76px;padding:6px 8px;border-radius:10px;border:1px solid var(--line);background:var(--surf)">
          </label>
        </div>
      </div>

      <div class="panel">
        <h2>${ICO.users} Pengenalan Wajah Keluarga (Whitelist Lokal)</h2>
        <p class="hint">Berjalan 100% lokal di laptop rumah tanpa internet. Wajah keluarga tidak memicu alarm palsu jam rawan, sementara orang asing langsung ditandai.</p>
        <div class="sw-row"><div><div class="sw-t">Aktifkan Whitelist Wajah Keluarga</div><div class="sw-s">Abaikan alarm malam/berlama-lama untuk anggota keluarga terdaftar</div></div>
          <label class="switch"><input type="checkbox" id="face-en" ${faceRes.enabled?'checked':''}><span class="slider"></span></label></div>
        ${faceItemsHtml}
        <div class="row2" style="margin-top:8px">
          <div class="fld"><label>Nama Anggota</label><input id="f-name" type="text" placeholder="Fathur / Ibu / Ayah"></div>
          <div class="fld"><label>Peran</label><input id="f-role" type="text" value="Keluarga" placeholder="Keluarga / Pemilik"></div>
        </div>
        <div class="fld"><label>Unggah Foto Wajah Jelas (dari Galeri HP)</label><input id="f-file" type="file" accept="image/*"></div>
        <div class="actions">
          <button class="btn pri" type="button" id="f-enroll-file" style="flex:1" ${faceRes.tunnel_active?'':'disabled'}>Daftarkan dari Foto</button>
          <button class="btn" type="button" id="f-enroll-live" style="flex:1" ${faceRes.tunnel_active?'':'disabled'}>Tangkap dari Live</button>
        </div>
      </div>
    </div>

    <div class="set-col">
      <div class="panel">
        <h2>${ICO.users} Hak Akses Ketat: Admin vs View-Only</h2>
        <p class="hint">Menu <b>Atur</b>, kontrol PTZ, Mode Siaga, dan tombol Hapus <b>hanya bisa diakses oleh Admin</b>. Semua akun lain otomatis masuk ke <b>Mode View-Only</b> (hanya menonton Live, Kejadian, Galeri 24J, Analitik &amp; AI).</p>
        ${userListHtml}
        <div class="int-card" style="margin-bottom:12px">
          <div class="int-head"><b>+ Buat Akun View-Only Baru (Keluarga / Tamu)</b><span class="pill-sm warn">View-Only</span></div>
          <div class="row2">
            <div class="fld" style="margin:4px 0"><label>Email Akun View-Only</label><input id="vw-email" type="email" placeholder="keluarga@gmail.com"></div>
            <div class="fld" style="margin:4px 0"><label>Password (min. 6 karakter)</label><input id="vw-pass" type="text" placeholder="Minimal 6 karakter"></div>
          </div>
          <button class="btn ok" type="button" id="vw-create" style="width:100%;margin-top:6px">+ Buat Akun View-Only Sekarang</button>
        </div>
        <div class="fld"><label>Daftar Email Admin Penuh (pisahkan koma · selain daftar ini otomatis View-Only)</label><input id="rl-adm" type="text" value="${esc(rolesRes.admin_emails||rolesRes.current_email||'')}" placeholder="cctv@fathur.id"></div>
        <div class="fld"><label>Daftar Email View-Only yang Diizinkan Login</label><input id="rl-view" type="text" value="${esc(rolesRes.viewer_emails||'')}" placeholder="ayah@gmail.com, ibu@gmail.com"></div>
        <button class="btn pri" type="button" id="rl-save" style="width:100%">Simpan Daftar Hak Akses</button>
      </div>

      <div class="panel">
        <h2>Deteksi, Keamanan &amp; AI</h2>
        <div class="sw-row"><div><div class="sw-t">Mode Siaga Penuh</div><div class="sw-s">Setiap orang langsung ditandai Mencurigakan &amp; kirim notifikasi</div></div>
          <label class="switch"><input type="checkbox" id="s-instant" ${cfg.instant_alarm?'checked':''}><span class="slider red"></span></label></div>
        <div class="sw-row"><div><div class="sw-t">Deteksi Orang</div><div class="sw-s">Catat orang, warna baju, &amp; estimasi tinggi</div></div>
          <label class="switch"><input type="checkbox" id="c-person" ${cfg.detect_classes.includes('person')?'checked':''}><span class="slider"></span></label></div>
        <div class="sw-row"><div><div class="sw-t">Deteksi Kendaraan</div><div class="sw-s">Motor, mobil, sepeda, truk</div></div>
          <label class="switch"><input type="checkbox" id="c-vehicle" ${cfg.detect_classes.includes('vehicle')?'checked':''}><span class="slider"></span></label></div>
        <div class="sw-row"><div><div class="sw-t">Deteksi Hewan</div><div class="sw-s">Kucing, anjing, burung, dll.</div></div>
          <label class="switch"><input type="checkbox" id="c-animal" ${cfg.detect_classes.includes('animal')?'checked':''}><span class="slider"></span></label></div>
        <div class="sw-row"><div><div class="sw-t">Baca Plat Nomor &amp; Merek Mobil/Motor (AI)</div><div class="sw-s">Otomatis kenali plat, merek/model (Vario, Avanza, dll.) &amp; hitung peringkat tersering</div></div>
          <label class="switch"><input type="checkbox" id="s-plate-ai" ${cfg.plate_ai_enabled!==false?'checked':''}><span class="slider"></span></label></div>

        <div class="row2" style="margin-top:8px">
          <div class="fld"><label>Jam Rawan Mulai</label><input id="s-start" type="time" value="${esc(cfg.suspicious_start)}"></div>
          <div class="fld"><label>Jam Rawan Selesai</label><input id="s-end" type="time" value="${esc(cfg.suspicious_end)}"></div>
        </div>
        <div class="row2">
          <div class="fld"><label>Batas Berlama-lama (detik)</label><input id="s-loiter" type="number" min="3" value="${cfg.loiter_seconds}"></div>
          <div class="fld"><label>AI Vision Analisis Foto</label>
            <select id="s-gem">
              <option value="deepseek-hemat:fast" ${cfg.gemini_model==='deepseek-hemat:fast'?'selected':''}>DeepSeek Hemat Cepat (Rekomendasi)</option>
              <option value="deepseek-hemat:flash" ${cfg.gemini_model==='deepseek-hemat:flash'?'selected':''}>DeepSeek Hemat Detail</option>
              <option value="gemini-3.5-flash-lite" ${cfg.gemini_model==='gemini-3.5-flash-lite'?'selected':''}>Gemini 3.5 Flash-Lite</option>
              <option value="gemini-3.8-flash" ${cfg.gemini_model==='gemini-3.8-flash'?'selected':''}>Gemini 3.8 Flash (Detail)</option>
              <option value="off" ${!cfg.gemini_enabled?'selected':''}>Nonaktif</option>
            </select>
          </div>
        </div>
        <div class="row2">
          <div class="fld"><label>Simpan Rekaman (Hari)</label><input id="s-ret" type="number" min="1" value="${cfg.retention_days}"></div>
          <div class="fld"><label>Minimal Disk Kosong (GB)</label><input id="s-free" type="number" min="1" step="0.5" value="${cfg.min_free_gb}"></div>
        </div>
        <button class="btn pri" id="save-set" style="width:100%;padding:13px;margin-top:8px">Simpan Pengaturan Deteksi &amp; AI</button>
      </div>

      <div class="panel">
        <h2>${ICO.bolt} Otomasi Smart Home &amp; Laporan Harian AI</h2>
        <p class="hint">Jalankan sirine speaker laptop, nyalakan lampu teras (Bardi/Tuya/Home Assistant/IFTTT), atau kirim laporan keamanan pagi AI otomatis.</p>
        <div class="sw-row"><div><div class="sw-t">Laporan Pagi AI Otomatis</div><div class="sw-s">Ringkasan DeepSeek otomatis dikirim ke Telegram/Discord/WA</div></div>
          <label class="switch"><input type="checkbox" id="au-daily" ${autoRes.daily_report_enabled?'checked':''}><span class="slider"></span></label></div>
        <div class="row2" style="align-items:end;margin-bottom:10px">
          <div class="fld" style="margin:0"><label>Jam Kirim Laporan</label><input id="au-time" type="time" value="${esc(autoRes.daily_report_time||'07:00')}"></div>
          <div class="actions">
            <button class="btn" type="button" id="au-send-now" style="flex:1">Kirim Laporan</button>
            <button class="btn bad" type="button" id="au-siren-test">Tes Sirine</button>
          </div>
        </div>
        <div id="au-rules-box"></div>
        <div class="actions" style="margin-top:8px">
          <button class="btn" type="button" id="au-add-rule">+ Tambah Aturan</button>
          <button class="btn ok" type="button" id="au-save" style="flex:1">Simpan Otomasi</button>
        </div>
      </div>

      <div class="panel">
        <h2>${ICO.cloud} Backup Cloud Google Drive / Google One</h2>
        <p class="hint">Pakai langsung ruang penyimpanan <b>Google One (15 GB gratis – 2 TB)</b> milik akun Google Anda. Cara termudah: salin script mini ke <b>script.google.com</b> → Deploy sebagai Web App → tempel 1 URL di bawah.</p>
        <div class="diag-box ${gdRes.configured?'ok':''}">
          <i class="sdot ${gdRes.configured?'ok':''}"></i>
          <span>${gdRes.configured?`Google Drive / Google One aktif via ${gdRes.method==='apps_script'?'Apps Script':'OAuth2 API'} (folder: ${esc(gdRes.folder_name||'CCTV-Satpam')})`:'Google Drive / Google One belum terhubung — ikuti 2 langkah di bawah'}</span>
        </div>
        <div class="actions" style="margin-bottom:10px">
          <button class="btn pri" type="button" id="gd-copy-script">Salin Script Google Drive</button>
          <a class="btn" href="https://script.google.com/home/projects/create" target="_blank" rel="noopener">Buka script.google.com</a>
        </div>
        <div class="row2">
          <div class="fld"><label>Mode Backup Google One</label>
            <select id="gd-mode">
              <option value="suspicious" ${(gdRes.mode||'suspicious')==='suspicious'?'selected':''}>Kejadian Mencurigakan (Hemat)</option>
              <option value="all_clips" ${gdRes.mode==='all_clips'?'selected':''}>Semua Foto &amp; Klip Deteksi</option>
              <option value="all_with_24h" ${gdRes.mode==='all_with_24h'?'selected':''}>Semua + Rekaman 24 Jam (Google One Besar · OAuth2)</option>
              <option value="off" ${gdRes.mode==='off'?'selected':''}>Nonaktif</option>
            </select>
          </div>
          <div class="fld"><label>Nama Folder di Google Drive</label><input id="gd-fname" type="text" value="${esc(gdRes.folder_name||'CCTV-Satpam')}" placeholder="CCTV-Satpam"></div>
        </div>
        <div class="fld"><label>URL Web App Google Apps Script (Disarankan · Tidak Pernah Expired)</label>
          <input id="gd-url" type="url" value="${esc(gdRes.webhook_url||'')}" placeholder="https://script.google.com/macros/s/AKfycb.../exec">
        </div>
        <div class="row2">
          <div class="fld"><label>Token Rahasia Script (opsional) ${gdRes.has_webhook_secret?'(tersimpan)':''}</label><input id="gd-sec" type="password" placeholder="Kosongkan jika tidak dipakai"></div>
          <div class="fld"><label>Folder ID Google Drive (opsional)</label><input id="gd-fid" type="text" value="${esc(gdRes.folder_id||'')}" placeholder="Kosongkan = buat otomatis"></div>
        </div>
        <details style="margin:8px 0 12px;background:var(--surf);border:1px solid var(--line);border-radius:12px;padding:10px 12px">
          <summary style="font-size:12.5px;font-weight:700;cursor:pointer;color:var(--mut)">Opsi Lanjutan: Google Drive API v3 (OAuth2 Refresh Token untuk video besar)</summary>
          <div class="fld" style="margin-top:8px"><label>OAuth Client ID</label><input id="gd-cid" type="text" value="${esc(gdRes.client_id||'')}" placeholder="xxxx.apps.googleusercontent.com"></div>
          <div class="row2">
            <div class="fld"><label>Client Secret ${gdRes.has_oauth_secrets?'(tersimpan)':''}</label><input id="gd-csec" type="password" placeholder="Kosongkan jika tidak diubah"></div>
            <div class="fld"><label>Refresh Token ${gdRes.has_oauth_secrets?'(tersimpan)':''}</label><input id="gd-rtok" type="password" placeholder="Kosongkan jika tidak diubah"></div>
          </div>
        </details>
        <div class="row2" style="margin-top:8px">
          <div class="fld"><label>Target Kuota Google One (GB)</label><input id="gd-quota-gb" type="number" min="5" max="5000" value="${Number(gdRes.quota_gb||100)}"></div>
          <div class="fld"><label>Auto-Bersihkan Drive Saat Penuh (%)</label><input id="gd-keep-pct" type="number" min="50" max="98" value="${Number(gdRes.quota_keep_pct||85)}"></div>
        </div>
        <label class="chk" style="margin:6px 0 10px;display:flex;align-items:center;gap:8px;font-size:13px">
          <input id="gd-del-local" type="checkbox" ${gdRes.delete_local_after_upload!==false?'checked':''}>
          <span><b>Auto-Hapus File Lokal Setelah Aman di Google Drive</b> (hemat SSD laptop, rekaman tetap bisa diputar dari Drive)</span>
        </label>
        ${gdQuota&&gdQuota.ok?`
        <div style="margin:8px 0 12px;padding:10px 12px;border-radius:12px;background:var(--surf);border:1px solid var(--line)">
          <div style="display:flex;justify-content:space-between;font-size:12.5px;margin-bottom:6px">
            <b>Kuota Google One (${esc(gdQuota.user_email||'Terhubung')})</b>
            <span>${gdQuota.used_gb} GB / ${gdQuota.limit_gb} GB (${gdQuota.pct}%)</span>
          </div>
          <div style="height:8px;border-radius:99px;background:rgba(255,255,255,.08);overflow:hidden">
            <div style="height:100%;width:${Math.min(100,gdQuota.pct)}%;background:${gdQuota.pct>=85?'var(--bad)':'var(--ok)'}"></div>
          </div>
        </div>`:''}
        <div class="actions" style="flex-wrap:wrap;gap:8px">
          <button class="btn ok" type="button" id="gd-save" style="flex:1">Simpan Google One</button>
          <button class="btn pri" type="button" id="gd-sync-now">Sync ke Drive Sekarang</button>
          <button class="btn" type="button" id="gd-cleanup">Bersihkan Kuota</button>
          <button class="btn" type="button" id="gd-test">Tes Upload</button>
        </div>
        <details style="margin-top:12px;background:var(--surf);border:1px solid var(--line);border-radius:12px;padding:10px 12px">
          <summary style="font-size:13px;font-weight:700;cursor:pointer;color:var(--txt)">Galeri &amp; Pemutar Video Langsung dari Google Drive</summary>
          <div class="actions" style="margin-top:10px;gap:8px;flex-wrap:wrap">
            <select id="gd-gal-folder" style="flex:1;min-width:140px">
              <option value="rekaman">Rekaman 24 Jam</option>
              <option value="clips">Klip Event</option>
              <option value="photos">Foto Deteksi</option>
              <option value="database">Backup Database</option>
            </select>
            <button class="btn pri" type="button" id="gd-load-files">Muat dari Google Drive</button>
          </div>
          <div id="gd-player-wrap" style="margin-top:10px;display:none">
            <video id="gd-video" controls playsinline style="width:100%;max-height:320px;border-radius:10px;background:#000"></video>
            <div id="gd-video-title" style="font-size:12px;color:var(--mut);margin-top:4px"></div>
          </div>
          <div id="gd-files-list" style="margin-top:10px;display:flex;flex-direction:column;gap:6px;max-height:260px;overflow:auto">
            <div class="hint">Klik "Muat dari Google Drive" untuk melihat &amp; memutar arsip langsung dari Google One.</div>
          </div>
        </details>
      </div>

      <div class="panel">
        <h2>${ICO.cloud} Backup Cloud Cloudflare R2 (10 GB Gratis)</h2>
        <p class="hint">Simpan otomatis foto &amp; klip mencurigakan ke Cloudflare R2 (10 GB/bulan gratis, egress Rp 0) agar bukti aman meski laptop mati/hilang.</p>
        <div class="diag-box ${r2Res.configured?'ok':''}">
          <i class="sdot ${r2Res.configured?'ok':''}"></i>
          <span>${r2Res.configured?`Backup R2 aktif (${esc(r2Res.bucket)} · mode ${esc(r2Res.mode)} · kuota ${Number(r2Res.quota_gb||10)} GB)`:'Cloudflare R2 belum aktif — isi data bucket di bawah untuk mengaktifkan'}</span>
        </div>
        <div class="row2">
          <div class="fld"><label>Mode Backup Otomatis</label>
            <select id="r2-mode">
              <option value="suspicious" ${(r2Res.mode||'suspicious')==='suspicious'?'selected':''}>Kejadian Mencurigakan (Hemat)</option>
              <option value="all_clips" ${r2Res.mode==='all_clips'?'selected':''}>Semua Foto &amp; Klip Deteksi</option>
              <option value="off" ${r2Res.mode==='off'?'selected':''}>Nonaktif</option>
            </select>
          </div>
          <div class="fld"><label>Nama Bucket R2</label><input id="r2-bkt" type="text" value="${esc(r2Res.bucket||'')}" placeholder="cctv-backup"></div>
        </div>
        <div class="fld"><label>S3 Endpoint R2</label><input id="r2-ep" type="url" value="${esc(r2Res.endpoint||'')}" placeholder="https://ACCOUNT_ID.r2.cloudflarestorage.com"></div>
        <div class="row2">
          <div class="fld"><label>Access Key ID ${r2Res.has_keys?'(tersimpan)':''}</label><input id="r2-ak" type="password" placeholder="Kosongkan jika tidak diubah"></div>
          <div class="fld"><label>Secret Access Key ${r2Res.has_keys?'(tersimpan)':''}</label><input id="r2-sk" type="password" placeholder="Kosongkan jika tidak diubah"></div>
        </div>
        <div class="fld"><label>Public URL Bucket (opsional)</label><input id="r2-pub" type="url" value="${esc(r2Res.public_url||'')}" placeholder="https://pub-xxxx.r2.dev"></div>
        <div class="actions">
          <button class="btn ok" type="button" id="r2-save" style="flex:1">Simpan R2</button>
          <button class="btn" type="button" id="r2-test">Tes Koneksi R2</button>
        </div>
      </div>

      <div class="panel">
        <h2>${ICO.spark} AI Vision &amp; Revisi API Key (Gemini + DeepSeek)</h2>
        <p class="hint">Mode <b>Otomatis (Disarankan)</b>: Foto CCTV &amp; pembaca plat nomor (Vision) diproses oleh <b>Gemini</b> agar tidak error HTTP 400, sedangkan Asisten Chat &amp; Laporan Teks memakai <b>DeepSeek</b> dengan cadangan otomatis.</p>
        <div class="row2">
          <div class="fld"><label>Mode Provider AI</label>
            <select id="ai-prov">
              <option value="auto" ${(aiCfg.ai_provider||'auto')==='auto'?'selected':''}>Otomatis (Gemini Vision + DeepSeek Chat)</option>
              <option value="gemini" ${aiCfg.ai_provider==='gemini'?'selected':''}>Hanya Gemini</option>
              <option value="deepseek" ${aiCfg.ai_provider==='deepseek'?'selected':''}>Hanya DeepSeek</option>
              <option value="off" ${aiCfg.ai_provider==='off'?'selected':''}>Nonaktif</option>
            </select>
          </div>
          <div class="fld"><label>Model Gemini Vision</label><input id="ai-gem-model" type="text" value="${esc(aiCfg.gemini_model||'gemini-3.5-flash-lite')}"></div>
        </div>
        <div class="fld"><label>Revisi Gemini API Key ${aiCfg.has_gemini_key?'(tersimpan)':''}</label><input id="ai-gem-key" type="password" placeholder="Kosongkan jika tidak ingin mengubah API Key Gemini"></div>
        <div class="row2">
          <div class="fld"><label>DeepSeek Base URL</label><input id="ai-ds-url" type="url" value="${esc(aiCfg.deepseek_base_url||'https://tokenai.lingkarmaya.id/v1')}"></div>
          <div class="fld"><label>Model DeepSeek (5 Model Aktif + Auto-Failover)</label>
            <select id="ai-ds-model">
              <option value="deepseek-hemat:v4-flash" ${(aiCfg.deepseek_model||'deepseek-hemat:v4-flash')==='deepseek-hemat:v4-flash'?'selected':''}>deepseek-hemat:v4-flash (Terbaik · V4)</option>
              <option value="deepseek-hemat:flash" ${aiCfg.deepseek_model==='deepseek-hemat:flash'?'selected':''}>deepseek-hemat:flash (Tercepat)</option>
              <option value="deepseek-hemat" ${aiCfg.deepseek_model==='deepseek-hemat'?'selected':''}>deepseek-hemat (Standar)</option>
              <option value="deepseek-hemat:fast" ${aiCfg.deepseek_model==='deepseek-hemat:fast'?'selected':''}>deepseek-hemat:fast (Ringan)</option>
              <option value="deepseek-hemat:night" ${aiCfg.deepseek_model==='deepseek-hemat:night'?'selected':''}>deepseek-hemat:night (Mode Malam)</option>
            </select>
          </div>
        </div>
        <div class="row2">
          <div class="fld"><label>Revisi DeepSeek API Key #1 ${aiCfg.has_deepseek_key?'(tersimpan)':''}</label><input id="ai-ds-key" type="password" placeholder="API Key #1 (kosongkan jika tetap)"></div>
          <div class="fld"><label>DeepSeek API Key #2 (Load Balance / Failover) ${aiCfg.has_deepseek_key_2?'(tersimpan)':''}</label><input id="ai-ds-key2" type="password" placeholder="API Key #2 cadangan (kosongkan jika tetap)"></div>
        </div>
        <div class="actions">
          <button class="btn ok" type="button" id="ai-save" style="flex:1">Simpan API Key AI</button>
          <button class="btn pri" type="button" id="ai-test">Tes Koneksi AI</button>
        </div>
        <div id="ai-test-out" class="hint" style="margin-top:8px"></div>
      </div>

      <div class="panel">
        <h2>${ICO.shield} Enterprise Command Center &amp; Log Audit Keamanan</h2>
        <p class="hint">Pantau kesehatan server skala besar (uptime, kamera aktif, sync Google Drive, R2 10 GB) serta riwayat audit seluruh aksi Admin.</p>
        <div id="noc-metrics-box" class="diag-box ok" style="margin-bottom:10px">
          <i class="sdot ok"></i>
          <span>Memuat telemetri server Enterprise v9.0...</span>
        </div>
        <div style="margin-bottom:10px;padding:10px 12px;border-radius:12px;background:var(--surf);border:1px solid var(--line)">
          <div style="font-size:13px;font-weight:700;margin-bottom:4px">AI Self-Healing CCTV &amp; Wi-Fi Hunter (DeepSeek)</div>
          <div id="heal-status-txt" class="hint" style="margin-bottom:8px">Otomatis memindai perangkat Wi-Fi (ARP + LAN) dan berkonsultasi dengan DeepSeek AI jika kamera tidak merespons.</div>
          <button class="btn ok" type="button" id="btn-heal-now" style="width:100%">Cari &amp; Pulihkan Kamera Sekarang (Wi-Fi + DeepSeek AI)</button>
        </div>
        <div class="actions" style="gap:8px;flex-wrap:wrap">
          <button class="btn pri" type="button" id="aud-load" style="flex:1">Muat Log Audit Keamanan</button>
          <a class="btn" id="aud-csv" href="#" target="_blank" rel="noopener">Ekspor CSV Audit</a>
        </div>
        <div id="aud-list" style="margin-top:10px;display:flex;flex-direction:column;gap:6px;max-height:240px;overflow:auto">
          <div class="hint">Klik "Muat Log Audit Keamanan" untuk melihat riwayat aktivitas Admin &amp; sistem.</div>
        </div>
      </div>

      <div class="panel">
        <h2>${ICO.plug} Integrasi Pihak Ketiga (Notifikasi &amp; Webhook)</h2>
        <p class="hint">Hubungkan CCTV ke Telegram, Discord, ntfy.sh, WhatsApp, atau Home Assistant / n8n / IFTTT. Semua kanal aktif otomatis menerima peringatan.</p>

        <div class="int-card">
          <div class="int-head">
            <b>Telegram Bot 2-Arah <span class="pill-sm ${intCfg.telegram&&intCfg.telegram.enabled?'ok':'warn'}">${intCfg.telegram&&intCfg.telegram.enabled?'Aktif':'Belum'}</span></b>
            <button class="mini" type="button" data-testch="telegram">Tes</button>
          </div>
          <div class="fld" style="margin:6px 0"><label>Bot Token (/foto, /analisis, /ringkas, /status, /alarm)</label><input id="s-tgt" type="text" value="${esc(cfg.telegram_token)}" placeholder="123456:ABC-..."></div>
          <div class="fld" style="margin:6px 0 0"><label>Chat ID</label><input id="s-tgc" type="text" value="${esc(cfg.telegram_chat_id)}" placeholder="123456789"></div>
        </div>

        <div class="int-card">
          <div class="int-head">
            <b>Discord Webhook <span class="pill-sm ${intCfg.discord&&intCfg.discord.enabled?'ok':'warn'}">${intCfg.discord&&intCfg.discord.enabled?'Aktif':'Gratis'}</span></b>
            <button class="mini" type="button" data-testch="discord">Tes</button>
          </div>
          <div class="fld" style="margin:6px 0 0"><label>Webhook URL (kirim embed + foto CCTV langsung)</label><input id="i-disc" type="url" value="${esc((intCfg.discord&&intCfg.discord.webhook_url)||'')}" placeholder="https://discord.com/api/webhooks/..."></div>
        </div>

        <div class="int-card">
          <div class="int-head">
            <b>ntfy.sh Push Instan <span class="pill-sm ${intCfg.ntfy&&intCfg.ntfy.enabled?'ok':'warn'}">${intCfg.ntfy&&intCfg.ntfy.enabled?'Aktif':'Gratis'}</span></b>
            <button class="mini" type="button" data-testch="ntfy">Tes</button>
          </div>
          <div class="row2">
            <div class="fld" style="margin:6px 0 0"><label>Nama Topik Rahasia</label><input id="i-ntfy" type="text" value="${esc((intCfg.ntfy&&intCfg.ntfy.topic)||'')}" placeholder="cctv-rumah-rahasia99"></div>
            <div class="fld" style="margin:6px 0 0"><label>Server ntfy</label><input id="i-ntfys" type="url" value="${esc((intCfg.ntfy&&intCfg.ntfy.server)||'https://ntfy.sh')}"></div>
          </div>
        </div>

        <div class="int-card">
          <div class="int-head">
            <b>WhatsApp (Fonnte) <span class="pill-sm ${intCfg.whatsapp&&intCfg.whatsapp.enabled?'ok':'warn'}">${intCfg.whatsapp&&intCfg.whatsapp.enabled?'Aktif':'Opsional'}</span></b>
            <button class="mini" type="button" data-testch="whatsapp">Tes</button>
          </div>
          <div class="row2">
            <div class="fld" style="margin:6px 0 0"><label>Token Fonnte ${intCfg.whatsapp&&intCfg.whatsapp.has_token?'(tersimpan)':''}</label><input id="i-wat" type="password" placeholder="Kosongkan jika tidak diubah"></div>
            <div class="fld" style="margin:6px 0 0"><label>No. WA Tujuan (628...)</label><input id="i-wan" type="text" value="${esc((intCfg.whatsapp&&intCfg.whatsapp.target)||'')}" placeholder="6281234567890"></div>
          </div>
        </div>

        <div class="int-card">
          <div class="int-head">
            <b>Custom Webhook (Home Assistant / n8n / IFTTT) <span class="pill-sm ${intCfg.webhook&&intCfg.webhook.enabled?'ok':'warn'}">${intCfg.webhook&&intCfg.webhook.enabled?'Aktif':'IoT'}</span></b>
            <button class="mini" type="button" data-testch="webhook">Tes</button>
          </div>
          <div class="fld" style="margin:6px 0"><label>Webhook Endpoint URL (POST JSON + X-CCTV-Signature)</label><input id="i-whu" type="url" value="${esc((intCfg.webhook&&intCfg.webhook.url)||'')}" placeholder="https://homeassistant.local/api/webhook/cctv"></div>
          <div class="fld" style="margin:6px 0 0"><label>HMAC Secret (opsional) ${intCfg.webhook&&intCfg.webhook.has_secret?'(tersimpan)':''}</label><input id="i-whs" type="password" placeholder="Kosongkan jika tidak diubah"></div>
        </div>

        <button class="btn ok" type="button" id="save-int" style="width:100%;padding:12px">Simpan Semua Integrasi</button>
      </div>
    </div>
  </div>`;

  wireAndroid();

  // Wire Multi-Camera add & delete
  $('mc-add').onclick=async()=>{
    const nm=$('mc-name').value.trim(),url=$('mc-url').value.trim();
    if(!nm||!url){toast('Isi nama kamera dan URL RTSP kamera baru',true);return}
    haptic(15);$('mc-add').disabled=true;
    try{
      const r=await apiFetch('/api/cameras',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({name:nm,rtsp_url:url,enabled:true})});
      const d=await r.json();
      if(r.ok){toast(`Kamera '${nm}' ditambahkan!`);loadStatus();renderSettings()}
      else toast(d.detail||'Gagal menambah kamera',true);
    }catch(e){if(e.message!=='auth')toast('Gagal menambah kamera',true)}
    $('mc-add').disabled=false;
  };
  document.querySelectorAll('[data-delcam]').forEach(btn=>btn.onclick=async()=>{
    haptic(15);const cid=btn.dataset.delcam;btn.disabled=true;
    const r=await apiFetch(`/api/cameras/${encodeURIComponent(cid)}`,{method:'DELETE'});
    if(r.ok){toast('Kamera dihapus');loadStatus();renderSettings()}else toast('Gagal menghapus kamera',true);
  });

  // Wire Family Face Whitelist
  $('face-en').onchange=async()=>{
    const en=$('face-en').checked;
    const r=await apiFetch('/api/faces/toggle',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({enabled:en})});
    if(r.ok)toast(en?'Whitelist wajah keluarga diaktifkan':'Whitelist wajah keluarga dimatikan');
  };
  const submitFace=async(fromLive,imgB64='')=>{
    const nm=$('f-name').value.trim(),rl=$('f-role').value.trim()||'Keluarga';
    if(!nm){toast('Masukkan nama anggota keluarga terlebih dahulu',true);return}
    haptic(15);
    try{
      const r=await apiFetch('/api/faces/enroll',{method:'POST',headers:{'Content-Type':'application/json'},
        body:JSON.stringify({name:nm,role:rl,whitelist:true,from_live:fromLive,image_b64:imgB64,camera_id:activeCamId})});
      const d=await r.json();
      if(r.ok){
        toast(d.member&&!d.member.face_detected?`Wajah '${nm}' disimpan (tips: pakai foto lebih jelas menghadap depan agar makin akurat)`:`Wajah keluarga '${nm}' berhasil didaftarkan!`);
        renderSettings();
      }else toast(d.detail||'Gagal mendaftarkan wajah',true);
    }catch(e){if(e.message!=='auth')toast('Gagal mendaftarkan wajah',true)}
  };
  $('f-enroll-live').onclick=()=>submitFace(true);
  $('f-enroll-file').onclick=()=>{
    const f=$('f-file').files&&$('f-file').files[0];
    if(!f){toast('Pilih file foto wajah dari galeri terlebih dahulu',true);return}
    const rd=new FileReader();
    rd.onload=()=>submitFace(false,String(rd.result||''));
    rd.readAsDataURL(f);
  };
  document.querySelectorAll('[data-delface]').forEach(btn=>btn.onclick=async()=>{
    haptic(15);const mid=btn.dataset.delface;btn.disabled=true;
    const r=await apiFetch(`/api/faces/${encodeURIComponent(mid)}`,{method:'DELETE'});
    if(r.ok){toast('Data wajah dihapus');renderSettings()}else toast('Gagal menghapus wajah',true);
  });

  // Wire Smart Home Automation Rules + PTZ Patrol Schedule
  const renderRules=()=>{
    const box=$('au-rules-box');if(!box)return;
    box.innerHTML=autoRules.map((rl,idx)=>`
      <div class="rule-card" data-ridx="${idx}">
        <div class="rule-head">
          <label style="display:flex;align-items:center;gap:8px;font-weight:700;font-size:13px;cursor:pointer">
            <input type="checkbox" class="rl-on" ${rl.enabled?'checked':''}> Aktif
          </label>
          <button type="button" class="mini bad rl-del" data-rdel="${idx}">Hapus</button>
        </div>
        <div class="row2">
          <div class="fld" style="margin:4px 0"><label>Nama Aturan</label><input type="text" class="rl-name" value="${esc(rl.name||'')}"></div>
          <div class="fld" style="margin:4px 0"><label>Pemicu (Trigger)</label>
            <select class="rl-trig">
              <option value="suspicious" ${rl.trigger==='suspicious'?'selected':''}>Kejadian Mencurigakan</option>
              <option value="unknown_person" ${rl.trigger==='unknown_person'?'selected':''}>Orang Tidak Dikenal</option>
              <option value="any_person" ${rl.trigger==='any_person'?'selected':''}>Semua Orang</option>
              <option value="vehicle" ${rl.trigger==='vehicle'?'selected':''}>Kendaraan</option>
            </select>
          </div>
        </div>
        <div class="row2">
          <div class="fld" style="margin:4px 0"><label>Jam Aktif Mulai</label><input type="time" class="rl-t1" value="${esc(rl.time_start||'00:00')}"></div>
          <div class="fld" style="margin:4px 0"><label>Jam Aktif Selesai</label><input type="time" class="rl-t2" value="${esc(rl.time_end||'23:59')}"></div>
        </div>
        <div class="actions" style="margin:6px 0">
          <label class="chip" style="cursor:pointer"><input type="checkbox" class="rl-sir" ${rl.laptop_siren?'checked':''}> Sirine Laptop</label>
          <label class="chip" style="cursor:pointer"><input type="checkbox" class="rl-r2" ${rl.r2_backup?'checked':''}> Backup R2</label>
        </div>
        <div class="fld" style="margin:4px 0 0"><label>Webhook Lampu / Smart Home (Bardi / Home Assistant / IFTTT — opsional)</label>
          <input type="url" class="rl-wh" value="${esc(rl.webhook_url||'')}" placeholder="https://maker.ifttt.com/trigger/lampu_teras/with/key/...">
        </div>
      </div>`).join('')||'<p class="hint">Belum ada aturan otomasi. Klik + Tambah Aturan.</p>';
    box.querySelectorAll('[data-rdel]').forEach(b=>b.onclick=()=>{autoRules.splice(+b.dataset.rdel,1);renderRules()});
  };
  const collectRules=()=>Array.from(document.querySelectorAll('#au-rules-box .rule-card')).map((el,i)=>({
    id:(autoRules[i]&&autoRules[i].id)||('rule_'+(i+1)),
    enabled:el.querySelector('.rl-on').checked,
    name:el.querySelector('.rl-name').value.trim()||('Aturan '+(i+1)),
    trigger:el.querySelector('.rl-trig').value,
    time_start:el.querySelector('.rl-t1').value||'00:00',
    time_end:el.querySelector('.rl-t2').value||'23:59',
    cooldown_s:(autoRules[i]&&autoRules[i].cooldown_s)||60,
    laptop_siren:el.querySelector('.rl-sir').checked,
    r2_backup:el.querySelector('.rl-r2').checked,
    webhook_url:el.querySelector('.rl-wh').value.trim(),
    webhook_payload:(autoRules[i]&&autoRules[i].webhook_payload)||'',
  }));
  const collectPatrol=()=>({
    enabled:$('pt-en').checked,
    time_start:$('pt-start').value||'21:00',
    time_end:$('pt-end').value||'05:00',
    interval_min:Math.max(1,Math.min(240,+$('pt-int').value||25)),
    mode:$('pt-mode').value||'sweep',
    step_sec:Math.max(0.3,Math.min(4.0,+$('pt-step').value||1.2)),
    pause_on_person:$('pt-pause').checked,
  });
  const saveAutomationAll=async(btn,successMsg)=>{
    haptic(15);btn.disabled=true;
    const payload={
      daily_report_enabled:$('au-daily').checked,
      daily_report_time:$('au-time').value||'07:00',
      ptz_patrol:collectPatrol(),
      rules:collectRules(),
    };
    try{
      const r=await apiFetch('/api/automation',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});
      if(r.ok){
        toast(successMsg);
        loadStatus();
        const pt=payload.ptz_patrol;
        if($('pt-diag-box'))$('pt-diag-box').className='diag-box '+(pt.enabled?'ok':'');
        if($('pt-diag-txt'))$('pt-diag-txt').textContent=pt.enabled?`Jadwal aktif ${pt.time_start}–${pt.time_end} · tiap ${pt.interval_min} menit`:'Patroli putar otomatis sedang dimatikan';
      }else toast('Gagal menyimpan pengaturan otomasi/patroli',true);
    }catch(e){if(e.message!=='auth')toast('Gagal menyimpan pengaturan otomasi/patroli',true)}
    btn.disabled=false;
  };
  renderRules();
  $('au-add-rule').onclick=()=>{
    autoRules=collectRules();
    autoRules.push({id:'rule_'+(autoRules.length+1),name:'Aturan Baru',enabled:true,trigger:'suspicious',time_start:'22:00',time_end:'05:00',cooldown_s:60,laptop_siren:true,webhook_url:'',webhook_payload:'',r2_backup:true});
    renderRules();
  };
  $('au-save').onclick=()=>saveAutomationAll($('au-save'),'Aturan otomasi, patroli PTZ & jadwal laporan disimpan!');
  $('pt-save').onclick=()=>saveAutomationAll($('pt-save'),`Jadwal Patroli PTZ (${$('pt-start').value}–${$('pt-end').value} tiap ${$('pt-int').value} menit) disimpan!`);
  $('pt-test').onclick=async()=>{
    haptic(20);const b=$('pt-test');b.disabled=true;b.textContent='Memutar Kamera...';
    try{
      await apiFetch('/api/automation',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({
        daily_report_enabled:$('au-daily').checked,daily_report_time:$('au-time').value||'07:00',ptz_patrol:collectPatrol(),rules:collectRules(),
      })});
      const r=await apiFetch(`/api/automation/test-patrol?camera_id=${encodeURIComponent(activeCamId)}`,{method:'POST'});
      const d=await r.json();
      toast(d.message||d.detail||(d.ok?'Siklus patroli PTZ selesai!':'Kamera belum merespons ONVIF PTZ.'),!r.ok||!d.ok);
      loadStatus();
    }catch(e){if(e.message!=='auth')toast('Gagal menjalankan tes putar patroli PTZ',true)}
    b.disabled=false;b.innerHTML=ICO.ptz+' Tes Putar Sekarang';
  };
  $('au-siren-test').onclick=async()=>{
    haptic(25);$('au-siren-test').disabled=true;
    try{
      const r=await apiFetch('/api/automation/test-siren',{method:'POST'});
      const d=await r.json();
      toast(d.message||d.detail||'Sirine dites!',!r.ok||!d.ok);
    }catch(e){if(e.message!=='auth')toast('Gagal menyalakan sirine laptop',true)}
    $('au-siren-test').disabled=false;
  };
  $('au-send-now').onclick=async()=>{
    haptic(18);const b=$('au-send-now');b.disabled=true;b.textContent='Menyusun AI...';
    try{
      const r=await apiFetch('/api/automation/send-report',{method:'POST'});
      const d=await r.json();
      if(r.ok&&d.ok)toast('Laporan Harian AI berhasil dikirim ke Telegram/Discord/WA!');
      else toast(d.detail||'Gagal mengirim laporan harian AI',true);
    }catch(e){if(e.message!=='auth')toast('Gagal menghubungi server untuk laporan AI',true)}
    b.disabled=false;b.textContent='Kirim Laporan';
  };

  // Wire Google Drive / Google One Backup
  $('gd-copy-script').onclick=async()=>{
    haptic(15);
    const code=(gdRes&&gdRes.apps_script_code)||'';
    if(!code){toast('Script Google Drive tidak tersedia',true);return}
    let copied=false;
    try{
      if(navigator.clipboard&&navigator.clipboard.writeText){
        await navigator.clipboard.writeText(code);copied=true;
      }
    }catch{}
    if(!copied){
      try{
        const ta=document.createElement('textarea');ta.value=code;ta.style.position='fixed';ta.style.opacity='0';
        document.body.appendChild(ta);ta.focus();ta.select();copied=document.execCommand('copy');ta.remove();
      }catch{}
    }
    toast(copied?'Script disalin! Tempel di script.google.com → Deploy → Web App (akses: Anyone).':'Gagal menyalin otomatis — izinkan clipboard browser',!copied);
  };
  $('gd-save').onclick=async()=>{
    haptic(15);$('gd-save').disabled=true;
    const payload={
      mode:$('gd-mode').value,
      webhook_url:$('gd-url').value.trim(),
      webhook_secret:$('gd-sec').value.trim(),
      folder_name:$('gd-fname').value.trim()||'CCTV-Satpam',
      folder_id:$('gd-fid').value.trim(),
      client_id:$('gd-cid').value.trim(),
      client_secret:$('gd-csec').value.trim(),
      refresh_token:$('gd-rtok').value.trim(),
      delete_local_after_upload:!!($('gd-del-local')&&$('gd-del-local').checked),
      quota_gb:Number(($('gd-quota-gb')&&$('gd-quota-gb').value)||100),
      quota_keep_pct:Number(($('gd-keep-pct')&&$('gd-keep-pct').value)||85),
    };
    try{
      const r=await apiFetch('/api/backup/gdrive',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});
      if(r.ok){toast('Pengaturan Google Drive Cloud-First disimpan!');renderSettings()}
      else{const d=await r.json().catch(()=>({}));toast(d.detail||'Gagal menyimpan Google Drive',true)}
    }catch(e){if(e.message!=='auth')toast('Gagal menyimpan Google Drive',true)}
    $('gd-save').disabled=false;
  };
  $('gd-sync-now').onclick=async()=>{
    haptic(15);const b=$('gd-sync-now');b.disabled=true;b.textContent='Menyinkronkan...';
    try{
      const r=await apiFetch('/api/gdrive/sync-now',{method:'POST'});
      const d=await r.json();
      if(d.ok)toast(`Sync selesai: +${d.uploaded||0} ke Drive, -${d.deleted||0} lokal dihapus (${d.freed_mb||0} MB bebas)`);
      else toast(d.error||'Sync Google Drive gagal',true);
    }catch(e){if(e.message!=='auth')toast('Gagal menjalankan sync Drive',true)}
    b.disabled=false;b.textContent='Sync ke Drive Sekarang';
  };
  $('gd-cleanup').onclick=async()=>{
    haptic(15);const b=$('gd-cleanup');b.disabled=true;b.textContent='Membersihkan...';
    try{
      const r=await apiFetch('/api/gdrive/cleanup',{method:'POST'});
      const d=await r.json();
      if(d.ok)toast(`Pembersihan kuota selesai: ${d.deleted||0} file lama dihapus (${d.freed_mb||0} MB)`);
      else toast(d.error||'Pembersihan kuota gagal',true);
    }catch(e){if(e.message!=='auth')toast('Gagal membersihkan kuota Drive',true)}
    b.disabled=false;b.textContent='Bersihkan Kuota';
  };
  $('gd-load-files').onclick=async()=>{
    haptic(15);const b=$('gd-load-files');const box=$('gd-files-list');
    const folder=$('gd-gal-folder').value;
    b.disabled=true;b.textContent='Memuat...';box.innerHTML='<div class="hint">Mengambil daftar dari Google Drive...</div>';
    try{
      const r=await apiFetch('/api/gdrive/files?folder='+encodeURIComponent(folder)+'&limit=40');
      const d=await r.json();
      const files=(d&&d.files)||[];
      if(!d.ok){box.innerHTML=`<div class="hint">${esc(d.error||'Gagal memuat Google Drive')}</div>`;}
      else if(!files.length){box.innerHTML='<div class="hint">Belum ada file di folder ini pada Google Drive.</div>';}
      else{
        box.innerHTML=files.map(f=>`<div style="display:flex;align-items:center;justify-content:space-between;gap:8px;padding:7px 10px;border-radius:10px;background:rgba(255,255,255,.04);border:1px solid var(--line)">
          <div style="min-width:0;flex:1">
            <div style="font-size:12.5px;font-weight:700;white-space:nowrap;overflow:hidden;text-overflow:ellipsis">${esc(f.name)}</div>
            <div style="font-size:11px;color:var(--mut)">${f.size_mb} MB · ${esc((f.created_time||'').replace('T',' ').slice(0,16))}</div>
          </div>
          <div style="display:flex;gap:6px">
            ${(f.mime_type||'').startsWith('video/')?`<button class="mini pri" type="button" data-gdplay="${esc(f.id)}" data-gdname="${esc(f.name)}">Putar</button>`:''}
            ${f.web_url?`<a class="mini" href="${esc(f.web_url)}" target="_blank" rel="noopener">Drive</a>`:''}
          </div>
        </div>`).join('');
        box.querySelectorAll('[data-gdplay]').forEach(btn=>{
          btn.onclick=()=>{
            const fid=btn.getAttribute('data-gdplay');
            const nm=btn.getAttribute('data-gdname')||'';
            const wrap=$('gd-player-wrap');const vid=$('gd-video');
            wrap.style.display='block';
            $('gd-video-title').textContent='Memutar langsung dari Google Drive: '+nm;
            vid.src=mediaUrl('/api/gdrive/stream/'+encodeURIComponent(fid));
            vid.play().catch(()=>{});
          };
        });
      }
    }catch(e){if(e.message!=='auth')box.innerHTML='<div class="hint">Gagal menghubungi server Google Drive.</div>'}
    b.disabled=false;b.textContent='Muat dari Google Drive';
  };
  $('gd-test').onclick=async()=>{
    haptic(15);const b=$('gd-test');b.disabled=true;b.textContent='Menguji...';
    try{
      const r=await apiFetch('/api/backup/gdrive/test',{method:'POST'});
      const d=await r.json();
      toast(d.message||(d.ok?'Upload tes Google One berhasil!':'Upload tes Google One gagal'),!d.ok);
    }catch(e){if(e.message!=='auth')toast('Gagal menguji upload Google One',true)}
    b.disabled=false;b.textContent='Tes Upload';
  };

  // Wire AI Vision & DeepSeek/Gemini API Key Revision
  $('ai-save').onclick=async()=>{
    haptic(15);const b=$('ai-save');b.disabled=true;
    const payload={
      ai_provider:$('ai-prov').value,
      deepseek_api_key:$('ai-ds-key').value.trim(),
      deepseek_api_key_2:($('ai-ds-key2')&&$('ai-ds-key2').value.trim())||'',
      deepseek_base_url:$('ai-ds-url').value.trim(),
      deepseek_model:$('ai-ds-model').value.trim(),
      gemini_api_key:$('ai-gem-key').value.trim(),
      gemini_model:$('ai-gem-model').value.trim(),
    };
    try{
      const r=await apiFetch('/api/ai/config',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});
      if(r.ok){toast('Konfigurasi & API Key AI disimpan!');renderSettings()}
      else{const d=await r.json().catch(()=>({}));toast(d.detail||'Gagal menyimpan AI',true)}
    }catch(e){if(e.message!=='auth')toast('Gagal menyimpan AI',true)}
    b.disabled=false;
  };
  $('ai-test').onclick=async()=>{
    haptic(15);const b=$('ai-test');const out=$('ai-test-out');
    b.disabled=true;b.textContent='Menguji AI...';out.textContent='Menguji koneksi DeepSeek & Gemini...';
    try{
      const r=await apiFetch('/api/ai/test',{method:'POST'});
      const d=await r.json();
      const ds=d.deepseek||{};const gm=d.gemini||{};
      out.innerHTML=`<b>Gemini:</b> ${esc(gm.message||'-')}<br><b>DeepSeek:</b> ${esc(ds.message||'-')}`;
      toast((gm.ok||ds.ok)?'Tes koneksi AI selesai!':'Kedua provider AI belum merespons',!(gm.ok||ds.ok));
    }catch(e){if(e.message!=='auth'){out.textContent='Gagal menguji koneksi AI.';toast('Gagal menguji AI',true)}}
    b.disabled=false;b.textContent='Tes Koneksi AI';
  };

  // Wire Enterprise NOC Metrics, AI Self-Healing Wi-Fi Hunter & Audit Trail
  if($('aud-csv'))$('aud-csv').href=mediaUrl('/api/audit/export.csv');
  apiFetch('/api/camera/healer').then(r=>r.json()).then(h=>{
    const el=$('heal-status-txt');
    if(!el||!h)return;
    const diag=h.deepseek_diagnosis?` · DeepSeek: ${h.deepseek_diagnosis}`:'';
    el.textContent=`Status: ${h.status||'idle'} · Percobaan: ${h.attempts||0} · Dipulihkan: ${h.recovered_count||0} · Perangkat Wi-Fi: ${h.wifi_neighbors||0}${diag}`;
  }).catch(()=>{});
  if($('btn-heal-now'))$('btn-heal-now').onclick=async()=>{
    haptic(15);const b=$('btn-heal-now');const el=$('heal-status-txt');
    b.disabled=true;b.textContent='Memindai Wi-Fi & Berkonsultasi DeepSeek AI...';
    if(el)el.textContent='Sedang memindai jaringan Wi-Fi (ARP + LAN /24) dan meminta analisis DeepSeek AI...';
    try{
      const r=await apiFetch('/api/camera/heal-now',{method:'POST'});
      const d=await r.json();
      const steps=(d.action_steps||[]).length?' | Saran: '+d.action_steps.join('; '):'';
      if(el)el.textContent=(d.message||'Selesai')+steps;
      toast(d.message||(d.ok?'Kamera berhasil dipulihkan!':'Kamera belum merespons — lihat saran DeepSeek AI'),!d.ok);
    }catch(e){if(e.message!=='auth')toast('Gagal menjalankan pemulihan kamera',true)}
    b.disabled=false;b.textContent='Cari & Pulihkan Kamera Sekarang (Wi-Fi + DeepSeek AI)';
  };
  apiFetch('/api/system/metrics').then(r=>r.json()).then(m=>{
    const box=$('noc-metrics-box');
    if(!box||!m||!m.ok)return;
    const gd=m.gdrive||{};const r2=m.r2||{};
    box.innerHTML=`<i class="sdot ok"></i><span><b>v${esc(m.version||'8.0')}</b> · Uptime: <b>${esc(m.uptime_human||'-')}</b> · Kamera: <b>${m.cameras_enabled||0}/${m.cameras_total||0}</b> · Disk Bebas: <b>${m.disk_free_gb||0} GB</b> · Drive: <b>${gd.configured?esc(gd.mode):'Off'}</b> · R2: <b>${r2.configured?'Aktif':'Off'}</b></span>`;
  }).catch(()=>{});
  if($('aud-load'))$('aud-load').onclick=async()=>{
    haptic(15);const b=$('aud-load');const box=$('aud-list');
    b.disabled=true;b.textContent='Memuat...';
    try{
      const r=await apiFetch('/api/audit/logs?limit=50');
      const d=await r.json();
      const logs=(d&&d.logs)||[];
      if(!logs.length)box.innerHTML='<div class="hint">Belum ada catatan audit keamanan.</div>';
      else box.innerHTML=logs.map(l=>`<div style="padding:7px 10px;border-radius:10px;background:rgba(255,255,255,.04);border:1px solid var(--line);font-size:12px">
        <div style="display:flex;justify-content:space-between;gap:8px"><b>${esc(l.action)}</b><span style="color:var(--mut)">${esc(l.ts)}</span></div>
        <div style="color:var(--mut);margin-top:2px">${esc(l.actor)} (${esc(l.role)}) — ${esc(l.detail||'-')}</div>
      </div>`).join('');
    }catch(e){if(e.message!=='auth')box.innerHTML='<div class="hint">Gagal memuat log audit.</div>'}
    b.disabled=false;b.textContent='Muat Log Audit Keamanan';
  };

  // Wire Cloudflare R2 Backup
  $('r2-save').onclick=async()=>{
    haptic(15);$('r2-save').disabled=true;
    const payload={
      mode:$('r2-mode').value,endpoint:$('r2-ep').value.trim(),bucket:$('r2-bkt').value.trim(),
      access_key_id:$('r2-ak').value.trim(),secret_access_key:$('r2-sk').value.trim(),public_url:$('r2-pub').value.trim(),
    };
    try{
      const r=await apiFetch('/api/backup/r2',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});
      if(r.ok){toast('Pengaturan Backup Cloudflare R2 disimpan!');renderSettings()}
      else toast('Gagal menyimpan R2',true);
    }catch(e){if(e.message!=='auth')toast('Gagal menyimpan R2',true)}
    $('r2-save').disabled=false;
  };
  $('r2-test').onclick=async()=>{
    haptic(15);const b=$('r2-test');b.disabled=true;b.textContent='Menguji...';
    try{
      const r=await apiFetch('/api/backup/r2/test',{method:'POST'});
      const d=await r.json();
      toast(d.message||(d.ok?'Koneksi R2 sukses!':'Koneksi R2 gagal'),!d.ok);
    }catch(e){if(e.message!=='auth')toast('Gagal menguji koneksi R2',true)}
    b.disabled=false;b.textContent='Tes Koneksi R2';
  };

  // Wire Multi-Account Roles & 1-Click Viewer Creator
  $('rl-save').onclick=async()=>{
    haptic(15);$('rl-save').disabled=true;
    try{
      const r=await apiFetch('/api/users/roles',{method:'POST',headers:{'Content-Type':'application/json'},
        body:JSON.stringify({admin_emails:$('rl-adm').value.trim(),viewer_emails:$('rl-view').value.trim()})});
      if(r.ok){toast('Daftar hak akses Admin & View-Only disimpan!');renderSettings()}
      else toast('Gagal menyimpan hak akses',true);
    }catch(e){if(e.message!=='auth')toast('Gagal menyimpan hak akses',true)}
    $('rl-save').disabled=false;
  };
  $('vw-create').onclick=async()=>{
    const em=$('vw-email').value.trim(),pw=$('vw-pass').value.trim();
    if(!em||pw.length<6){toast('Masukkan email valid & password minimal 6 karakter',true);return}
    haptic(18);const b=$('vw-create');b.disabled=true;b.textContent='Membuat Akun...';
    try{
      const r=await apiFetch('/api/users/create-viewer',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({email:em,password:pw})});
      const d=await r.json();
      if(r.ok&&d.ok){
        toast(`Akun View-Only '${em}' siap dipakai! (Menu Atur otomatis dikunci untuk akun ini)`);
        renderSettings();
      }else toast(d.detail||'Gagal membuat akun View-Only',true);
    }catch(e){if(e.message!=='auth')toast('Gagal membuat akun View-Only',true)}
    b.disabled=false;b.textContent='+ Buat Akun View-Only Sekarang';
  };

  // Wire Third-Party Integrations save & test
  $('save-int').onclick=async()=>{
    haptic(15);const b=$('save-int');b.disabled=true;
    try{
      const payload={
        telegram_token:$('s-tgt').value.trim(),
        telegram_chat_id:$('s-tgc').value.trim(),
        discord_webhook_url:$('i-disc').value.trim(),
        ntfy_topic:$('i-ntfy').value.trim(),
        ntfy_server:$('i-ntfys').value.trim()||'https://ntfy.sh',
        fonnte_token:$('i-wat').value.trim(),
        wa_target:$('i-wan').value.trim(),
        custom_webhook_url:$('i-whu').value.trim(),
        webhook_secret:$('i-whs').value.trim(),
      };
      const r=await apiFetch('/api/integrations',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});
      if(r.ok){toast('Integrasi pihak ketiga disimpan!');renderSettings()}
      else toast('Gagal menyimpan integrasi',true);
    }catch(e){if(e.message!=='auth')toast('Gagal menyimpan integrasi',true)}
    b.disabled=false;
  };
  document.querySelectorAll('[data-testch]').forEach(btn=>btn.onclick=async()=>{
    haptic(15);const ch=btn.dataset.testch;btn.disabled=true;btn.textContent='...';
    try{
      const r=await apiFetch('/api/integrations/test',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({channel:ch})});
      const d=await r.json();
      toast(d.message||(d.ok?'Tes berhasil!':'Tes gagal.'),!d.ok);
    }catch(e){if(e.message!=='auth')toast('Gagal menghubungi server untuk tes',true)}
    btn.disabled=false;btn.textContent='Tes';
  });

  // Wire Camera Scan & Config
  $('btn-scan').onclick=async()=>{
    const b=$('btn-scan'),sl=$('scan-list');
    b.disabled=true;b.textContent='Memindai Wi-Fi rumah...';
    sl.innerHTML='<div class="skel" style="height:58px"></div>';
    try{
      const r=await apiFetch('/api/camera/scan',{method:'POST'});
      const d=await r.json();
      if(!r.ok){toast(d.detail||'Gagal memindai kamera',true);sl.innerHTML='';b.disabled=false;b.innerHTML=ICO.wifi+' Pindai Kamera di Wi-Fi';return}
      const cams=d.cameras||[];
      if(!cams.length){
        sl.innerHTML='<div class="diag-box bad">Tidak ditemukan perangkat RTSP (port 554) di Wi-Fi rumah. Cek listrik &amp; Wi-Fi kamera.</div>';
      }else{
        sl.innerHTML=cams.map(c=>`
          <div class="scan-item" data-ip="${esc(c.ip)}" data-port="${c.port}" data-path="${esc(c.path)}">
            <div><b>${esc(c.ip)}:${c.port}${esc(c.path)}</b><span>${c.is_current?'IP saat ini':'Kamera ditemukan di Wi-Fi'}${c.auth_failed?' · Password ditolak':''}</span></div>
            <span class="pill-sm ${c.verified?'ok':'warn'}">${c.verified?'Terverifikasi':'Pilih'}</span>
          </div>`).join('');
        sl.querySelectorAll('.scan-item').forEach(el=>el.onclick=()=>{
          haptic(15);
          $('cam-host').value=el.dataset.ip;
          $('cam-port').value=el.dataset.port;
          $('cam-path').value=el.dataset.path;
          $('cam-full').value='';
          toast(`IP ${el.dataset.ip} dipilih — klik "Simpan & Sambungkan Kamera"`);
        });
      }
    }catch(e){if(e.message!=='auth'){sl.innerHTML='';toast('Gagal memindai jaringan rumah',true)}}
    b.disabled=false;b.innerHTML=ICO.wifi+' Pindai Kamera di Wi-Fi';
  };

  const sendCamCfg=async(testOnly)=>{
    const payload={
      rtsp_url:$('cam-full').value.trim(),
      host:$('cam-host').value.trim(),
      port:+$('cam-port').value||554,
      path:$('cam-path').value.trim()||'/h264_stream',
      transport:$('cam-tr').value||'auto',
      test_only:testOnly,
    };
    const btn=testOnly?$('btn-cam-test'):$('btn-cam-save');
    btn.disabled=true;
    try{
      const r=await apiFetch('/api/camera/config',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});
      const d=await r.json();
      if(!r.ok){toast(d.detail||'Gagal mengatur kamera',true)}
      else if(testOnly){
        const ok=d.ok;
        toast(ok?'Kamera merespons & siap dipakai!':(d.probe&&d.probe.error)||'Kamera belum merespons',!ok);
      }else{
        toast(d.message||'Pengaturan kamera disimpan!',!d.verified);
        const box=$('cam-diag-box');
        if(box){box.className='diag-box '+(d.verified?'ok':'bad');box.querySelector('span').textContent=d.message||''}
        setTimeout(loadStatus,2500);
      }
    }catch(e){if(e.message!=='auth')toast('Gagal menghubungi server rumah',true)}
    btn.disabled=false;
  };
  $('btn-cam-test').onclick=()=>sendCamCfg(true);
  $('btn-cam-save').onclick=()=>sendCamCfg(false);

  // Wire ROI Canvas
  let mode='roi',drawing=false,sx=0,sy=0;
  const cv=$('roi-cv'),ctx=cv.getContext('2d');
  const setMode=m=>{mode=m;['roi','danger','height'].forEach(k=>$('mode-'+k).classList.toggle('on',k===m))};
  $('mode-roi').onclick=()=>setMode('roi');$('mode-danger').onclick=()=>setMode('danger');$('mode-height').onclick=()=>setMode('height');

  function drawAll(){
    if(!$('roi-cv'))return;
    const r=cv.getBoundingClientRect();if(r.width===0||r.height===0)return;
    cv.width=r.width;cv.height=r.height;ctx.clearRect(0,0,cv.width,cv.height);
    if(curCfg.roi){
      const [x1,y1,x2,y2]=curCfg.roi;
      ctx.strokeStyle='#3b82f6';ctx.lineWidth=2;ctx.setLineDash([6,4]);
      ctx.strokeRect(x1*cv.width,y1*cv.height,(x2-x1)*cv.width,(y2-y1)*cv.height);ctx.setLineDash([]);
    }
    if(curCfg.danger_roi){
      const [x1,y1,x2,y2]=curCfg.danger_roi;
      ctx.fillStyle='rgba(239,68,68,0.22)';ctx.strokeStyle='#ef4444';ctx.lineWidth=2;
      ctx.fillRect(x1*cv.width,y1*cv.height,(x2-x1)*cv.width,(y2-y1)*cv.height);
      ctx.strokeRect(x1*cv.width,y1*cv.height,(x2-x1)*cv.width,(y2-y1)*cv.height);
    }
    if(curCfg.height_ref){
      const [x1,y1,x2,y2,cm]=curCfg.height_ref;
      ctx.strokeStyle='#10b981';ctx.lineWidth=3;
      ctx.beginPath();ctx.moveTo(x1*cv.width,y1*cv.height);ctx.lineTo(x1*cv.width,y2*cv.height);ctx.stroke();
      ctx.fillStyle='#10b981';ctx.font='bold 12px system-ui';
      ctx.fillText(cm+' cm',x1*cv.width+6,((y1+y2)/2)*cv.height);
    }
  }
  const normPt=e=>{const r=cv.getBoundingClientRect();return [Math.max(0,Math.min(1,(e.clientX-r.left)/r.width)),Math.max(0,Math.min(1,(e.clientY-r.top)/r.height))]};
  cv.onpointerdown=e=>{drawing=true;cv.setPointerCapture(e.pointerId);[sx,sy]=normPt(e)};
  cv.onpointermove=e=>{
    if(!drawing)return;const [cx,cy]=normPt(e);
    if(mode==='roi')curCfg.roi=[Math.min(sx,cx),Math.min(sy,cy),Math.max(sx,cx),Math.max(sy,cy)];
    else if(mode==='danger')curCfg.danger_roi=[Math.min(sx,cx),Math.min(sy,cy),Math.max(sx,cx),Math.max(sy,cy)];
    else curCfg.height_ref=[sx,sy,sx,cy,+$('ref-cm').value||200];
    drawAll();
  };
  cv.onpointerup=()=>{
    drawing=false;
    if(mode==='roi'&&curCfg.roi&&(curCfg.roi[2]-curCfg.roi[0]<0.03||curCfg.roi[3]-curCfg.roi[1]<0.03))curCfg.roi=[0,0,1,1];
    if(mode==='danger'&&curCfg.danger_roi&&(curCfg.danger_roi[2]-curCfg.danger_roi[0]<0.02||curCfg.danger_roi[3]-curCfg.danger_roi[1]<0.02))curCfg.danger_roi=null;
    if(mode==='height'&&curCfg.height_ref&&Math.abs(curCfg.height_ref[3]-curCfg.height_ref[1])<0.02)curCfg.height_ref=null;
    drawAll();
  };
  $('clr-danger').onclick=()=>{curCfg.danger_roi=null;drawAll()};
  $('clr-height').onclick=()=>{curCfg.height_ref=null;drawAll()};
  $('ref-cm').onchange=()=>{if(curCfg.height_ref){curCfg.height_ref[4]=+$('ref-cm').value||200;drawAll()}};
  $('roi-img').onload=drawAll;window.addEventListener('resize',drawAll);setTimeout(drawAll,150);

  $('save-set').onclick=async()=>{
    haptic(15);
    const cls=[];if($('c-person').checked)cls.push('person');if($('c-vehicle').checked)cls.push('vehicle');if($('c-animal').checked)cls.push('animal');
    if(!cls.length){toast('Pilih minimal 1 objek deteksi',true);return}
    const gem=$('s-gem').value;
    const payload={
      detect_classes:cls,roi:curCfg.roi||[0,0,1,1],danger_roi:curCfg.danger_roi,height_ref:curCfg.height_ref,
      suspicious_start:$('s-start').value||'22:00',suspicious_end:$('s-end').value||'05:00',
      loiter_seconds:+$('s-loiter').value||20,instant_alarm:$('s-instant').checked,
      gemini_model:gem==='off'?'':gem,retention_days:+$('s-ret').value||7,min_free_gb:+$('s-free').value||5,
      telegram_token:$('s-tgt').value.trim(),telegram_chat_id:$('s-tgc').value.trim(),
      face_whitelist_enabled:$('face-en').checked,
      plate_ai_enabled:$('s-plate-ai').checked,
    };
    const r=await apiFetch('/api/settings',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});
    if(r.ok){toast('Pengaturan disimpan & langsung aktif!');loadStatus()}else toast('Gagal menyimpan pengaturan',true);
  };
}

/* ---------- ASISTEN AI SATPAM DRAWER ---------- */
function appendAiMsg(role,text,prov=''){
  const log=$('ai-log');
  const d=document.createElement('div');
  d.className='amsg '+role;
  d.textContent=text;
  if(prov){const sp=document.createElement('span');sp.className='aprov';sp.textContent=prov;d.appendChild(sp)}
  log.appendChild(d);log.scrollTop=log.scrollHeight;
  return d;
}
async function askAi(question,days=7){
  const q=(question||'').trim();if(!q)return;
  appendAiMsg('u',q);
  const wait=appendAiMsg('a','Sedang memeriksa data CCTV & menyusun jawaban...');
  const sendBtn=$('ai-send');sendBtn.disabled=true;
  try{
    const r=await apiFetch('/api/ai/ask',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({question:q,days})});
    const d=await r.json();
    wait.remove();
    if(!r.ok)appendAiMsg('a',d.detail||'Gagal menghubungi Asisten AI.');
    else appendAiMsg('a',d.answer||'Tidak ada jawaban.',d.provider||'');
  }catch(e){
    wait.remove();
    if(e.message!=='auth')appendAiMsg('a','Gagal menghubungi server AI. Pastikan koneksi internet & laptop rumah aktif.');
  }
  sendBtn.disabled=false;
}
function openAiDrawer(autoPrompt='',days=7){
  $('ai-modal').classList.add('open');
  if(autoPrompt)askAi(autoPrompt,days);
}
const closeAi=()=>$('ai-modal').classList.remove('open');
$('ai-open-btn').onclick=()=>{haptic(12);openAiDrawer()};
$('ai-close').onclick=closeAi;
$('ai-modal').onclick=e=>{if(e.target===$('ai-modal'))closeAi()};
document.querySelectorAll('[data-aip]').forEach(b=>b.onclick=()=>{haptic(10);askAi(b.dataset.aip,anDays)});
$('ai-form').onsubmit=e=>{
  e.preventDefault();
  const v=$('ai-in').value.trim();if(!v)return;
  $('ai-in').value='';askAi(v,anDays);
};

/* ---------- LIGHTBOX, FILTER BADGE & DELETE ---------- */
function askDelete(item){
  if(userRole==='viewer'){toast('Akses khusus Admin',true);return}
  pendingDel=item;$('cm-name').textContent=item.label||item.name;$('cm').classList.add('open');
}
$('cm-cancel').onclick=()=>{$('cm').classList.remove('open');pendingDel=null};
$('cm').onclick=e=>{if(e.target===$('cm'))$('cm-cancel').click()};
$('cm-ok').onclick=async()=>{
  if(!pendingDel)return;const b=$('cm-ok');b.disabled=true;
  try{
    const url=pendingDel.uid?`/api/events/${encodeURIComponent(pendingDel.uid)}`:`/api/files/${pendingDel.kind}/${encodeURIComponent(pendingDel.name)}`;
    const r=await apiFetch(url,{method:'DELETE'});
    if(!r.ok){let msg='Gagal menghapus.';try{msg=(await r.json()).detail||msg}catch{}toast(msg,true);b.disabled=false;return}
    $('cm').classList.remove('open');$('lb').classList.remove('open');$('lbv').pause();pendingDel=null;
    toast('Berhasil dihapus');loadStatus();if(tab==='events'||tab==='galeri')loadList(false);
  }catch(e){if(e.message!=='auth')toast('Gagal menghubungi server',true)}
  b.disabled=false;
};

const lbZoom=attachZoom($('lb-zstage'),$('lbi'),$('lb-zreset'));
$('v').onclick=e=>{
  const fq=e.target.closest('[data-filterq]');
  if(fq){
    haptic(10);evQuery=fq.dataset.filterq;evSus=false;evCat='';
    if(tab!=='events')window.openTab('events');
    else{if($('q'))$('q').value=evQuery;loadList(false)}
    toast('Menyaring: '+evQuery);return;
  }
  const sh=e.target.closest('[data-share-t]');
  if(sh){
    shareContent(sh.dataset.shareT,sh.dataset.shareB,sh.dataset.shareU||'');
    return;
  }
  const t=e.target.closest('[data-lb],[data-vid],[data-del-ev],[data-del]');
  if(!t)return;
  const aiNote=t.dataset.ai||'';
  const lb=t.dataset.lb;
  if(lb){
    lbItem={url:lb,name:t.dataset.name,uid:t.dataset.ev||'',cap:t.dataset.cap||'',ai:aiNote,isPhoto:true};
    lbZoom.reset();
    $('lbv').pause();$('lbv').style.display='none';$('lbi').style.display='block';$('lbi').src=lb;
    $('lb-ai').textContent=aiNote;$('lb-ai').classList.toggle('show',!!aiNote);
    $('lb-cap').textContent=t.dataset.cap;$('lb-dl').href=lb+(lb.includes('?')?'&dl=1':'?dl=1');$('lb-dl').download=lbItem.name;
    $('lb-gal').style.display=(window.AndroidBridge&&AndroidBridge.saveImageToGallery)?'':'none';
    $('lb-del').style.display=userRole==='viewer'?'none':'';$('lb').classList.add('open');return;
  }
  const vid=t.dataset.vid;
  if(vid){
    lbItem={url:vid,name:t.dataset.name,cap:t.dataset.cap||'',ai:aiNote,isPhoto:false};
    lbZoom.reset();
    $('lbi').style.display='none';$('lbv').style.display='block';$('lbv').src=vid;
    $('lb-ai').textContent=aiNote;$('lb-ai').classList.toggle('show',!!aiNote);
    $('lb-cap').textContent=t.dataset.cap;$('lb-dl').href=vid+(vid.includes('?')?'&dl=1':'?dl=1');$('lb-dl').download=lbItem.name;
    $('lb-gal').style.display='none';
    $('lb-del').style.display='none';$('lb').classList.add('open');return;
  }
  const delEv=t.dataset.delEv;if(delEv){askDelete({uid:delEv,label:'Kejadian '+delEv});return}
  const delName=t.dataset.del;if(delName)askDelete({kind:galKind,name:delName});
};
const closeLb=()=>{lbZoom.reset();$('lb').classList.remove('open');$('lbv').pause();$('lbv').removeAttribute('src')};
$('lb-close').onclick=closeLb;$('lb').onclick=e=>{if(e.target===$('lb'))closeLb()};
$('lb-share').onclick=()=>{if(lbItem)shareContent('CCTV Satpam · '+(lbItem.cap||'Bukti'),lbItem.ai||lbItem.cap||'Bukti kamera CCTV Satpam',lbItem.isPhoto?lbItem.url:'')};
$('lb-gal').onclick=()=>{if(lbItem&&lbItem.isPhoto)saveToGallery(lbItem.url,lbItem.name)};
$('lb-del').onclick=()=>{if(lbItem)askDelete(lbItem.uid?{uid:lbItem.uid,label:lbItem.name}:{kind:galKind,name:lbItem.name})};
document.onkeydown=e=>{if(e.key==='Escape'){closeAi();closeLb();$('cm-cancel').click()}};

/* ---------- NAVIGATION, PiP, PULL-TO-REFRESH & ANDROID SHORTCUTS ---------- */
function show(){
  clearTimeout(liveTimer);
  stopRtc();
  if(window.AndroidBridge&&AndroidBridge.setLiveActive){
    try{AndroidBridge.setLiveActive(tab==='live')}catch{}
  }
  if(tab==='events')$('ev-badge').classList.remove('show');
  if(tab==='live')renderLive();
  else if(tab==='events'||tab==='galeri')renderListShell();
  else if(tab==='analytics')renderAnalytics();
  else if(tab==='settings')renderSettings();
  window.scrollTo({top:0,behavior:'instant'});
}
window.openTab=function(k){
  if(k==='ai'){openAiDrawer();return}
  if(k==='plates'){anSub='plates';k='analytics'}
  if(k==='settings'&&userRole==='viewer'){toast('Menu Atur khusus Admin (Mode View-Only aktif)',true);return}
  const btn=document.querySelector(`.nav-tabs button[data-k="${k}"]`);
  if(!btn)return;
  document.querySelectorAll('.nav-tabs button').forEach(x=>x.classList.remove('on'));
  btn.classList.add('on');tab=k;show();
};
window.onNativePiP=function(inPiP){
  document.body.classList.toggle('pip-mode',!!inPiP);
};
window.handleBack=function(){
  if($('ai-modal').classList.contains('open')){closeAi();return true}
  if($('cm').classList.contains('open')){$('cm-cancel').click();return true}
  if($('lb').classList.contains('open')){closeLb();return true}
  if(document.fullscreenElement){document.exitFullscreen();return true}
  if(tab!=='live'){window.openTab('live');return true}
  return false;
};
document.querySelectorAll('.nav-tabs button').forEach(b=>b.onclick=()=>{
  haptic(10);window.openTab(b.dataset.k);
});

// Pull-to-refresh ringan untuk layar HP
(function(){
  let py0=0,pulling=false,ready=false;
  const pill=$('ptr-pill');
  window.addEventListener('touchstart',e=>{
    if(e.touches.length===1&&window.scrollY<=2&&!document.querySelector('.modal.open')&&!e.target.closest('.zoom-stage,.roi-wrap,.tl-track')){
      py0=e.touches[0].clientY;pulling=true;ready=false;
    }
  },{passive:true});
  window.addEventListener('touchmove',e=>{
    if(!pulling||e.touches.length!==1)return;
    const dy=e.touches[0].clientY-py0;
    if(dy>42){
      ready=dy>88;
      pill.textContent=ready?'Lepaskan untuk menyegarkan':'Tarik ke bawah untuk segarkan';
      pill.classList.add('show');
    }else if(dy<10){pill.classList.remove('show');ready=false}
  },{passive:true});
  window.addEventListener('touchend',()=>{
    if(pulling&&ready){
      haptic(18);pill.textContent='Menyegarkan...';
      loadStatus();show();
      setTimeout(()=>pill.classList.remove('show'),550);
    }else pill.classList.remove('show');
    pulling=false;ready=false;
  },{passive:true});
})();

// Cek otomatis jika user memakai APK versi lama (< v6.0 Standalone)
if($('upd-dismiss'))$('upd-dismiss').onclick=()=>{$('upd-banner').classList.remove('show');sessionStorage.setItem('cctv_upd_hide','1')};
(function(){
  if(!isApk||sessionStorage.getItem('cctv_upd_hide')==='1')return;
  let curCode=4;
  try{if(window.AndroidBridge&&AndroidBridge.getAppVersionCode)curCode=+AndroidBridge.getAppVersionCode()||4}catch{}
  fetch(apiUrl('/api/app-version')).then(r=>r.json()).then(v=>{
    if(v&&v.version_code&&curCode<v.version_code){
      $('upd-txt').innerHTML=`Pembaruan Aplikasi Android <b>v${esc(v.version)} Standalone</b> tersedia (Buka instan offline, Patroli Putar PTZ 21:00–05:00 &amp; Mode View-Only)!`;
      $('upd-dl').href=apiUrl(v.download_url||'/CCTV-Satpam.apk');
      $('upd-banner').classList.add('show');
    }
  }).catch(()=>{});
})();

applyRoleLocks();
loadStatus();setInterval(loadStatus,10000);show();
</script></body></html>"""
