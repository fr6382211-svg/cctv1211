"""Halaman Telegram Mini App Live Video Ultra-Smooth Tanpa Delay (/tg-live) v16.1.
Dibuka langsung di dalam aplikasi Telegram lewat tombol web_app (Telegram Mini App):
- WebRTC langsung (playoutDelayHint=0, jitterBufferTarget=0) -> <300ms, 25-30 FPS, suara live otomatis!
- Instant 25fps MJPEG preview & fallback + audio live anti-delay (/api/audio/live.mp3)
- Tanpa layar login (token HMAC 24 jam tertanam aman dari Bot Telegram)
- Kontrol cepat PTZ, Sirine, Lampu EZVIZ, dan HUD Profil Orang AI (v16.0)"""
from __future__ import annotations


def render_tg_live_html() -> str:
    return """<!doctype html>
<html lang="id">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1,user-scalable=no,viewport-fit=cover" />
  <title>CCTV Satpam Live · Telegram Mini App</title>
  <script src="https://telegram.org/js/telegram-web-app.js"></script>
  <style>
    * { box-sizing: border-box; -webkit-tap-highlight-color: transparent; }
    body { margin: 0; background: #020617; color: #f8fafc; font-family: system-ui, -apple-system, sans-serif; padding-bottom: env(safe-area-inset-bottom, 12px); }
    .top { display: flex; align-items: center; justify-content: space-between; padding: 10px 12px; background: #0f172a; border-bottom: 1px solid rgba(255,255,255,.08); }
    .title { font-weight: 800; font-size: 14px; display: flex; align-items: center; gap: 6px; }
    .pill { font-size: 11px; font-weight: 700; padding: 3px 8px; border-radius: 999px; background: rgba(16,185,129,.2); color: #6ee7b7; border: 1px solid rgba(16,185,129,.35); }
    .stage { position: relative; width: 100%; aspect-ratio: 16/9; background: #000; overflow: hidden; }
    video, img { width: 100%; height: 100%; object-fit: contain; display: block; }
    .hidden { display: none !important; }
    .overlay { position: absolute; top: 8px; left: 8px; right: 8px; display: flex; justify-content: space-between; pointer-events: none; }
    .badge { pointer-events: auto; font-size: 11px; font-weight: 700; padding: 4px 8px; border-radius: 8px; background: rgba(0,0,0,.72); border: 1px solid rgba(255,255,255,.15); color: #fff; }
    .panel { padding: 10px 12px; display: flex; flex-direction: column; gap: 10px; }
    .row { display: grid; grid-template-columns: repeat(2, 1fr); gap: 8px; }
    .row4 { display: grid; grid-template-columns: repeat(5, 1fr); gap: 6px; }
    button { border: 1px solid rgba(255,255,255,.12); background: #1e293b; color: #f8fafc; border-radius: 12px; padding: 10px 8px; font-size: 12px; font-weight: 700; cursor: pointer; }
    button:active { transform: scale(.97); }
    .btn-green { background: rgba(16,185,129,.22); border-color: rgba(16,185,129,.45); color: #6ee7b7; }
    .btn-red { background: rgba(244,63,94,.22); border-color: rgba(244,63,94,.5); color: #fda4af; }
    .btn-red.active { background: #e11d48; color: #fff; }
    .btn-amber { background: rgba(245,158,11,.22); border-color: rgba(245,158,11,.45); color: #fde68a; }
    .card { background: #0f172a; border: 1px solid rgba(255,255,255,.09); border-radius: 14px; padding: 10px 12px; font-size: 12px; line-height: 1.45; }
    .muted { color: #94a3b8; font-size: 11px; }
    .toast { position: fixed; bottom: 16px; left: 50%; transform: translateX(-50%); background: rgba(15,23,42,.95); border: 1px solid rgba(255,255,255,.18); padding: 8px 14px; border-radius: 999px; font-size: 12px; font-weight: 700; z-index: 99; }
  </style>
</head>
<body>
  <div class="top">
    <div class="title">🛡️ CCTV Live Smooth</div>
    <span id="modePill" class="pill">Menyambung...</span>
  </div>
  <div class="stage">
    <video id="vid" autoplay playsinline class="hidden"></video>
    <img id="mjpeg" alt="Live CCTV" />
    <audio id="aud" autoplay class="hidden"></audio>
    <div class="overlay">
      <span id="fpsBadge" class="badge">LIVE</span>
      <button id="muteBtn" class="badge" onclick="toggleAudio()">🔊 Suara ON</button>
    </div>
  </div>
  <div class="panel">
    <div class="row">
      <button id="siagaBtn" class="btn-amber" onclick="toggleSiaga()">🛡️ Mode Siaga: OFF</button>
      <button id="sirenBtn" class="btn-red" onclick="toggleSiren()">🚨 Sirine Darurat</button>
    </div>
    <div class="row">
      <button id="lightBtn" class="btn-amber" onclick="toggleLight()">💡 Lampu CCTV</button>
      <button class="btn-green" onclick="analyzeNow()">🕵️ Analisa Orang</button>
    </div>
    <div class="row4">
      <button onclick="ptz('left')">⬅️</button>
      <button onclick="ptz('up')">⬆️</button>
      <button class="btn-red" onclick="ptzStop()">⏹️</button>
      <button onclick="ptz('down')">⬇️</button>
      <button onclick="ptz('right')">➡️</button>
    </div>
    <div id="presetWrap" class="card hidden">
      <div style="font-weight:800;margin-bottom:6px">📍 Posisi Tersimpan (1-Klik)</div>
      <div id="presetBtns" style="display:flex;flex-wrap:wrap;gap:6px"></div>
    </div>
    <div id="personCard" class="card">
      <div style="font-weight:800;margin-bottom:4px">🕵️ Profil Orang &amp; Gerak-Gerik</div>
      <div id="personBody" class="muted">Memantau kamera secara real-time...</div>
    </div>
  </div>
  <div id="toast" class="toast hidden"></div>

  <script>
    const tg = window.Telegram && window.Telegram.WebApp;
    if (tg) { try { tg.ready(); tg.expand(); } catch {} }
    const params = new URLSearchParams(location.search);
    const TOK = params.get('access_token') || '';
    const hdr = TOK ? { 'Authorization': 'Bearer ' + TOK } : {};
    const qTok = TOK ? 'access_token=' + encodeURIComponent(TOK) : '';
    const vid = document.getElementById('vid');
    const mjpeg = document.getElementById('mjpeg');
    const aud = document.getElementById('aud');
    const modePill = document.getElementById('modePill');
    const fpsBadge = document.getElementById('fpsBadge');
    const muteBtn = document.getElementById('muteBtn');
    const sirenBtn = document.getElementById('sirenBtn');
    const siagaBtn = document.getElementById('siagaBtn');
    const lightBtn = document.getElementById('lightBtn');
    const presetWrap = document.getElementById('presetWrap');
    const presetBtns = document.getElementById('presetBtns');
    const personBody = document.getElementById('personBody');
    let pc = null, webrtcOn = false, muted = false, sirenActive = false, siagaActive = false, lightActive = false;

    function showToast(msg) {
      const el = document.getElementById('toast');
      el.textContent = msg; el.classList.remove('hidden');
      clearTimeout(window._tt); window._tt = setTimeout(() => el.classList.add('hidden'), 2600);
    }
    function api(path, opt = {}) {
      const h = Object.assign({}, hdr, opt.headers || {});
      return fetch(path, Object.assign({}, opt, { headers: h }));
    }
    function startMjpeg() {
      if (webrtcOn) return;
      mjpeg.classList.remove('hidden');
      vid.classList.add('hidden');
      mjpeg.src = '/api/live.mjpeg?' + qTok + '&t=' + Date.now();
      modePill.textContent = '⚡ Smooth 25fps';
      if (!muted) {
        aud.src = '/api/audio/live.mp3?' + qTok + '&t=' + Date.now();
        aud.play().catch(() => {});
      }
    }
    aud.ontimeupdate = () => {
      try {
        if (!webrtcOn && !muted && aud.buffered.length) {
          const end = aud.buffered.end(aud.buffered.length - 1);
          if (end - aud.currentTime > 1.2) aud.currentTime = Math.max(0, end - 0.15);
        }
      } catch {}
    };
    async function startWebRTC() {
      if (pc) { try { pc.close(); } catch {} pc = null; }
      webrtcOn = false;
      startMjpeg();
      try {
        const conn = new RTCPeerConnection({ iceServers: [{ urls: 'stun:stun.l.google.com:19302' }] });
        pc = conn;
        conn.addTransceiver('video', { direction: 'recvonly' });
        conn.addTransceiver('audio', { direction: 'recvonly' });
        conn.ontrack = (ev) => {
          try {
            if (ev.receiver && 'playoutDelayHint' in ev.receiver) ev.receiver.playoutDelayHint = 0;
            if (ev.receiver && 'jitterBufferTarget' in ev.receiver) ev.receiver.jitterBufferTarget = 0;
          } catch {}
          if (ev.streams[0]) {
            if (vid.srcObject !== ev.streams[0]) vid.srcObject = ev.streams[0];
            vid.muted = muted;
            const promote = () => {
              if (vid.videoWidth > 0) {
                webrtcOn = true;
                vid.classList.remove('hidden');
                mjpeg.classList.add('hidden');
                mjpeg.src = '';
                aud.src = '';
                modePill.textContent = '🟢 WebRTC Tanpa Delay';
              }
            };
            vid.onloadeddata = promote;
            vid.onplaying = promote;
            vid.play().catch((e) => { if (e && e.name === 'NotAllowedError') { vid.muted = true; vid.play().catch(() => {}); } });
          }
        };
        const offer = await conn.createOffer();
        await conn.setLocalDescription(offer);
        await new Promise((res) => {
          if (conn.iceGatheringState === 'complete') return res();
          const f = () => { if (conn.iceGatheringState === 'complete') { conn.removeEventListener('icegatheringstatechange', f); res(); } };
          conn.addEventListener('icegatheringstatechange', f);
          setTimeout(res, 1400);
        });
        const r = await api('/api/webrtc/offer', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ sdp: conn.localDescription.sdp, mode: 'view' }),
        });
        if (r.ok) {
          const d = await r.json();
          if (d.sdp) await conn.setRemoteDescription({ type: 'answer', sdp: d.sdp });
        }
      } catch {}
    }
    function toggleAudio() {
      muted = !muted;
      muteBtn.textContent = muted ? '🔇 Suara OFF' : '🔊 Suara ON';
      if (webrtcOn) { vid.muted = muted; if (!muted) vid.play().catch(() => {}); }
      else if (muted) { aud.pause(); aud.src = ''; }
      else { aud.src = '/api/audio/live.mp3?' + qTok + '&t=' + Date.now(); aud.play().catch(() => {}); }
    }
    function reconnect() { showToast('Menyambung ulang WebRTC...'); startWebRTC(); }
    async function ptz(dir) {
      await api('/api/ptz/move', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ direction: dir }) });
      showToast('PTZ: ' + dir);
    }
    async function ptzStop() { await api('/api/ptz/stop', { method: 'POST' }); showToast('PTZ berhenti'); }
    async function gotoPreset(id, name) {
      const r = await api('/api/ptz/presets/goto', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ preset_id: id }) });
      const d = await r.json().catch(() => ({}));
      showToast(d.message || d.error || ('Menuju ' + name));
    }
    async function toggleSiaga() {
      const next = !siagaActive;
      await api('/api/alarm', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ enabled: next }) });
      showToast(next ? '🛡️ Mode Siaga AKTIF!' : '🔓 Mode Siaga dimatikan');
      pollStatus();
    }
    async function toggleSiren() {
      if (sirenActive) {
        await api('/api/siren/stop', { method: 'POST' });
        showToast('Sirine dimatikan');
      } else {
        await api('/api/siren/trigger', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ reason: 'Manual dari Telegram Live', turn_on_light: true }) });
        showToast('🚨 Sirine diaktifkan!');
      }
      pollStatus();
    }
    async function toggleLight() {
      const next = !lightActive;
      const r = await api('/api/camera/light', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ on: next }) });
      const d = await r.json().catch(() => ({}));
      showToast(d.message || (next ? 'Lampu ON' : 'Lampu OFF'));
      pollStatus();
    }
    async function analyzeNow() {
      showToast('🕵️ Menganalisa orang live...');
      const r = await api('/api/person/analyze-now', { method: 'POST' });
      const d = await r.json().catch(() => ({}));
      if (d.found && d.profile) renderPerson(d.profile, d.summary || '');
      else showToast(d.message || 'Area kosong / aman');
    }
    const esc = (v) => String(v ?? '').replace(/[&<>"']/g, (c) => '&#' + c.charCodeAt(0) + ';');
    function renderPerson(p, summary = '') {
      if (!p || !p.activity) return;
      personBody.className = '';
      personBody.innerHTML =
        '<div><b>Status:</b> ' + esc(p.danger_verdict || 'AMAN') + ' (' + Number(p.threat_score || 0) + '/100) · ' + esc(p.identity_label || 'Belum teridentifikasi') + '</div>' +
        '<div><b>Sedang Apa:</b> ' + esc(p.activity) + '</div>' +
        '<div><b>Pakaian:</b> ' + esc(p.clothing || '-') + '</div>' +
        '<div><b>Ciri-Ciri:</b> ' + esc(p.traits || '-') + '</div>' +
        '<div><b>Gerak-Gerik:</b> ' + esc(p.behavior || '-') + '</div>' +
        (summary ? '<div style="margin-top:4px;color:#6ee7b7">🤖 ' + esc(summary) + '</div>' : '');
    }
    async function pollStatus() {
      try {
        const r = await api('/api/status');
        if (!r.ok) return;
        const st = await r.json();
        fpsBadge.textContent = (st.detector_online ? '🟢 ' : '🔴 ') + (st.fps || 0) + ' FPS';
        sirenActive = !!(st.siren_active || (st.siren && st.siren.active));
        siagaActive = !!st.instant_alarm;
        lightActive = !!(st.siren && st.siren.light_active);
        siagaBtn.classList.toggle('btn-red', siagaActive);
        siagaBtn.classList.toggle('active', siagaActive);
        siagaBtn.textContent = siagaActive ? '🛡️ Siaga: AKTIF' : '🛡️ Mode Siaga: OFF';
        sirenBtn.classList.toggle('active', sirenActive);
        sirenBtn.textContent = sirenActive ? '🛑 MATIKAN SIRINE' : '🚨 Sirine Darurat';
        lightBtn.textContent = lightActive ? '🌑 Matikan Lampu' : '💡 Lampu CCTV';
        if (Array.isArray(st.ptz_presets) && st.ptz_presets.length) {
          presetWrap.classList.remove('hidden');
          presetBtns.replaceChildren(...st.ptz_presets.map((p) => {
            const b = document.createElement('button');
            b.style.cssText = 'padding:6px 10px;font-size:11px';
            b.textContent = (p.is_home ? '🏠 ' : '📍 ') + p.name;
            b.onclick = () => gotoPreset(p.id, p.name);
            return b;
          }));
        }
        if (st.latest_person && st.latest_person.activity) renderPerson(st.latest_person);
      } catch {}
    }
    startWebRTC();
    pollStatus();
    setInterval(pollStatus, 3500);
  </script>
</body>
</html>"""
