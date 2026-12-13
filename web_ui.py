"""Template HTML, CSS, JS, dan aset PWA (termasuk Service Worker) untuk login dan dashboard CCTV Satpam."""

ICON_SVG = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 128 128">
<defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#3b82f6"/><stop offset="1" stop-color="#6366f1"/></linearGradient></defs>
<rect width="128" height="128" rx="28" fill="url(#g)"/>
<path d="M26 48a10 10 0 0 1 10-10h12l8-11h16l8 11h12a10 10 0 0 1 10 10v40a10 10 0 0 1-10 10H36a10 10 0 0 1-10-10z" fill="none" stroke="#fff" stroke-width="7"/>
<circle cx="64" cy="67" r="16" fill="none" stroke="#fff" stroke-width="7"/>
<circle cx="90" cy="52" r="4" fill="#10b981"/>
</svg>"""

SW_JS = r"""const CACHE='cctv-satpam-v2';
const ASSETS=['/manifest.webmanifest','/icon.svg','/login'];
self.addEventListener('install',e=>{
  e.waitUntil(caches.open(CACHE).then(c=>c.addAll(ASSETS)).then(()=>self.skipWaiting()));
});
self.addEventListener('activate',e=>{
  e.waitUntil(caches.keys().then(ks=>Promise.all(ks.filter(k=>k!==CACHE).map(k=>caches.delete(k)))).then(()=>self.clients.claim()));
});
self.addEventListener('fetch',e=>{
  const u=new URL(e.request.url);
  if(e.request.method!=='GET'||u.pathname.startsWith('/api/')||u.pathname==='/live.jpg'||u.pathname.startsWith('/files/')||u.pathname.startsWith('/thumb/'))return;
  e.respondWith(fetch(e.request).then(r=>{
    if(r.ok&&u.origin===location.origin){const cl=r.clone();caches.open(CACHE).then(c=>c.put(e.request,cl));}
    return r;
  }).catch(()=>caches.match(e.request)));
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
<meta name="theme-color" content="#0b0e14">
<link rel="manifest" href="/manifest.webmanifest">
<link rel="icon" href="/icon.svg" type="image/svg+xml">
<title>Masuk - CCTV Satpam</title>
<style>
:root{--bg:#0b0e14;--card:#131822;--surf:#1a2230;--line:#252f42;--tx:#eef2f9;--mut:#8e9cb2;--ac:#3b82f6;--bad:#ef4444;--ok:#10b981}
@media(prefers-color-scheme:light){:root{--bg:#f2f5f9;--card:#fff;--surf:#f8fafc;--line:#e2e8f0;--tx:#0f172a;--mut:#647085}}
*{box-sizing:border-box}
body{margin:0;min-height:100vh;display:grid;place-items:center;padding:16px;font-family:system-ui,-apple-system,Segoe UI,sans-serif;background:var(--bg);color:var(--tx)}
.box{width:100%;max-width:400px;background:var(--card);border:1px solid var(--line);border-radius:18px;padding:24px;box-shadow:0 16px 40px #0004}
.head{display:flex;align-items:center;gap:12px;margin-bottom:18px}
.logo{width:42px;height:42px;border-radius:12px;background:linear-gradient(135deg,var(--ac),#6366f1);display:grid;place-items:center;color:#fff}
h1{margin:0;font-size:20px}p{margin:4px 0 0;font-size:13px;color:var(--mut)}
label{display:block;font-size:12px;font-weight:600;color:var(--mut);margin:12px 0 5px}
input{width:100%;padding:11px 12px;border-radius:10px;border:1px solid var(--line);background:var(--surf);color:var(--tx);font:inherit}
button{width:100%;margin-top:18px;padding:11px;border:0;border-radius:10px;background:var(--ac);color:#fff;font:inherit;font-weight:700;cursor:pointer}
button:disabled{opacity:.6;cursor:wait}
.msg{margin-top:12px;padding:10px 12px;border-radius:10px;font-size:13px;display:none}
.msg.bad{display:block;background:#ef444420;border:1px solid var(--bad);color:var(--bad)}
.msg.ok{display:block;background:#10b98120;border:1px solid var(--ok);color:var(--ok)}
.apk-lnk{display:flex;align-items:center;justify-content:center;gap:6px;margin-top:14px;padding:10px;border-radius:10px;border:1px solid var(--line);background:var(--surf);color:var(--tx);text-decoration:none;font-size:13px;font-weight:600}
.apk-lnk:hover{border-color:var(--ac)}
body{background:radial-gradient(900px 500px at 15% -10%,#3b82f633,transparent 60%),radial-gradient(700px 500px at 100% 110%,#6366f133,transparent 60%),var(--bg);padding:max(16px,env(safe-area-inset-top)) 16px max(16px,env(safe-area-inset-bottom))}
.box{max-width:420px;padding:28px 24px;border-radius:24px;backdrop-filter:blur(14px);animation:rise .5s ease both}
@keyframes rise{from{opacity:0;transform:translateY(14px)}to{opacity:1;transform:none}}
.head{flex-direction:column;text-align:center;gap:12px;margin-bottom:22px}
.logo{width:68px;height:68px;border-radius:20px;box-shadow:0 10px 30px #3b82f655}
.logo svg{width:32px;height:32px}
h1{font-size:23px}
input{padding:14px 14px;font-size:16px;border-radius:12px}
input:focus{outline:2px solid color-mix(in srgb,var(--ac) 60%,transparent);border-color:var(--ac)}
button#btn{padding:14px;font-size:16px;border-radius:12px;background:linear-gradient(135deg,var(--ac),#6366f1);box-shadow:0 8px 22px #3b82f64d}
button#btn:active{transform:scale(.98)}
.pw{position:relative}.pw input{padding-right:48px}
.eye{position:absolute;right:4px;top:50%;transform:translateY(-50%);width:42px;height:42px;margin:0;padding:0;background:transparent;box-shadow:none;font-size:18px;color:var(--mut);border-radius:10px}
.apk-lnk{padding:13px;border-radius:12px}
</style></head><body><div class="box">
  <div class="head">
    <div class="logo"><svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M23 19a2 2 0 0 1-2 2H3a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h4l2-3h6l2 3h4a2 2 0 0 1 2 2z"/><circle cx="12" cy="13" r="4"/></svg></div>
    <div><h1 id="title">Masuk CCTV Satpam</h1><p id="sub">Memeriksa status autentikasi...</p></div>
  </div>
  <form id="f">
    <label id="lbl-user">Email</label>
    <input id="email" type="email" autocomplete="username" placeholder="nama@email.com" required>
    <label>Password</label>
    <div class="pw"><input id="pass" type="password" autocomplete="current-password" placeholder="Password" required><button type="button" class="eye" id="eye" aria-label="Lihat password">👁</button></div>
    <button id="btn" type="submit">Masuk</button>
  </form>
  <a class="apk-lnk" id="apk-login" href="/CCTV-Satpam.apk" download="CCTV-Satpam.apk">📲 Unduh Aplikasi Android (.apk)</a>
  <div class="msg" id="msg"></div>
</div>
<script>
if('serviceWorker' in navigator)navigator.serviceWorker.register('/sw.js').catch(()=>{});
const $=i=>document.getElementById(i);
if(navigator.userAgent.includes('CCTVSatpamAndroid'))$('apk-login').style.display='none';
$('eye').onclick=()=>{const p=$('pass');p.type=p.type==='password'?'text':'password'};
let mode='login',useSupa=true;
fetch('/api/auth/state').then(r=>r.json()).then(st=>{
  useSupa=!!st.supabase;
  if(!useSupa){
    $('lbl-user').textContent='Username';
    $('email').type='text';$('email').placeholder='admin';
    $('sub').textContent='Login lokal CCTV Satpam';
  }else if(st.needs_admin){
    mode='bootstrap';
    $('title').textContent='Buat Akun Admin Pertama';
    $('sub').textContent='Daftarkan email & password Anda sekali ini untuk mengunci akses CCTV di Supabase.';
    $('btn').textContent='Buat Akun & Masuk';
  }else{
    $('sub').textContent='Masuk dengan akun Supabase Anda';
  }
});
$('f').onsubmit=async e=>{
  e.preventDefault();const b=$('btn'),m=$('msg');
  b.disabled=true;m.className='msg';
  const ep=mode==='bootstrap'?'/api/auth/bootstrap':'/api/auth/login';
  try{
    const r=await fetch(ep,{method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({email:$('email').value,password:$('pass').value})});
    const d=await r.json();
    if(r.ok&&d.ok){location.href='/';return}
    m.className='msg bad';m.textContent=d.detail||'Gagal masuk.';
  }catch{m.className='msg bad';m.textContent='Gagal menghubungi server.'}
  b.disabled=false;
};
</script></body></html>"""

DASHBOARD_HTML = r"""<!doctype html><html lang="id"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="theme-color" content="#0b0e14">
<meta name="apple-mobile-web-app-capable" content="yes">
<link rel="manifest" href="/manifest.webmanifest">
<link rel="icon" href="/icon.svg" type="image/svg+xml">
<title>CCTV Satpam</title>
<style>
:root{
  --bg:#0b0e14;--card:#131822;--surf:#1a2230;--line:#252f42;--tx:#eef2f9;--mut:#8e9cb2;
  --ac:#3b82f6;--ok:#10b981;--warn:#f59e0b;--bad:#ef4444;--sh:0 10px 30px #0005;
}
[data-theme="light"]{
  --bg:#f2f5f9;--card:#ffffff;--surf:#f8fafc;--line:#e2e8f0;--tx:#0f172a;--mut:#64748b;
  --ac:#2563eb;--sh:0 8px 24px #0f172a12;
}
*{box-sizing:border-box}
body{margin:0;font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;background:var(--bg);color:var(--tx);line-height:1.45;-webkit-font-smoothing:antialiased}
button,input,select{font:inherit;color:inherit}
header{position:sticky;top:0;z-index:20;background:color-mix(in srgb,var(--card) 90%,transparent);backdrop-filter:blur(12px);border-bottom:1px solid var(--line)}
.in{max-width:1360px;margin:auto;padding:10px 16px}
.topbar{display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap}
.brand{display:flex;align-items:center;gap:10px}
.logo{width:34px;height:34px;border-radius:10px;background:linear-gradient(135deg,var(--ac),#6366f1);display:grid;place-items:center;color:#fff;flex-shrink:0}
.brand h1{font-size:17px;margin:0;font-weight:700}
.brand span{display:block;font-size:11px;color:var(--mut)}
.statuses{display:flex;flex-wrap:wrap;gap:6px;align-items:center}
.pill{display:inline-flex;align-items:center;gap:6px;padding:5px 10px;border-radius:999px;background:var(--surf);border:1px solid var(--line);font-size:12px;font-weight:500;color:var(--mut)}
.dot{width:8px;height:8px;border-radius:50%;background:var(--bad);flex-shrink:0}
.dot.on{background:var(--ok);box-shadow:0 0 0 3px #10b98126}
.icon-btn{height:34px;padding:0 10px;border-radius:10px;border:1px solid var(--line);background:var(--surf);display:inline-flex;align-items:center;gap:6px;cursor:pointer;font-size:12px;font-weight:600}
.icon-btn:hover{border-color:var(--ac)}
.icon-btn.armed{border-color:var(--bad);color:var(--bad);background:#ef444418}
.wrap{max-width:1360px;margin:auto;padding:16px}
.metrics{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:12px;margin-bottom:16px}
.metric{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:12px 14px;box-shadow:var(--sh)}
.metric .lbl{font-size:11px;text-transform:uppercase;letter-spacing:.4px;color:var(--mut);font-weight:600}
.metric .val{font-size:15px;font-weight:700;margin-top:4px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.metric .sub{font-size:12px;color:var(--mut);margin-top:3px}
.pbar{height:6px;border-radius:999px;background:var(--surf);border:1px solid var(--line);overflow:hidden;margin-top:7px}
.pbar i{display:block;height:100%;background:var(--ac);transition:width .4s ease}
.pbar i.warn{background:var(--warn)}.pbar i.bad{background:var(--bad)}
.banner{display:none;background:#f59e0b1a;border:1px solid var(--warn);color:var(--tx);border-radius:12px;padding:10px 14px;margin-bottom:14px;font-size:13px;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap}
.banner.show{display:flex}
.toolbar{display:flex;flex-wrap:wrap;gap:10px;align-items:center;justify-content:space-between;margin-bottom:16px}
.tabs{display:flex;flex-wrap:wrap;gap:4px;background:var(--card);padding:5px;border-radius:12px;border:1px solid var(--line)}
.tabs button{border:0;background:transparent;color:var(--mut);padding:8px 12px;border-radius:8px;font-size:13px;font-weight:600;cursor:pointer;transition:.15s}
.tabs button:hover{color:var(--tx);background:var(--surf)}
.tabs button.on{background:var(--ac);color:#fff}
.filters{display:none;flex-wrap:wrap;gap:8px;align-items:center}
.filters.show{display:flex}
.chip{border:1px solid var(--line);background:var(--card);color:var(--mut);padding:6px 11px;border-radius:999px;font-size:12px;font-weight:600;cursor:pointer;text-decoration:none;display:inline-flex;align-items:center;gap:4px}
.chip.on,.chip:hover{border-color:var(--ac);color:var(--tx)}
.chip.on{background:color-mix(in srgb,var(--ac) 16%,transparent);color:var(--ac)}
.chip.bad.on{background:#ef444424;border-color:var(--bad);color:var(--bad)}
input[type=date],.q-in{border:1px solid var(--line);background:var(--card);border-radius:10px;padding:6px 10px;font-size:13px}
.q-in{min-width:190px}
.count{font-size:12px;color:var(--mut)}
.live-card{background:var(--card);border:1px solid var(--line);border-radius:16px;overflow:hidden;box-shadow:var(--sh);max-width:1020px;margin:auto}
.live-box{position:relative;aspect-ratio:16/9;background:#05070b;display:grid;place-items:center}
.live-box img{width:100%;height:100%;object-fit:contain;display:block}
.live-badge{position:absolute;top:12px;left:12px;display:inline-flex;align-items:center;gap:6px;padding:5px 10px;border-radius:999px;background:#000a;backdrop-filter:blur(6px);color:#fff;font-size:12px;font-weight:700}
.live-badge i{width:8px;height:8px;border-radius:50%;background:var(--ok);animation:pulse 1.6s infinite}
.live-badge.paused i{background:var(--warn);animation:none}.live-badge.off i{background:var(--bad);animation:none}
@keyframes pulse{0%,100%{opacity:1}50%{opacity:.35}}
.live-msg{position:absolute;color:#cbd5e1;font-size:14px;text-align:center;padding:16px;display:none}
.live-foot{display:flex;flex-wrap:wrap;gap:10px;align-items:center;justify-content:space-between;padding:12px 16px;border-top:1px solid var(--line)}
.live-meta{font-size:13px;color:var(--mut)}
.actions{display:flex;flex-wrap:wrap;gap:8px}
.btn{border:1px solid var(--line);background:var(--surf);color:var(--tx);padding:7px 12px;border-radius:9px;font-size:13px;font-weight:600;cursor:pointer;display:inline-flex;align-items:center;gap:6px;text-decoration:none}
.btn:hover{border-color:var(--ac)}.btn.pri{background:var(--ac);border-color:var(--ac);color:#fff}
.btn.bad{color:var(--bad)}.btn.bad:hover{border-color:var(--bad);background:#ef444415}
#g{display:grid;grid-template-columns:repeat(auto-fill,minmax(280px,1fr));gap:14px}
.c{background:var(--card);border:1px solid var(--line);border-radius:14px;overflow:hidden;box-shadow:var(--sh);display:flex;flex-direction:column}
.c.sus{border-color:var(--bad);box-shadow:0 0 0 1px #ef444455,var(--sh)}
.media{position:relative;aspect-ratio:16/9;background:#000;overflow:hidden}
.media img,.media video{width:100%;height:100%;object-fit:cover;display:block}
.media img{cursor:pointer}
.tag{position:absolute;top:8px;left:8px;background:#000b;color:#fff;font-size:10px;font-weight:700;padding:3px 8px;border-radius:6px;letter-spacing:.3px;pointer-events:none}
.tag.sus{background:var(--bad)}.tag.person{background:#059669}.tag.vehicle{background:#d97706}.tag.animal{background:#0284c7}
.c-body{padding:10px 12px;flex:1;display:flex;flex-direction:column;gap:6px}
.c-top{display:flex;justify-content:space-between;gap:8px;align-items:flex-start}
.c-time{font-size:13px;font-weight:600}.c-size{font-size:11px;color:var(--mut)}
.badges{display:flex;flex-wrap:wrap;gap:4px}
.b{font-size:11px;padding:2px 7px;border-radius:6px;background:var(--surf);border:1px solid var(--line);color:var(--tx)}
.b.red{background:#ef444420;border-color:#ef444466;color:var(--bad);font-weight:600}
.ai-note{font-size:12px;color:var(--mut);background:var(--surf);border-radius:8px;padding:7px 9px;line-height:1.4}
.c-btns{display:flex;gap:6px;flex-wrap:wrap;margin-top:auto;padding-top:4px}
.mini{border:1px solid var(--line);background:var(--surf);color:var(--tx);padding:5px 9px;border-radius:8px;font-size:12px;font-weight:600;cursor:pointer;text-decoration:none;display:inline-flex;align-items:center}
.mini:hover{border-color:var(--ac)}.mini.bad{color:var(--bad)}
.empty{background:var(--card);border:1px dashed var(--line);border-radius:16px;padding:44px 20px;text-align:center;color:var(--mut);font-size:14px}
.more{display:block;margin:20px auto 6px;padding:10px 22px}
.an-kpis{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:12px;margin-bottom:16px}
.an-grid{display:grid;grid-template-columns:1.4fr 1fr;gap:16px}
.bars{display:flex;align-items:flex-end;gap:4px;height:175px;padding:16px 4px 4px;border-bottom:1px solid var(--line)}
.bcol{flex:1;min-width:0;display:flex;flex-direction:column;align-items:center;height:100%;justify-content:flex-end;gap:4px}
.bstack{width:100%;max-width:28px;background:color-mix(in srgb,var(--ac) 35%,var(--surf));border:1px solid color-mix(in srgb,var(--ac) 70%,transparent);border-radius:5px 5px 0 0;position:relative;overflow:hidden;min-height:2px;transition:height .3s}
.bstack i{position:absolute;left:0;right:0;bottom:0;background:var(--bad);display:block}
.blbl{font-size:10px;color:var(--mut);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;max-width:100%}
.tag-row{margin:9px 0}
.tag-head{display:flex;justify-content:space-between;font-size:12px;margin-bottom:3px}
.set-grid{display:grid;grid-template-columns:1.25fr 1fr;gap:16px;align-items:start}
.panel{background:var(--card);border:1px solid var(--line);border-radius:16px;padding:16px;box-shadow:var(--sh)}
.panel h2{margin:0 0 6px;font-size:16px}.panel p.hint{margin:0 0 12px;font-size:12px;color:var(--mut)}
.roi-wrap{position:relative;aspect-ratio:16/9;background:#05070b;border-radius:12px;overflow:hidden;border:1px solid var(--line);touch-action:none;user-select:none}
.roi-wrap img{width:100%;height:100%;object-fit:fill;display:block;pointer-events:none}
.roi-wrap canvas{position:absolute;inset:0;width:100%;height:100%;cursor:crosshair}
.fld{margin:10px 0}.fld label{display:block;font-size:12px;color:var(--mut);margin-bottom:4px;font-weight:600}
.fld input,.fld select{width:100%;padding:8px 10px;border-radius:9px;border:1px solid var(--line);background:var(--surf)}
.row2{display:grid;grid-template-columns:1fr 1fr;gap:10px}
.chks{display:flex;flex-wrap:wrap;gap:12px;margin:8px 0}
.chks label{display:inline-flex;align-items:center;gap:6px;font-size:13px;cursor:pointer}
.modal{position:fixed;inset:0;background:#000c;backdrop-filter:blur(4px);display:none;align-items:center;justify-content:center;z-index:50;padding:16px}
.modal.open{display:flex}
.lb-box{background:var(--card);border:1px solid var(--line);border-radius:16px;overflow:hidden;max-width:96vw;max-height:92vh;display:flex;flex-direction:column}
.lb-box img,.lb-box video{max-width:94vw;max-height:76vh;background:#000;display:block}
.lb-bar{display:flex;flex-wrap:wrap;gap:10px;align-items:center;justify-content:space-between;padding:10px 14px;border-top:1px solid var(--line)}
.cm-box{background:var(--card);border:1px solid var(--line);border-radius:16px;padding:20px;max-width:400px;width:100%;box-shadow:var(--sh)}
.cm-box h3{margin:0 0 8px;font-size:16px}.cm-box p{margin:0 0 16px;font-size:13px;color:var(--mut);word-break:break-all}
.cm-acts{display:flex;justify-content:flex-end;gap:8px}
#toast{position:fixed;right:16px;bottom:16px;background:var(--card);border:1px solid var(--line);color:var(--tx);padding:10px 14px;border-radius:10px;font-size:13px;box-shadow:var(--sh);z-index:60;display:none;max-width:360px}
#toast.show{display:block}
#toast.bad{border-color:var(--bad);background:color-mix(in srgb,var(--bad) 16%,var(--card))}
@media(max-width:900px){.set-grid,.an-grid{grid-template-columns:1fr}.an-kpis{grid-template-columns:repeat(2,1fr)}}
@media(max-width:760px){
  .metrics{grid-template-columns:1fr}
  .tabs{width:100%}.tabs button{flex:1;padding:8px 5px;font-size:12px}
  .wrap{padding:12px}
}
.c,.metric,.panel{transition:transform .18s ease,box-shadow .18s ease,border-color .18s}
.c:hover{transform:translateY(-2px);border-color:color-mix(in srgb,var(--ac) 55%,var(--line))}
header{background:linear-gradient(180deg,color-mix(in srgb,var(--ac) 9%,var(--card)),color-mix(in srgb,var(--card) 92%,transparent))}
.metric{background:linear-gradient(160deg,var(--card),color-mix(in srgb,var(--ac) 5%,var(--card)))}
.live-card{box-shadow:0 18px 50px #0006,0 0 0 1px color-mix(in srgb,var(--ac) 18%,var(--line))}
.btn.pri,.tabs button.on{box-shadow:0 6px 16px color-mix(in srgb,var(--ac) 35%,transparent)}
.btn:active,.chip:active,.mini:active,.icon-btn:active{transform:scale(.96)}
@media(prefers-reduced-motion:reduce){*{transition:none!important;animation:none!important}}
.tabs button{display:inline-flex;align-items:center;gap:6px}.tabs .ti{font-style:normal}
@media(max-width:760px){
  body{padding-bottom:calc(76px + env(safe-area-inset-bottom));-webkit-tap-highlight-color:transparent;overscroll-behavior-y:contain}
  header{padding-top:env(safe-area-inset-top)}
  .in{padding:8px 12px}
  .brand h1{font-size:16px}.logo{width:32px;height:32px}
  .statuses{gap:5px;flex-wrap:nowrap;overflow-x:auto;scrollbar-width:none;max-width:100%}
  .statuses::-webkit-scrollbar{display:none}
  .pill{padding:5px 9px;font-size:11px;white-space:nowrap}
  .icon-btn{height:36px;min-width:36px;justify-content:center;white-space:nowrap}
  .wrap{padding:12px 12px 8px}
  .metrics{display:flex;overflow-x:auto;scroll-snap-type:x mandatory;gap:10px;margin:0 -12px 14px;padding:2px 12px 6px;scrollbar-width:none}
  .metrics::-webkit-scrollbar{display:none}
  .metric{flex:0 0 78%;scroll-snap-align:center;min-width:0}
  .toolbar{margin-bottom:12px;gap:8px}
  .tabs{position:fixed;left:0;right:0;bottom:0;z-index:30;width:100%;border-radius:18px 18px 0 0;border:0;border-top:1px solid var(--line);flex-wrap:nowrap;overflow-x:auto;gap:2px;padding:6px 6px calc(6px + env(safe-area-inset-bottom));background:color-mix(in srgb,var(--card) 94%,transparent);backdrop-filter:blur(14px);box-shadow:0 -6px 24px #0004;scrollbar-width:none}
  .tabs::-webkit-scrollbar{display:none}
  .tabs button{flex:1 0 auto;min-width:62px;flex-direction:column;gap:2px;padding:7px 6px;border-radius:12px;font-size:10.5px}
  .tabs .ti{font-size:20px;line-height:1}
  .tabs button.on{background:color-mix(in srgb,var(--ac) 18%,transparent);color:var(--ac)}
  .filters.show{flex-wrap:nowrap;overflow-x:auto;width:100%;padding-bottom:4px;scrollbar-width:none}
  .filters.show::-webkit-scrollbar{display:none}
  .chip{white-space:nowrap;padding:8px 13px;font-size:13px;flex:0 0 auto}
  .q-in{min-width:180px;flex:0 0 auto;padding:9px 12px}
  input[type=date]{padding:8px 10px;flex:0 0 auto}
  .live-card{margin:0 -12px;border-radius:0;border-left:0;border-right:0}
  .live-foot{padding:12px}
  .actions .btn{flex:1;justify-content:center}
  .btn{padding:10px 14px;min-height:42px}
  .mini{padding:8px 12px;min-height:36px}
  #g{grid-template-columns:1fr;gap:12px}
  .an-kpis{grid-template-columns:repeat(2,1fr);gap:10px}
  .panel{padding:14px;border-radius:14px}
  .fld input,.fld select{padding:11px 12px;font-size:16px}
  .row2{grid-template-columns:1fr}
  .modal{padding:0;align-items:flex-end}
  .lb-box{max-width:100vw;max-height:100vh;width:100%;border-radius:18px 18px 0 0;border-width:1px 0 0}
  .lb-box img,.lb-box video{max-width:100vw;max-height:70vh;width:100%}
  .cm-box{border-radius:18px 18px 0 0;max-width:none;padding:20px 18px calc(20px + env(safe-area-inset-bottom))}
  #toast{left:12px;right:12px;bottom:calc(84px + env(safe-area-inset-bottom));max-width:none;text-align:center}
}
</style></head><body><header><div class="in"><div class="topbar">
  <div class="brand">
    <div class="logo"><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M23 19a2 2 0 0 1-2 2H3a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h4l2-3h6l2 3h4a2 2 0 0 1 2 2z"/><circle cx="12" cy="13" r="4"/></svg></div>
    <div><h1>CCTV Satpam</h1><span id="sub-hdr">Memuat status...</span></div>
  </div>
  <div class="statuses">
    <span class="pill"><i class="dot" id="s3"></i>Kamera</span>
    <span class="pill"><i class="dot" id="s1"></i>Perekam</span>
    <span class="pill"><i class="dot" id="s2"></i>Detektor</span>
    <a class="icon-btn" id="apk-btn" href="/CCTV-Satpam.apk" download="CCTV-Satpam.apk" title="Unduh Aplikasi Android (.apk)" style="text-decoration:none">📲 APK</a>
    <button class="icon-btn" id="siren-btn" title="Bunyikan sirene browser saat ada kejadian mencurigakan">🔕 Bisu</button>
    <button class="icon-btn" id="theme-btn" title="Ganti tema"></button>
    <button class="icon-btn" id="logout-btn" title="Keluar">Keluar</button>
  </div>
</div></div></header>

<div class="wrap">
  <div class="banner" id="sql-banner">
    <span>⚠️ Tabel database Supabase belum dijalankan. Foto/kejadian tetap tersimpan lokal, jalankan <code>supabase_schema.sql</code> di Supabase SQL Editor untuk sinkronisasi cloud.</span>
    <div class="actions"><button class="btn" id="copy-sql">Salin SQL</button><a class="btn pri" id="open-sql" target="_blank" rel="noopener">Buka SQL Editor</a></div>
  </div>

  <div class="metrics">
    <div class="metric"><div class="lbl">Orang Terakhir</div><div class="val" id="m-last">Memuat...</div><div class="sub" id="m-counts">-</div></div>
    <div class="metric"><div class="lbl">Penyimpanan Disk</div><div class="val" id="m-disk">-</div><div class="pbar"><i id="m-bar" style="width:0"></i></div><div class="sub" id="m-ret">-</div></div>
    <div class="metric"><div class="lbl">Cloud, AI &amp; Jaringan</div><div class="val" id="m-cloud">-</div><div class="sub" id="m-ts">-</div></div>
  </div>

  <div class="toolbar">
    <div class="tabs" role="tablist">
      <button data-k="live" class="on"><i class="ti">📹</i><span class="tl">Live</span></button>
      <button data-k="events"><i class="ti">🚨</i><span class="tl">Kejadian</span></button>
      <button data-k="analytics"><i class="ti">📊</i><span class="tl">Analitik</span></button>
      <button data-k="foto"><i class="ti">🖼️</i><span class="tl">Foto</span></button>
      <button data-k="klip"><i class="ti">🎞️</i><span class="tl">Klip</span></button>
      <button data-k="rekaman"><i class="ti">⏺️</i><span class="tl">24 Jam</span></button>
      <button data-k="settings"><i class="ti">⚙️</i><span class="tl">Atur</span></button>
    </div>
    <div class="filters" id="filters">
      <input type="search" class="q-in" id="q" placeholder="Cari: merah, motor, malam..." style="display:none">
      <button class="chip on" data-q="all">Semua</button>
      <button class="chip bad" data-cat="sus" style="display:none" id="chip-sus">Mencurigakan</button>
      <button class="chip" data-cat="person" style="display:none" id="chip-p">Orang</button>
      <button class="chip" data-cat="vehicle" style="display:none" id="chip-v">Kendaraan</button>
      <button class="chip" data-cat="animal" style="display:none" id="chip-a">Hewan</button>
      <button class="chip" data-q="today">Hari Ini</button>
      <button class="chip" data-q="yest">Kemarin</button>
      <input type="date" id="d" title="Pilih tanggal">
      <a class="chip" id="csv-btn" href="/api/events/export.csv?days=30" download style="display:none">Unduh CSV</a>
      <span class="count" id="cnt"></span>
    </div>
  </div>

  <main id="v"></main>
</div>

<div class="modal" id="lb">
  <div class="lb-box">
    <img id="lbi" alt="Foto deteksi" style="display:none">
    <video id="lbv" controls playsinline style="display:none"></video>
    <div class="lb-bar">
      <span id="lb-cap" style="font-size:13px;color:var(--mut)"></span>
      <div class="actions">
        <a class="btn" id="lb-dl" download>Unduh</a>
        <button class="btn bad" id="lb-del">Hapus</button>
        <button class="btn" id="lb-close">Tutup</button>
      </div>
    </div>
  </div>
</div>

<div class="modal" id="cm">
  <div class="cm-box">
    <h3>Hapus Permanen?</h3>
    <p id="cm-name"></p>
    <div class="cm-acts">
      <button class="btn" id="cm-cancel">Batal</button>
      <button class="btn bad" id="cm-ok">Ya, Hapus</button>
    </div>
  </div>
</div>

<div id="toast"></div>

<script>
if('serviceWorker' in navigator)navigator.serviceWorker.register('/sw.js').catch(()=>{});
const $=i=>document.getElementById(i);
if(navigator.userAgent.includes('CCTVSatpamAndroid'))$('apk-btn').style.display='none';
let kind='live',offset=0,livePaused=false,liveTimer=null,pendingDel=null,lbItem=null,toastTimer=null;
let evCat='',evSus=false,evQuery='',qTimer=null,anDays=7,curCfg=null,isVercel=false,tunnelActive=false;
let sirenOn=localStorage.getItem('cctv_siren')==='1',audioCtx=null,lastSusUid=null;

function esc(s){return String(s).replace(/&/g,'&amp;').replace(/"/g,'&quot;').replace(/</g,'&lt;')}
function toast(msg,isBad=false){const t=$('toast');t.textContent=msg;t.className=isBad?'show bad':'show';clearTimeout(toastTimer);toastTimer=setTimeout(()=>t.className='',isBad?6000:3200)}
function localDateStr(daysAgo=0){const dt=new Date(Date.now()-daysAgo*86400000);return `${dt.getFullYear()}-${String(dt.getMonth()+1).padStart(2,'0')}-${String(dt.getDate()).padStart(2,'0')}`}
function fmtIso(s){try{return new Date(s).toLocaleString('id-ID')}catch{return s}}

function ensureAudio(){
  const AC=window.AudioContext||window.webkitAudioContext;
  if(!AC)return null;
  if(!audioCtx)audioCtx=new AC();
  if(audioCtx.state==='suspended')audioCtx.resume();
  return audioCtx;
}
function playSiren(pulses=3){
  const ctx=ensureAudio();
  if(!ctx)return;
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
  b.textContent=sirenOn?'🔔 Alarm':'🔕 Bisu';
  b.classList.toggle('armed',sirenOn);
}
syncSirenBtn();
$('siren-btn').onclick=async()=>{
  sirenOn=!sirenOn;
  localStorage.setItem('cctv_siren',sirenOn?'1':'0');
  syncSirenBtn();
  if(sirenOn){
    playSiren(1);
    if('Notification' in window&&Notification.permission==='default'){try{await Notification.requestPermission()}catch{}}
    toast('Sirene browser aktif! Akan berbunyi saat ada deteksi mencurigakan baru.');
  }else toast('Sirene browser dibisukan.');
};

function applyTheme(t){
  document.documentElement.setAttribute('data-theme',t);
  localStorage.setItem('cctv_theme',t);
  $('theme-btn').textContent=t==='light'?'Mode Gelap':'Mode Terang';
}
applyTheme(localStorage.getItem('cctv_theme')||(matchMedia('(prefers-color-scheme:light)').matches?'light':'dark'));
$('theme-btn').onclick=()=>applyTheme(document.documentElement.getAttribute('data-theme')==='light'?'dark':'light');
$('logout-btn').onclick=async()=>{await fetch('/api/auth/logout',{method:'POST'});location.href='/login'};

async function apiFetch(url,opts){
  const r=await fetch(url,opts);
  if(r.status===401){location.href='/login';throw new Error('auth')}
  return r;
}

const dot=(i,v)=>$(i).className='dot'+(v?' on':'');
async function loadStatus(){
  try{
    const s=await(await apiFetch('/api/status')).json();
    isVercel=!!s.is_vercel;
    tunnelActive=!!s.tunnel_active;
    dot('s1',s.perekam);dot('s2',s.detektor);dot('s3',s.stream);
    $('sub-hdr').textContent=(s.user_email?`Masuk sebagai ${s.user_email}`:'Pantau langsung & rekaman 24 jam')+(s.instant_alarm?' · 🔔 SIAGA PENUH':'');
    $('m-last').textContent=s.last_person||'Belum ada deteksi';
    $('m-counts').textContent=(isVercel&&!tunnelActive)?`${s.isi.foto.n} kejadian di cloud`:`${s.isi.foto.n} foto · ${s.isi.klip.n} klip · ${s.isi.rekaman.n} rekaman`;
    const pct=Math.min(100,Math.round(100*(s.disk_total_gb-s.disk_free_gb)/Math.max(1,s.disk_total_gb)));
    $('m-disk').textContent=`${s.disk_free_gb} GB kosong / ${s.disk_total_gb} GB`;
    const bar=$('m-bar');bar.style.width=pct+'%';bar.className=pct>90?'bad':pct>75?'warn':'';
    $('m-ret').textContent=`Terpakai ${pct}% · Hapus otomatis > ${s.retensi_hari} hari`;
    const sb=s.supabase||{};
    $('m-cloud').textContent=`DB: ${sb.schema_ready?'Aktif':sb.configured?'Perlu SQL':'Lokal'} · AI: ${s.gemini_on?'Aktif':'Off'}`;
    if(isVercel){
      $('m-ts').textContent=tunnelActive?'Tunnel Laptop Rumah: Terhubung 🟢 (Live & 24 Jam Aktif)':'Mode Cloud (Nyalakan laptop rumah untuk Live Cepat & 24 Jam)';
    }else{
      const tsTxt=s.tailscale_ip?`Tailscale: http://${s.tailscale_ip}:${s.web_port}`:'Wi-Fi Lokal';
      $('m-ts').textContent=tsTxt+(tunnelActive?' · Tunnel Cloud Aktif 🟢':'');
    }
    $('sql-banner').classList.toggle('show',!!(sb.configured&&!sb.schema_ready));
    if(sb.sql_editor_url)$('open-sql').href=sb.sql_editor_url;

    const ls=s.latest_suspicious;
    if(ls&&ls.uid){
      if(lastSusUid!==null&&ls.uid!==lastSusUid){
        const rsn=(ls.reasons&&ls.reasons.length)?` (${ls.reasons.join(', ')})`:'';
        const alertMsg=`⚠️ MENCURIGAKAN: ${ls.label}${rsn}`;
        toast(alertMsg,true);
        if(sirenOn)playSiren(3);
        if('Notification' in window&&Notification.permission==='granted'){
          try{new Notification('⚠️ CCTV Satpam: Mencurigakan!',{body:`${ls.label}${rsn}`,icon:'/icon.svg',tag:ls.uid})}catch{}
        }
      }
      lastSusUid=ls.uid;
    }else if(lastSusUid===null){
      lastSusUid='';
    }
  }catch(e){if(e.message!=='auth')['s1','s2','s3'].forEach(i=>dot(i,false))}
}

$('copy-sql').onclick=async()=>{
  try{
    const txt=await(await apiFetch('/api/schema-sql')).text();
    await navigator.clipboard.writeText(txt);
    toast('SQL disalin! Tempel di Supabase SQL Editor lalu klik Run.');
  }catch{toast('Gagal menyalin SQL')}
};

function renderLive(){
  clearTimeout(liveTimer);
  $('v').innerHTML=`<div class="live-card">
    <div class="live-box" id="live-box">
      <div class="live-badge" id="lbadge"><i></i><span id="lstate">LIVE</span></div>
      <img id="live" alt="Siaran langsung CCTV">
      <div class="live-msg" id="lmsg">Menunggu gambar dari kamera...</div>
    </div>
    <div class="live-foot">
      <span class="live-meta" id="lmeta">Memuat gambar langsung...</span>
      <div class="actions">
        <button class="btn" id="btn-pause">${livePaused?'Lanjutkan':'Jeda'}</button>
        <a class="btn" href="/live.jpg" download="cctv_snapshot.jpg">Simpan Foto</a>
        <button class="btn pri" id="btn-fs">Layar Penuh</button>
      </div>
    </div>
  </div>`;
  const im=$('live'),badge=$('lbadge'),st=$('lstate'),msg=$('lmsg'),meta=$('lmeta');
  const tick=()=>{if(kind==='live'&&!livePaused)im.src='/live.jpg?'+Date.now()};
  im.onload=()=>{
    msg.style.display='none';im.style.display='block';
    const modeLbl=!isVercel?'LIVE':(tunnelActive?'LIVE TUNNEL':'CLOUD');
    const delayMs=!isVercel?1000:(tunnelActive?1400:5000);
    if(!livePaused){badge.className='live-badge';st.textContent=modeLbl}
    meta.textContent=`${modeLbl} · Diperbarui `+new Date().toLocaleTimeString('id-ID');
    clearTimeout(liveTimer);liveTimer=setTimeout(tick,delayMs);
  };
  im.onerror=()=>{im.style.display='none';msg.style.display='block';badge.className='live-badge off';st.textContent='MENUNGGU';meta.textContent='Kamera belum mengirim gambar';clearTimeout(liveTimer);liveTimer=setTimeout(tick,3000)};
  $('btn-pause').onclick=()=>{livePaused=!livePaused;$('btn-pause').textContent=livePaused?'Lanjutkan':'Jeda';if(livePaused){badge.className='live-badge paused';st.textContent='JEDA';clearTimeout(liveTimer)}else{tick()}};
  $('btn-fs').onclick=()=>{const b=$('live-box');if(document.fullscreenElement)document.exitFullscreen();else if(b.requestFullscreen)b.requestFullscreen()};
  if(!livePaused)tick();else{badge.className='live-badge paused';st.textContent='JEDA'}
}

function eventCardHtml(e){
  const tagCls=e.suspicious?'sus':e.category;
  const tagTxt=e.suspicious?'MENCURIGAKAN':e.label.toUpperCase();
  const img=e.photo_url?`<img loading="lazy" src="${esc(e.photo_url)}" data-lb="${esc(e.photo_url)}" data-cap="${esc(fmtIso(e.detected_at))}" data-name="${esc(e.local_photo||'kejadian.jpg')}" data-ev="${esc(e.uid)}">`:`<div class="empty" style="border:0;padding:30px">Tanpa foto</div>`;
  const badges=[];
  if(e.reasons&&e.reasons.length)e.reasons.forEach(r=>badges.push(`<span class="b red">${esc(r)}</span>`));
  if(e.colors&&e.colors.length)e.colors.forEach(c=>badges.push(`<span class="b">${esc(c)}</span>`));
  if(e.est_height_cm)badges.push(`<span class="b">~${e.est_height_cm} cm</span>`);
  if(e.ai_age_range&&e.ai_age_range!=='Tidak jelas')badges.push(`<span class="b">Usia: ${esc(e.ai_age_range)}</span>`);
  const aiBox=e.ai_summary?`<div class="ai-note">${esc(e.ai_summary)}</div>`:'';
  const clipBtn=e.clip_url?`<button class="mini" data-vid="${esc(e.clip_url)}" data-cap="${esc(fmtIso(e.detected_at))}" data-name="${esc(e.local_clip||'klip.mp4')}">Putar Klip</button>`:'';
  const dlBtn=e.photo_url?`<a class="mini" href="${esc(e.photo_url)}${e.photo_url.includes('?')?'&dl=1':'?dl=1'}" download="${esc(e.local_photo||'foto.jpg')}">Unduh</a>`:'';
  return `<div class="c ${e.suspicious?'sus':''}"><div class="media">${img}<span class="tag ${tagCls}">${esc(tagTxt)}</span></div>
    <div class="c-body"><div class="c-top"><div class="c-time">${esc(fmtIso(e.detected_at))}</div><div class="c-size">${Math.round((e.confidence||0)*100)}%</div></div>
    <div class="badges">${badges.join('')}</div>${aiBox}
    <div class="c-btns">${clipBtn}${dlBtn}<button class="mini bad" data-del-ev="${esc(e.uid)}">Hapus</button></div></div></div>`;
}

function mediaCardHtml(f){
  const u=f.url||('/files/'+kind+'/'+encodeURIComponent(f.name));
  const th=f.thumb_url||('/thumb/'+kind+'/'+encodeURIComponent(f.name));
  const dlHref=u+(u.includes('?')?'&dl=1':'?dl=1');
  const label=kind==='foto'?'FOTO':kind==='klip'?'KLIP':'24 JAM';
  const delAttr=(f.url&&f.uid)?`data-del-ev="${esc(f.uid)}"`:`data-del="${esc(f.name)}"`;
  const m=kind==='foto'
    ?`<img loading="lazy" src="${f.thumb?esc(th):esc(u)}" data-lb="${esc(u)}" data-cap="${esc(f.time+(f.mb?' · '+f.mb+' MB':''))}" data-name="${esc(f.name)}" data-ev="${esc(f.url&&f.uid?f.uid:'')}">`
    :`<video controls preload="none" ${f.thumb?`poster="${esc(th)}"`:''} src="${esc(u)}"></video>`;
  return `<div class="c"><div class="media">${m}<span class="tag">${label}</span></div>
    <div class="c-body"><div class="c-top"><div class="c-time">${esc(f.time)}</div><div class="c-size">${f.mb?f.mb+' MB':'Cloud'}</div></div>
    <div class="c-btns"><a class="mini" href="${esc(dlHref)}" download="${esc(f.name)}">Unduh</a><button class="mini bad" ${delAttr}>Hapus</button></div></div></div>`;
}

async function loadList(append=false){
  const d=$('d').value;
  if(!append){offset=0;$('cnt').textContent='';$('v').innerHTML='<div class="empty">Memuat data...</div>'}
  try{
    let url='';
    if(kind==='events'){
      url=`/api/events?offset=${offset}&limit=50`+(evCat?`&category=${evCat}`:'')+(evSus?'&suspicious=1':'')+(d?`&date=${d}`:'')+(evQuery?`&q=${encodeURIComponent(evQuery)}`:'');
    }else{
      url=`/api/list/${kind}?offset=${offset}&limit=100`+(d?`&date=${d}`:'');
    }
    const r=await apiFetch(url);const res=await r.json();const a=res.items||[];
    $('cnt').textContent=res.total?`${Math.min(offset+a.length,res.total)} / ${res.total} item`:'';
    if(!append&&!a.length){
      $('v').innerHTML=(res.is_vercel&&kind==='rekaman'&&!res.tunnel_active)
        ?'<div class="empty">Laptop server rumah sedang offline atau Cloudflare Tunnel belum aktif. Jalankan <b>install.bat</b> / <b>run_all.bat</b> di laptop rumah agar rekaman 24 jam bisa diputar langsung di Vercel.</div>'
        :'<div class="empty">Belum ada data pada pilihan ini.</div>';
      return;
    }
    if(!append)$('v').innerHTML='<div id="g"></div>';
    $('g').insertAdjacentHTML('beforeend',a.map(kind==='events'?eventCardHtml:mediaCardHtml).join(''));
    offset+=a.length;const old=$('more');if(old)old.remove();
    if(res.has_more){const b=document.createElement('button');b.id='more';b.className='btn more';b.textContent=`Muat lebih banyak (${offset} / ${res.total})`;b.onclick=()=>loadList(true);$('v').appendChild(b)}
  }catch(e){if(e.message!=='auth')$('v').innerHTML='<div class="empty">Gagal memuat daftar data.</div>'}
}

async function renderAnalytics(){
  $('v').innerHTML='<div class="empty">Menghitung statistik & grafik analitik...</div>';
  try{
    const a=await(await apiFetch(`/api/analytics?days=${anDays}`)).json();
    const maxHr=Math.max(1,...a.by_hour.map(x=>x.total));
    const maxDay=Math.max(1,...a.by_day.map(x=>x.total));
    const maxTag=Math.max(1,...(a.top_tags.length?a.top_tags.map(x=>x.count):[1]));
    const hrBars=a.by_hour.map(x=>{
      const hPct=Math.round((x.total/maxHr)*100);
      const sPct=x.total?Math.round((x.suspicious/x.total)*100):0;
      return `<div class="bcol" title="Jam ${String(x.hour).padStart(2,'0')}:00 — ${x.total} kejadian (${x.suspicious} mencurigakan)">
        <div class="bstack" style="height:${Math.max(2,hPct)}%"><i style="height:${sPct}%"></i></div>
        <span class="blbl">${String(x.hour).padStart(2,'0')}</span>
      </div>`;
    }).join('');
    const dayBars=a.by_day.map(x=>{
      const hPct=Math.round((x.total/maxDay)*100);
      const sPct=x.total?Math.round((x.suspicious/x.total)*100):0;
      return `<div class="bcol" title="${x.date} — ${x.total} kejadian (${x.suspicious} mencurigakan)">
        <div class="bstack" style="height:${Math.max(2,hPct)}%"><i style="height:${sPct}%"></i></div>
        <span class="blbl">${esc(x.label)}</span>
      </div>`;
    }).join('');
    const tagsHtml=a.top_tags.length?a.top_tags.map(t=>`<div class="tag-row">
      <div class="tag-head"><span>${esc(t.name)}</span><b>${t.count}</b></div>
      <div class="pbar"><i class="${t.name.startsWith('⚠️')?'bad':''}" style="width:${Math.round((t.count/maxTag)*100)}%"></i></div>
    </div>`).join(''):'<p class="hint">Belum ada data warna/ciri pada periode ini.</p>';

    $('v').innerHTML=`
      <div class="actions" style="margin-bottom:14px;justify-content:space-between">
        <div class="actions">
          ${[7,14,30].map(d=>`<button class="chip ${anDays===d?'on':''}" data-andays="${d}">${d} Hari Terakhir</button>`).join('')}
        </div>
        <a class="btn" href="/api/events/export.csv?days=${anDays}" download>Unduh Laporan CSV (${anDays} Hari)</a>
      </div>
      <div class="an-kpis">
        <div class="metric"><div class="lbl">Total Kejadian</div><div class="val">${a.total}</div><div class="sub">${anDays} hari terakhir</div></div>
        <div class="metric"><div class="lbl">Mencurigakan</div><div class="val" style="color:var(--bad)">${a.suspicious}</div><div class="sub">Prioritas keamanan</div></div>
        <div class="metric"><div class="lbl">Deteksi Orang</div><div class="val">${a.by_category.person||0}</div><div class="sub">Tamu / pejalan kaki</div></div>
        <div class="metric"><div class="lbl">Kendaraan &amp; Hewan</div><div class="val">${(a.by_category.vehicle||0)+(a.by_category.animal||0)}</div><div class="sub">${a.by_category.vehicle||0} kendaraan · ${a.by_category.animal||0} hewan</div></div>
      </div>
      <div class="an-grid">
        <div style="display:flex;flex-direction:column;gap:16px">
          <div class="panel">
            <h2>Pola Aktivitas per Jam (00:00 – 23:00)</h2>
            <p class="hint">Biru = total kejadian, Merah = kejadian mencurigakan. Arahkan kursor/sentuh batang untuk detail.</p>
            <div class="bars">${hrBars}</div>
          </div>
          <div class="panel">
            <h2>Tren Harian (${anDays} Hari)</h2>
            <p class="hint">Perbandingan jumlah aktivitas per hari.</p>
            <div class="bars">${dayBars}</div>
          </div>
        </div>
        <div class="panel">
          <h2>Warna, Ciri &amp; Pemicu Terbanyak</h2>
          <p class="hint">Dominasi warna pakaian/kendaraan dan alasan mencurigakan yang paling sering terekam.</p>
          ${tagsHtml}
        </div>
      </div>`;
    document.querySelectorAll('[data-andays]').forEach(b=>b.onclick=()=>{anDays=+b.dataset.andays;renderAnalytics()});
  }catch(e){if(e.message!=='auth')$('v').innerHTML='<div class="empty">Gagal memuat analitik.</div>'}
}

async function renderSettings(){
  $('v').innerHTML='<div class="empty">Memuat pengaturan...</div>';
  const cfg=await(await apiFetch('/api/settings')).json();
  curCfg=JSON.parse(JSON.stringify(cfg));
  $('v').innerHTML=`<div class="set-grid">
    <div class="panel">
      <h2>Gambar Zona &amp; Kalibrasi Tinggi</h2>
      <p class="hint">Seret langsung di atas gambar kamera untuk menentukan area deteksi, zona terlarang, atau patokan tinggi pintu/pagar.</p>
      <div class="actions" style="margin-bottom:10px">
        <button class="chip on" id="mode-roi">Area Deteksi (Biru)</button>
        <button class="chip" id="mode-danger">Zona Terlarang (Merah)</button>
        <button class="chip" id="mode-height">Patokan Tinggi (Hijau)</button>
      </div>
      <div class="roi-wrap"><img id="roi-img" src="/live.jpg?${Date.now()}" alt="Preview kamera"><canvas id="roi-cv"></canvas></div>
      <div class="actions" style="margin-top:10px;align-items:center">
        <button class="btn" id="clr-danger">Hapus Zona Terlarang</button>
        <button class="btn" id="clr-height">Hapus Kalibrasi Tinggi</button>
        <label style="font-size:12px;color:var(--mut);display:inline-flex;align-items:center;gap:6px">Tinggi Patokan (cm):
          <input id="ref-cm" type="number" min="30" max="400" value="${cfg.height_ref?cfg.height_ref[4]:200}" style="width:82px;padding:5px 8px;border-radius:8px;border:1px solid var(--line);background:var(--surf)">
        </label>
      </div>
    </div>
    <div class="panel">
      <h2>Pengaturan Deteksi &amp; AI</h2>
      <div class="fld"><label>Objek yang Dideteksi</label>
        <div class="chks">
          <label><input type="checkbox" id="c-person" ${cfg.detect_classes.includes('person')?'checked':''}> Orang</label>
          <label><input type="checkbox" id="c-vehicle" ${cfg.detect_classes.includes('vehicle')?'checked':''}> Kendaraan</label>
          <label><input type="checkbox" id="c-animal" ${cfg.detect_classes.includes('animal')?'checked':''}> Hewan</label>
        </div>
      </div>
      <div class="fld">
        <label style="display:inline-flex;align-items:center;gap:8px;cursor:pointer;color:var(--tx)">
          <input type="checkbox" id="s-instant" ${cfg.instant_alarm?'checked':''} style="width:auto">
          <span>🔔 <b>Mode Siaga Penuh</b> (setiap orang langsung ditandai Mencurigakan)</span>
        </label>
      </div>
      <div class="row2">
        <div class="fld"><label>Jam Rawan Mulai</label><input id="s-start" type="time" value="${esc(cfg.suspicious_start)}"></div>
        <div class="fld"><label>Jam Rawan Selesai</label><input id="s-end" type="time" value="${esc(cfg.suspicious_end)}"></div>
      </div>
      <div class="row2">
        <div class="fld"><label>Batas Berlama-lama (detik)</label><input id="s-loiter" type="number" min="3" value="${cfg.loiter_seconds}"></div>
        <div class="fld"><label>AI Gemini Vision</label>
          <select id="s-gem">
            <option value="gemini-3.5-flash-lite" ${cfg.gemini_model==='gemini-3.5-flash-lite'?'selected':''}>Aktif (Cepat &amp; Hemat)</option>
            <option value="gemini-3.8-flash" ${cfg.gemini_model==='gemini-3.8-flash'?'selected':''}>Aktif (Lebih Detail)</option>
            <option value="off" ${!cfg.gemini_enabled?'selected':''}>Nonaktif</option>
          </select>
        </div>
      </div>
      <div class="row2">
        <div class="fld"><label>Simpan Rekaman (Hari)</label><input id="s-ret" type="number" min="1" value="${cfg.retention_days}"></div>
        <div class="fld"><label>Minimal Disk Kosong (GB)</label><input id="s-free" type="number" min="1" step="0.5" value="${cfg.min_free_gb}"></div>
      </div>
      <div class="fld"><label>Telegram Bot Token (2 arah: /foto, /status, /terakhir, /alarm)</label><input id="s-tgt" type="text" value="${esc(cfg.telegram_token)}"></div>
      <div class="fld"><label>Telegram Chat ID</label><input id="s-tgc" type="text" value="${esc(cfg.telegram_chat_id)}"></div>
      <button class="btn pri" id="save-set" style="width:100%;justify-content:center;margin-top:8px">Simpan Pengaturan</button>
      <p class="hint" style="margin-top:12px"><b>Cloudflare Tunnel &amp; Aplikasi Mobile:</b> Laptop rumah otomatis membuka jembatan HTTPS aman ke Vercel untuk Live cepat &amp; rekaman 24 jam, serta mendukung aplikasi Flutter Android di folder <code>mobile_app/</code>.</p>
    </div>
  </div>`;

  let mode='roi',drawing=false,sx=0,sy=0;
  const cv=$('roi-cv'),ctx=cv.getContext('2d');
  const setMode=m=>{mode=m;['roi','danger','height'].forEach(k=>$('mode-'+k).classList.toggle('on',k===m))};
  $('mode-roi').onclick=()=>setMode('roi');$('mode-danger').onclick=()=>setMode('danger');$('mode-height').onclick=()=>setMode('height');

  function drawAll(){
    if(!$('roi-cv'))return;
    const r=cv.getBoundingClientRect();
    if(r.width===0||r.height===0)return;
    cv.width=r.width;cv.height=r.height;
    ctx.clearRect(0,0,cv.width,cv.height);
    if(curCfg.roi){
      const [x1,y1,x2,y2]=curCfg.roi;
      ctx.strokeStyle='#3b82f6';ctx.lineWidth=2;ctx.setLineDash([6,4]);
      ctx.strokeRect(x1*cv.width,y1*cv.height,(x2-x1)*cv.width,(y2-y1)*cv.height);
      ctx.setLineDash([]);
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
    if(!drawing)return;
    const [cx,cy]=normPt(e);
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
  $('roi-img').onload=drawAll;
  window.addEventListener('resize',drawAll);
  setTimeout(drawAll,150);

  $('save-set').onclick=async()=>{
    const cls=[];if($('c-person').checked)cls.push('person');if($('c-vehicle').checked)cls.push('vehicle');if($('c-animal').checked)cls.push('animal');
    if(!cls.length){toast('Pilih minimal 1 objek deteksi');return}
    const gem=$('s-gem').value;
    const payload={
      detect_classes:cls,
      roi:curCfg.roi||[0,0,1,1],
      danger_roi:curCfg.danger_roi,
      height_ref:curCfg.height_ref,
      suspicious_start:$('s-start').value||'22:00',
      suspicious_end:$('s-end').value||'05:00',
      loiter_seconds:+$('s-loiter').value||20,
      instant_alarm:$('s-instant').checked,
      gemini_model:gem==='off'?'':gem,
      retention_days:+$('s-ret').value||7,
      min_free_gb:+$('s-free').value||5,
      telegram_token:$('s-tgt').value.trim(),
      telegram_chat_id:$('s-tgc').value.trim(),
    };
    const r=await apiFetch('/api/settings',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});
    if(r.ok){toast('Pengaturan disimpan & langsung aktif!');loadStatus()}else toast('Gagal menyimpan pengaturan');
  };
}

function askDelete(item){pendingDel=item;$('cm-name').textContent=item.label||item.name;$('cm').classList.add('open')}
$('cm-cancel').onclick=()=>{$('cm').classList.remove('open');pendingDel=null};
$('cm').onclick=e=>{if(e.target===$('cm'))$('cm-cancel').click()};
$('cm-ok').onclick=async()=>{
  if(!pendingDel)return;const b=$('cm-ok');b.disabled=true;
  try{
    const url=pendingDel.uid?`/api/events/${encodeURIComponent(pendingDel.uid)}`:`/api/files/${pendingDel.kind}/${encodeURIComponent(pendingDel.name)}`;
    const r=await apiFetch(url,{method:'DELETE'});
    if(!r.ok){let msg='Gagal menghapus.';try{msg=(await r.json()).detail||msg}catch{}toast(msg);b.disabled=false;return}
    $('cm').classList.remove('open');$('lb').classList.remove('open');$('lbv').pause();pendingDel=null;
    toast('Berhasil dihapus');loadStatus();loadList(false);
  }catch(e){if(e.message!=='auth')toast('Gagal menghubungi server')}
  b.disabled=false;
};

$('v').onclick=e=>{
  const lb=e.target.dataset.lb;
  if(lb){
    lbItem={url:lb,name:e.target.dataset.name,uid:e.target.dataset.ev||''};
    $('lbv').pause();$('lbv').style.display='none';$('lbi').style.display='block';$('lbi').src=lb;
    $('lb-cap').textContent=e.target.dataset.cap;$('lb-dl').href=lb+(lb.includes('?')?'&dl=1':'?dl=1');$('lb-dl').download=lbItem.name;
    $('lb-del').style.display='';$('lb').classList.add('open');return;
  }
  const vid=e.target.dataset.vid;
  if(vid){
    lbItem={url:vid,name:e.target.dataset.name};
    $('lbi').style.display='none';$('lbv').style.display='block';$('lbv').src=vid;
    $('lb-cap').textContent=e.target.dataset.cap;$('lb-dl').href=vid+(vid.includes('?')?'&dl=1':'?dl=1');$('lb-dl').download=lbItem.name;
    $('lb-del').style.display='none';$('lb').classList.add('open');return;
  }
  const delEv=e.target.dataset.delEv;if(delEv){askDelete({uid:delEv,label:'Kejadian '+delEv});return}
  const delName=e.target.dataset.del;if(delName)askDelete({kind,name:delName});
};
const closeLb=()=>{$('lb').classList.remove('open');$('lbv').pause();$('lbv').removeAttribute('src')};
$('lb-close').onclick=closeLb;$('lb').onclick=e=>{if(e.target===$('lb'))closeLb()};
$('lb-del').onclick=()=>{if(lbItem)askDelete(lbItem.uid?{uid:lbItem.uid,label:lbItem.name}:{kind,name:lbItem.name})};
document.onkeydown=e=>{if(e.key==='Escape'){closeLb();$('cm-cancel').click()}};

function setDateChip(q){
  document.querySelectorAll('.chip[data-q]').forEach(c=>c.classList.toggle('on',c.dataset.q===q));
  $('d').value=q==='today'?localDateStr(0):q==='yest'?localDateStr(1):'';
}
document.querySelectorAll('.chip[data-q]').forEach(c=>c.onclick=()=>{setDateChip(c.dataset.q);loadList(false)});
document.querySelectorAll('.chip[data-cat]').forEach(c=>c.onclick=()=>{
  const v=c.dataset.cat;
  if(v==='sus'){evSus=!evSus;c.classList.toggle('on',evSus)}
  else{evCat=evCat===v?'':v;document.querySelectorAll('.chip[data-cat]:not(#chip-sus)').forEach(x=>x.classList.toggle('on',x.dataset.cat===evCat))}
  loadList(false);
});
$('d').onchange=()=>{document.querySelectorAll('.chip[data-q]').forEach(c=>c.classList.remove('on'));loadList(false)};
$('q').oninput=()=>{
  clearTimeout(qTimer);
  qTimer=setTimeout(()=>{evQuery=$('q').value.trim();if(kind==='events')loadList(false)},300);
};

function show(){
  const showFilt=kind!=='live'&&kind!=='settings'&&kind!=='analytics';
  $('filters').classList.toggle('show',showFilt);
  const isEv=kind==='events';
  ['chip-sus','chip-p','chip-v','chip-a','q','csv-btn'].forEach(id=>$(id).style.display=isEv?'':'none');
  if(kind==='live')renderLive();
  else if(kind==='analytics'){clearTimeout(liveTimer);renderAnalytics()}
  else if(kind==='settings'){clearTimeout(liveTimer);renderSettings()}
  else{clearTimeout(liveTimer);loadList(false)}
}
document.querySelectorAll('.tabs button').forEach(b=>b.onclick=()=>{
  document.querySelectorAll('.tabs button').forEach(x=>x.classList.remove('on'));
  b.classList.add('on');kind=b.dataset.k;show();
});
loadStatus();setInterval(loadStatus,10000);show();
</script></body></html>"""
