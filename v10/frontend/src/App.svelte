<script lang="ts">
  import { onMount, onDestroy } from 'svelte';
  import {
    Video, Shield, ShieldAlert, BellRing, Lightbulb, Mic, MicOff, Volume2, VolumeX,
    EyeOff, Camera, Maximize2, PictureInPicture2, ArrowUp, ArrowDown, ArrowLeft, ArrowRight,
    Square, Activity, FileText, Film, Car, Users, Settings, LogOut, RefreshCw,
    Download, Search, CheckCircle2, AlertTriangle, HardDrive, Wifi, WifiOff,
    Radio, Sparkles, Compass, Clock, Lock, Server, Play, X
  } from 'lucide-svelte';
  import {
    apiFetch, clearSession, getApiBase, getLanUrl, getRemoteUrl, getSession,
    NEEDS_SERVER_URL, isUsingRemote, mediaUrl, saveDualUrls, saveSession, setActiveApiBase
  } from './lib/api';

  type Tab = 'live' | 'events' | 'records' | 'plates' | 'settings';

  /** Tanggal menurut jam perangkat (toISOString memakai UTC: di Indonesia sebelum jam 7 pagi hasilnya masih kemarin). */
  function localDay(d = new Date()): string {
    return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
  }

  // --- Auth & Navigation ---
  let session = $state(getSession());
  let tab = $state<Tab>('live');
  let loginEmail = $state('admin@cctv.local');
  let loginPassword = $state('');
  let loginError = $state('');
  let loginBusy = $state(false);
  let lanInput = $state(getLanUrl());
  let remoteInput = $state(getRemoteUrl());

  // --- Toast ---
  let toast = $state<{ msg: string; kind: 'ok' | 'err' | 'info' } | null>(null);
  let toastTimer: any = null;
  function notify(msg: string, kind: 'ok' | 'err' | 'info' = 'info') {
    toast = { msg, kind };
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => (toast = null), 3400);
  }

  // --- Live Video & Audio ---
  let videoEl = $state<HTMLVideoElement | null>(null);
  let streamMode = $state<'webrtc' | 'mjpeg' | 'connecting'>('connecting');
  let audioMuted = $state(false); // Default unmute sesuai permintaan user
  let pc: RTCPeerConnection | null = null;
  let liveStream: MediaStream | null = null;
  let driftTimer: any = null;
  let mjpegKey = $state(Date.now());
  let talking = $state(false);
  let mediaRecorder: MediaRecorder | null = null;
  let talkChunks: Blob[] = [];
  let mjpegAudioEl = $state<HTMLAudioElement | null>(null);

  // --- Core Data ---
  let status = $state<any>(null);
  let events = $state<any[]>([]);
  let plates = $state<any[]>([]);
  let faces = $state<any[]>([]);
  let presets = $state<any[]>([]);
  let recordings = $state<any[]>([]);
  let latestPerson = $state<any>(null);
  let eventFilter = $state<'all' | 'sus' | 'person' | 'motion'>('all');
  let eventSearch = $state('');
  let plateSearch = $state('');
  let reportDate = $state(localDay());
  let previewPhoto = $state<string | null>(null);
  let busyAction = $state('');

  // --- Settings Form ---
  let dailyEnabled = $state(true);
  let dailyTime = $state('06:00');
  let savingSettings = $state(false);
  let settingsTouched = false;
  let newPresetName = $state('');
  let newPresetHome = $state(false);
  let newFaceName = $state('');

  let pollTimer: any = null;
  const isAdmin = $derived(session?.role === 'admin');

  // --- Filtered lists ---
  const filteredEvents = $derived.by(() => {
    const q = eventSearch.trim().toLowerCase();
    return events.filter((e) => {
      if (eventFilter === 'sus' && !e.suspicious) return false;
      if (eventFilter === 'person' && e.category !== 'person') return false;
      if (eventFilter === 'motion' && e.category !== 'motion') return false;
      if (q) {
        const hay = `${e.label || ''} ${e.ai_summary || ''} ${e.plate_number || ''} ${e.ts || ''}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  });

  const filteredPlates = $derived.by(() => {
    const q = plateSearch.trim().toUpperCase();
    if (!q) return plates;
    return plates.filter((p) => String(p.plate || '').toUpperCase().includes(q) || String(p.vehicle_type || '').toUpperCase().includes(q));
  });

  // --- Auth ---
  async function doLogin(e?: Event) {
    e?.preventDefault();
    loginError = '';
    loginBusy = true;
    try {
      if (NEEDS_SERVER_URL) saveDualUrls(lanInput, remoteInput);
      const r = await apiFetch('/api/auth/login', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ email: loginEmail.trim(), password: loginPassword }),
        timeoutMs: 15000,
        retryOnTimeout: true,
      });
      const d = await r.json().catch(() => ({}));
      if (!r.ok || !d.access_token) {
        loginError = d.detail || 'Email atau password salah.';
        return;
      }
      saveSession({ access_token: d.access_token, refresh_token: d.refresh_token || '', email: d.email, role: d.role });
      session = getSession();
      loginPassword = '';
      bootDashboard();
    } catch (err: any) {
      loginError = `Gagal terhubung ke server (${getApiBase() || 'lokal'}).`;
    } finally {
      loginBusy = false;
    }
  }

  function doLogout() {
    stopWebRTC();
    clearInterval(pollTimer);
    clearSession();
    session = null;
  }

  // --- WebRTC Anti-Delay + Auto-Fallback MJPEG ---
  function stopWebRTC() {
    clearInterval(driftTimer);
    driftTimer = null;
    if (pc) {
      try { pc.close(); } catch {}
      pc = null;
    }
    liveStream = null;
  }

  // Elemen <video> dibuat ulang setiap kali kembali ke tab Live: sambungkan lagi ke siaran yang masih berjalan
  $effect(() => {
    const el = videoEl;
    if (!el || !liveStream || el.srcObject === liveStream) return;
    el.srcObject = liveStream;
    el.muted = audioMuted;
    el.play().catch(() => {});
  });

  /** Lompat ke ujung siaran bila gambar/suara tertinggal lebih dari 0,6 detik. */
  function catchUpLiveAudioDrift() {
    if (!videoEl || videoEl.paused || !videoEl.buffered.length) return;
    const end = videoEl.buffered.end(videoEl.buffered.length - 1);
    if (end - videoEl.currentTime > 0.6) videoEl.currentTime = Math.max(0, end - 0.12);
  }

  async function startWebRTC() {
    stopWebRTC();
    streamMode = 'connecting';
    try {
      const peer = new RTCPeerConnection({
        iceServers: [{ urls: 'stun:stun.l.google.com:19302' }],
      });
      pc = peer;
      peer.addTransceiver('video', { direction: 'recvonly' });
      peer.addTransceiver('audio', { direction: 'recvonly' });

      peer.ontrack = (ev) => {
        if (pc !== peer) return;
        liveStream = ev.streams[0] ?? null;
        if (videoEl && ev.streams[0]) {
          // ontrack terpanggil dua kali (video & audio) untuk siaran yang sama
          if (videoEl.srcObject !== ev.streams[0]) videoEl.srcObject = ev.streams[0];
          videoEl.muted = audioMuted;
          try {
            const rec = ev.receiver as any;
            if (rec && 'playoutDelayHint' in rec) rec.playoutDelayHint = 0;
            if (rec && 'jitterBufferTarget' in rec) rec.jitterBufferTarget = 0;
          } catch {}
          videoEl.play().catch((err) => {
            // Hanya bila browser melarang suara otomatis: bisukan dulu lalu putar
            if (videoEl && err?.name === 'NotAllowedError') {
              audioMuted = true;
              videoEl.muted = true;
              videoEl.play().catch(() => {});
            }
          });
          streamMode = 'webrtc';
        }
      };

      peer.oniceconnectionstatechange = () => {
        if (pc !== peer) return;
        // 'disconnected' sering pulih sendiri dalam beberapa detik; hanya 'failed' yang benar-benar putus
        if (peer.iceConnectionState === 'failed') {
          stopWebRTC();
          streamMode = 'mjpeg';
          mjpegKey = Date.now();
        }
      };

      const offer = await peer.createOffer();
      await peer.setLocalDescription(offer);
      // go2rtc tidak menerima kandidat susulan, jadi tunggu sebentar sampai alamat jaringan terkumpul
      await new Promise<void>((done) => {
        if (peer.iceGatheringState === 'complete') return done();
        const t = setTimeout(done, 1200);
        peer.addEventListener('icegatheringstatechange', () => {
          if (peer.iceGatheringState === 'complete') { clearTimeout(t); done(); }
        });
      });
      if (pc !== peer) return;

      const r = await apiFetch('/api/webrtc/offer', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ sdp: peer.localDescription?.sdp || offer.sdp, mode: 'view' }),
        timeoutMs: 9000,
      });
      if (!r.ok) throw new Error('WebRTC unavailable');
      const ans = await r.json();
      if (!ans?.sdp) throw new Error('Empty SDP');
      if (pc !== peer) return;
      await peer.setRemoteDescription({ type: ans.type || 'answer', sdp: ans.sdp });

      // Live-edge drift guard (jaga anti-delay)
      driftTimer = setInterval(catchUpLiveAudioDrift, 2500);
    } catch {
      stopWebRTC();
      streamMode = 'mjpeg';
      mjpegKey = Date.now();
    }
  }

  function toggleMute() {
    audioMuted = !audioMuted;
    if (mjpegAudioEl && !audioMuted) mjpegAudioEl.play().catch(() => {});
    if (videoEl) {
      videoEl.muted = audioMuted;
      if (!audioMuted) videoEl.play().catch(() => {});
    }
  }

  function toggleFullscreen() {
    const el = videoEl?.parentElement;
    if (!el) return;
    if (document.fullscreenElement) document.exitFullscreen().catch(() => {});
    else el.requestFullscreen?.().catch(() => {});
  }

  function enterPiP() {
    if (window.AndroidBridge?.enterPiP) {
      window.AndroidBridge.enterPiP();
      return;
    }
    if (videoEl && (videoEl as any).requestPictureInPicture) {
      (videoEl as any).requestPictureInPicture().catch(() => {});
    }
  }

  // --- Data Fetchers ---
  async function refreshStatus() {
    try {
      const r = await apiFetch('/api/status');
      if (r.ok) {
        status = await r.json();
        // Jangan menimpa isian yang sedang diubah di tab Atur
        if (!settingsTouched) {
          if (status?.notify?.daily_report_time) dailyTime = status.notify.daily_report_time;
          if (status?.notify?.daily_report_enabled !== undefined) dailyEnabled = !!status.notify.daily_report_enabled;
        }
      }
    } catch {}
  }

  async function refreshLiveSide() {
    try {
      const [evR, plR, prR, psR] = await Promise.all([
        apiFetch('/api/events?limit=100'),
        apiFetch('/api/plates?limit=300'),
        apiFetch('/api/person/latest'),
        apiFetch('/api/ptz/presets'),
      ]);
      if (evR.ok) events = (await evR.json()).events || [];
      if (plR.ok) plates = (await plR.json()).plates || [];
      if (prR.ok) latestPerson = await prR.json();
      if (psR.ok) presets = (await psR.json()).presets || [];
    } catch {}
  }

  async function refreshExtra() {
    try {
      const [recR, fcR] = await Promise.all([
        apiFetch('/api/recordings/local?limit=60'),
        apiFetch('/api/faces'),
      ]);
      if (recR.ok) recordings = (await recR.json()).files || [];
      if (fcR.ok) faces = (await fcR.json()).faces || [];
    } catch {}
  }

  function bootDashboard() {
    refreshStatus();
    refreshLiveSide();
    refreshExtra();
    setTimeout(() => startWebRTC(), 150);
    clearInterval(pollTimer);
    pollTimer = setInterval(() => {
      refreshStatus();
      if (tab === 'live' || tab === 'events') refreshLiveSide();
    }, 5000);
  }

  // --- Quick Actions ---
  async function postAction(path: string, body: any, okMsg: string, key = '', method = 'POST'): Promise<boolean> {
    busyAction = key || path;
    try {
      const r = await apiFetch(path, {
        method,
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
      });
      const d = await r.json().catch(() => ({}));
      if (r.ok && d.ok !== false) {
        notify(d.message || okMsg, 'ok');
        await refreshStatus();
        return true;
      }
      const why = typeof d.detail === 'string' ? d.detail : d.message || d.error;
      notify(why || 'Gagal menjalankan perintah', 'err');
    } catch {
      notify('Koneksi ke server terputus', 'err');
    } finally {
      busyAction = '';
    }
    return false;
  }

  async function savePreset() {
    const name = newPresetName.trim();
    if (!name) return notify('Isi nama posisi dulu', 'info');
    if (await postAction('/api/ptz/presets/save', { name, is_home: newPresetHome }, `Posisi ${name} disimpan`, 'preset-save')) {
      newPresetName = '';
      newPresetHome = false;
      refreshLiveSide();
    }
  }

  async function registerFace() {
    const name = newFaceName.trim();
    if (!name) return notify('Isi nama anggota keluarga dulu', 'info');
    if (await postAction('/api/faces/register', { name }, `Wajah ${name} didaftarkan`, 'face-add')) {
      newFaceName = '';
      refreshExtra();
    }
  }

  async function deleteFace(f: any) {
    if (await postAction(`/api/faces/${f.id}`, {}, `Wajah ${f.name} dihapus`, `face-${f.id}`, 'DELETE')) refreshExtra();
  }

  async function openTab(id: Tab) {
    tab = id;
    settingsTouched = false;
    if (id === 'records' || id === 'plates') {
      refreshExtra();
      refreshLiveSide();
    }
  }

  /** Foto kejadian; photo_path berisi "foto/<nama>.jpg". */
  function eventPhoto(ev: any): string {
    return mediaUrl(`/api/media/${ev.photo_path}`);
  }

  async function toggleSiaga() {
    const next = !status?.instant_alarm;
    await postAction('/api/alarm', { enabled: next }, next ? 'Mode Siaga AKTIF' : 'Mode Siaga DIMATIKAN', 'siaga');
  }

  async function toggleSiren() {
    const active = !!(status?.siren_active || status?.siren?.active);
    if (active) {
      window.AndroidBridge?.stopAlarmSound?.();
      await postAction('/api/siren/stop', {}, 'Sirine dihentikan', 'siren');
    } else {
      await postAction('/api/siren/trigger', { reason: 'Pemicu Manual Web/APK' }, 'Sirine dibunyikan!', 'siren');
    }
  }

  async function toggleLight() {
    const on = !status?.siren?.light_active;
    await postAction('/api/camera/light', { on }, on ? 'Lampu sorot NYALA' : 'Lampu sorot MATI', 'light');
  }

  async function togglePrivacy() {
    const next = !status?.privacy_mode;
    await postAction('/api/privacy', { enabled: next }, next ? 'Mode Privasi AKTIF' : 'Mode Privasi MATI', 'privacy');
  }

  async function movePTZ(direction: string) {
    await postAction('/api/ptz/move', { direction, speed: 0.45, duration: 0.35 }, `PTZ ${direction}`, `ptz-${direction}`);
  }

  async function stopPTZ() {
    await postAction('/api/ptz/stop', {}, 'PTZ berhenti', 'ptz-stop');
  }

  async function gotoPreset(name: string) {
    await postAction('/api/ptz/presets/goto', { name }, `Kamera menuju preset ${name}`, `preset-${name}`);
  }

  async function toggleTalk() {
    if (talking) {
      talking = false;
      try { mediaRecorder?.stop(); } catch {}
      return;
    }
    try {
      if (window.AndroidBridge?.hasMicPermission && !window.AndroidBridge.hasMicPermission()) {
        window.AndroidBridge.requestMicPermission?.();
        notify('Izinkan mikrofon di HP lalu tekan lagi', 'info');
        return;
      }
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      talkChunks = [];
      const mr = new MediaRecorder(stream);
      mediaRecorder = mr;
      mr.ondataavailable = (e) => { if (e.data.size > 0) talkChunks.push(e.data); };
      mr.onstop = async () => {
        stream.getTracks().forEach((t) => t.stop());
        const blob = new Blob(talkChunks, { type: mr.mimeType || 'audio/webm' });
        try {
          const r = await apiFetch('/api/audio/talk-clip', { method: 'POST', body: blob, headers: { 'Content-Type': blob.type } });
          const d = await r.json().catch(() => ({}));
          if (r.ok && d.ok !== false) notify(d.message || 'Suara terkirim ke speaker CCTV', 'ok');
          else notify(d.detail || d.message || 'Gagal kirim suara ke kamera', 'err');
        } catch {
          notify('Gagal unggah audio', 'err');
        }
      };
      mr.start();
      talking = true;
      notify('Sedang merekam suara... tekan lagi untuk kirim', 'info');
    } catch {
      notify('Mikrofon tidak tersedia / izin ditolak', 'err');
    }
  }

  async function saveSettings() {
    savingSettings = true;
    try {
      if (NEEDS_SERVER_URL) saveDualUrls(lanInput, remoteInput);
      const r = await apiFetch('/api/config/notify', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          daily_report_enabled: dailyEnabled,
          daily_report_time: dailyTime || '06:00',
        }),
      });
      if (r.ok) {
        notify('Pengaturan disimpan!', 'ok');
        settingsTouched = false;
      } else notify('Gagal menyimpan pengaturan', 'err');
    } catch {
      notify('Koneksi ke server terputus', 'err');
    } finally {
      savingSettings = false;
    }
  }

  function onSessionExpired() {
    if (!session) return;
    doLogout();
    loginError = 'Sesi berakhir, silakan login ulang.';
  }

  onMount(() => {
    window.addEventListener('cctv-session-expired', onSessionExpired);
    if (session) bootDashboard();
  });

  onDestroy(() => {
    window.removeEventListener('cctv-session-expired', onSessionExpired);
    stopWebRTC();
    clearInterval(pollTimer);
    clearTimeout(toastTimer);
  });

  const navItems: { id: Tab; label: string; icon: any }[] = [
    { id: 'live', label: 'Live', icon: Video },
    { id: 'events', label: 'Kejadian', icon: Activity },
    { id: 'records', label: 'PDF & Klip', icon: FileText },
    { id: 'plates', label: 'Plat & AI', icon: Car },
    { id: 'settings', label: 'Atur', icon: Settings },
  ];
</script>

<!-- TOAST -->
{#if toast}
  <div class="fixed top-4 left-1/2 -translate-x-1/2 z-50 px-4 py-2.5 rounded-2xl text-xs font-bold shadow-2xl border flex items-center gap-2 backdrop-blur-xl
    {toast.kind === 'ok' ? 'bg-emerald-950/90 border-emerald-400/50 text-emerald-100' : toast.kind === 'err' ? 'bg-rose-950/90 border-rose-400/50 text-rose-100' : 'bg-slate-900/95 border-cyan-400/40 text-cyan-100'}">
    {#if toast.kind === 'ok'}<CheckCircle2 size={15} />{:else if toast.kind === 'err'}<AlertTriangle size={15} />{:else}<Sparkles size={15} />{/if}
    <span>{toast.msg}</span>
  </div>
{/if}

<!-- PHOTO MODAL -->
{#if previewPhoto}
  <div class="fixed inset-0 z-50 bg-black/85 backdrop-blur-md flex items-center justify-center p-4" onclick={() => (previewPhoto = null)} role="presentation">
    <div class="relative max-w-3xl w-full">
      <button onclick={() => (previewPhoto = null)} class="absolute -top-11 right-0 p-2 rounded-full bg-white/10 text-white"><X size={20} /></button>
      <img src={previewPhoto} alt="Snapshot CCTV" class="w-full rounded-2xl border border-white/15 shadow-2xl" />
    </div>
  </div>
{/if}

{#if !session}
  <!-- LOGIN SCREEN -->
  <div class="min-h-screen cmd-bg flex items-center justify-center p-5 pt-safe pb-safe">
    <form onsubmit={doLogin} class="glass-card w-full max-w-sm rounded-3xl p-6 space-y-5">
      <div class="flex items-center gap-3">
        <div class="w-12 h-12 rounded-2xl bg-gradient-to-br from-emerald-400 to-cyan-500 flex items-center justify-center text-slate-950 shadow-lg shadow-emerald-500/25">
          <Shield size={26} />
        </div>
        <div>
          <h1 class="text-lg font-black tracking-tight text-white">CCTV Satpam <span class="text-emerald-400">v20</span></h1>
          <p class="text-xs text-slate-400">Dark Command Center · Realtime AI</p>
        </div>
      </div>

      {#if loginError}
        <div class="p-3 rounded-xl bg-rose-500/15 border border-rose-500/40 text-rose-200 text-xs font-medium">{loginError}</div>
      {/if}

      <div class="space-y-3">
        <div>
          <label class="text-[11px] font-bold text-slate-400 uppercase tracking-wider">Email</label>
          <input bind:value={loginEmail} type="email" required class="mt-1 w-full px-3.5 py-3 rounded-xl bg-slate-950/80 border border-white/10 text-sm text-white focus:border-emerald-400 focus:outline-none" />
        </div>
        <div>
          <label class="text-[11px] font-bold text-slate-400 uppercase tracking-wider">Password</label>
          <input bind:value={loginPassword} type="password" required placeholder="Masukkan password..." class="mt-1 w-full px-3.5 py-3 rounded-xl bg-slate-950/80 border border-white/10 text-sm text-white focus:border-emerald-400 focus:outline-none" />
        </div>
      </div>

      {#if NEEDS_SERVER_URL}
        <div class="p-3 rounded-2xl bg-slate-950/60 border border-white/10 space-y-2">
          <div class="text-[11px] font-bold text-slate-400 flex items-center gap-1.5"><Server size={12} /> Alamat Server CCTV</div>
          <input bind:value={lanInput} placeholder="http://192.168.1.11:8000" class="w-full px-3 py-2 rounded-lg bg-slate-900 border border-white/10 text-xs text-slate-200" />
          <input bind:value={remoteInput} placeholder="URL Remote Tunnel (opsional)" class="w-full px-3 py-2 rounded-lg bg-slate-900 border border-white/10 text-xs text-slate-200" />
        </div>
      {/if}

      <button type="submit" disabled={loginBusy} class="thumb-btn w-full rounded-2xl bg-gradient-to-r from-emerald-500 to-cyan-500 text-slate-950 font-black text-sm shadow-lg shadow-emerald-500/25 disabled:opacity-50">
        {loginBusy ? 'Menghubungkan...' : 'Masuk Command Center'}
      </button>
    </form>
  </div>
{:else}
  <!-- MAIN NVR SHELL: Desktop Left Sidebar + Mobile Bottom Nav -->
  <div class="min-h-screen cmd-bg text-slate-100 flex flex-col lg:flex-row">
    <!-- DESKTOP LEFT SIDEBAR (ala NVR Profesional) -->
    <aside class="hidden lg:flex lg:flex-col lg:w-64 lg:shrink-0 glass-nav border-r p-4 justify-between sticky top-0 h-screen">
      <div class="space-y-6">
        <div class="flex items-center gap-3 px-2">
          <div class="w-10 h-10 rounded-xl bg-gradient-to-br from-emerald-400 to-cyan-500 flex items-center justify-center text-slate-950 font-black shadow-lg shadow-emerald-500/20">
            <Shield size={22} />
          </div>
          <div>
            <div class="text-sm font-black tracking-tight text-white">CCTV Satpam</div>
            <div class="text-[11px] text-emerald-400 font-semibold">v{status?.version || '20.0'} · NVR AI</div>
          </div>
        </div>

        <nav class="space-y-1.5">
          {#each navItems as item}
            {@const Icon = item.icon}
            <button onclick={() => openTab(item.id)}
              class="w-full flex items-center gap-3 px-3.5 py-3 rounded-2xl text-sm font-bold transition
              {tab === item.id ? 'bg-emerald-500/15 text-emerald-300 border border-emerald-400/30 shadow-inner' : 'text-slate-400 hover:bg-white/5 hover:text-slate-100'}">
              <Icon size={18} />
              <span>{item.label}</span>
              {#if item.id === 'live' && status?.camera_online}
                <span class="ml-auto w-2 h-2 rounded-full bg-emerald-400 animate-pulse"></span>
              {/if}
            </button>
          {/each}
        </nav>
      </div>

      <div class="space-y-2.5">
        <a href={mediaUrl(`/api/report/daily.pdf?day=${reportDate}`)} target="_blank" rel="noopener"
          class="w-full py-2.5 px-3 rounded-xl bg-gradient-to-r from-emerald-500/20 to-cyan-500/20 border border-emerald-400/35 text-emerald-200 text-xs font-bold flex items-center justify-center gap-2 hover:from-emerald-500/30">
          <Download size={14} /> Unduh PDF 06:00
        </a>
        <div class="flex items-center justify-between px-2 pt-2 border-t border-white/10">
          <div class="min-w-0">
            <div class="text-xs font-bold text-slate-200 truncate">{session.email}</div>
            <div class="text-[10px] uppercase tracking-wider text-emerald-400 font-bold">{session.role}</div>
          </div>
          <button onclick={doLogout} class="p-2 rounded-xl bg-white/5 hover:bg-rose-500/20 text-slate-400 hover:text-rose-300" title="Keluar">
            <LogOut size={16} />
          </button>
        </div>
      </div>
    </aside>

    <!-- CONTENT AREA -->
    <div class="flex-1 flex flex-col min-w-0 pb-24 lg:pb-6">
      <!-- TOP BAR (Mobile & Desktop) -->
      <header class="sticky top-0 z-30 glass-nav border-b px-3.5 py-2.5 pt-safe flex items-center justify-between gap-2">
        <div class="flex items-center gap-2.5 min-w-0">
          <div class="lg:hidden w-8 h-8 rounded-xl bg-gradient-to-br from-emerald-400 to-cyan-500 flex items-center justify-center text-slate-950 shrink-0">
            <Shield size={17} />
          </div>
          <div class="min-w-0">
            <div class="flex items-center gap-2">
              <span class="text-sm font-black text-white truncate">{status?.camera_id || 'Kamera CCTV'}</span>
              <span class="px-2 py-0.5 rounded-full text-[10px] font-black tracking-wide
                {status?.camera_online ? 'bg-emerald-500/20 text-emerald-300 border border-emerald-400/30' : 'bg-rose-500/20 text-rose-300 border border-rose-400/30'}">
                {status?.camera_online ? '● ONLINE' : '● OFFLINE'}
              </span>
            </div>
            <div class="text-[11px] text-slate-400 flex items-center gap-2">
              <span>{streamMode === 'webrtc' ? '⚡ WebRTC HD' : streamMode === 'mjpeg' ? '📡 MJPEG Live' : '⏳ Menghubungkan...'}</span>
              <span>·</span>
              <span>{isUsingRemote() ? '🌐 Remote' : '📶 LAN'}</span>
              {#if status?.instant_alarm}
                <span class="text-rose-400 font-bold">· 🛡️ SIAGA</span>
              {/if}
            </div>
          </div>
        </div>

        <div class="flex items-center gap-1.5">
          <button onclick={() => { refreshStatus(); refreshLiveSide(); startWebRTC(); notify('Menyegarkan kamera...', 'info'); }}
            class="p-2.5 rounded-xl bg-white/5 hover:bg-white/10 text-slate-200" title="Segarkan">
            <RefreshCw size={16} />
          </button>
          <button onclick={doLogout} class="lg:hidden p-2.5 rounded-xl bg-white/5 hover:bg-rose-500/20 text-slate-300" title="Keluar">
            <LogOut size={16} />
          </button>
        </div>
      </header>

      <!-- TAB 1: LIVE CCTV (MOBILE-FIRST MODERN) -->
      {#if tab === 'live'}
        <main class="p-3 sm:p-4 max-w-6xl w-full mx-auto space-y-4">
          <!-- VIDEO PLAYER HERO -->
          <section class="glass-card rounded-3xl overflow-hidden border border-white/15">
            <div class="relative aspect-video bg-black w-full overflow-hidden">
              {#if streamMode === 'mjpeg'}
                <img src={mediaUrl(`/api/live.mjpeg?k=${mjpegKey}`)} alt="Live CCTV" class="w-full h-full object-contain bg-black" />
                {#if !audioMuted}
                  <audio bind:this={mjpegAudioEl} src={mediaUrl(`/api/audio/live.mp3?k=${mjpegKey}`)} autoplay></audio>
                {/if}
              {:else}
                <video bind:this={videoEl} autoplay playsinline muted={audioMuted} class="w-full h-full object-contain bg-black"></video>
              {/if}

              <!-- Top HUD Overlay -->
              <div class="absolute top-3 left-3 right-3 flex items-center justify-between pointer-events-none">
                <div class="px-2.5 py-1 rounded-full bg-black/65 backdrop-blur-md border border-white/15 text-[11px] font-bold flex items-center gap-1.5">
                  <span class="w-2 h-2 rounded-full bg-rose-500 animate-pulse"></span>
                  <span>LIVE</span>
                  <span class="text-slate-400">|</span>
                  <span class="text-emerald-300">{streamMode.toUpperCase()}</span>
                </div>
                {#if status?.siren_active || status?.siren?.active}
                  <div class="px-3 py-1 rounded-full bg-rose-600 text-white text-[11px] font-black animate-pulse shadow-lg">
                    🚨 SIRINE AKTIF
                  </div>
                {/if}
              </div>

              <!-- Bottom Video Controls Overlay -->
              <div class="absolute bottom-3 left-3 right-3 flex items-center justify-between gap-2">
                <div class="flex items-center gap-1.5">
                  <button onclick={toggleMute} class="p-2.5 rounded-xl bg-black/70 backdrop-blur-md border border-white/15 text-white hover:bg-emerald-500/30" title="Suara">
                    {#if audioMuted}<VolumeX size={17} class="text-rose-300" />{:else}<Volume2 size={17} class="text-emerald-300" />{/if}
                  </button>
                  <button onclick={() => { if (streamMode === 'webrtc') { stopWebRTC(); streamMode = 'mjpeg'; mjpegKey = Date.now(); } else startWebRTC(); }}
                    class="px-3 py-2 rounded-xl bg-black/70 backdrop-blur-md border border-white/15 text-[11px] font-bold text-slate-200">
                    {streamMode === 'webrtc' ? 'Ganti MJPEG' : 'Pakai WebRTC'}
                  </button>
                </div>
                <div class="flex items-center gap-1.5">
                  <a href={mediaUrl('/live.jpg')} target="_blank" rel="noopener" class="p-2.5 rounded-xl bg-black/70 backdrop-blur-md border border-white/15 text-white" title="Ambil Foto">
                    <Camera size={17} />
                  </a>
                  <button onclick={enterPiP} class="p-2.5 rounded-xl bg-black/70 backdrop-blur-md border border-white/15 text-white" title="Picture-in-Picture">
                    <PictureInPicture2 size={17} />
                  </button>
                  <button onclick={toggleFullscreen} class="p-2.5 rounded-xl bg-black/70 backdrop-blur-md border border-white/15 text-white" title="Layar Penuh">
                    <Maximize2 size={17} />
                  </button>
                </div>
              </div>
            </div>

            <!-- PRIMARY THUMB-FRIENDLY QUICK CONTROLS -->
            <div class="p-3.5 grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-2.5 bg-slate-950/60">
              <button onclick={toggleSiaga} disabled={busyAction === 'siaga'}
                class="thumb-btn rounded-2xl px-3 font-black text-xs flex items-center justify-center gap-2 border
                {status?.instant_alarm ? 'bg-rose-600 border-rose-400 text-white shadow-lg shadow-rose-600/35' : 'bg-emerald-500/15 border-emerald-400/35 text-emerald-200 hover:bg-emerald-500/25'}">
                {#if status?.instant_alarm}<ShieldAlert size={16} /> SIAGA: ON{:else}<Shield size={16} /> Mode Siaga{/if}
              </button>

              <button onclick={toggleSiren} disabled={busyAction === 'siren'}
                class="thumb-btn rounded-2xl px-3 font-black text-xs flex items-center justify-center gap-2 border
                {status?.siren_active || status?.siren?.active ? 'bg-rose-600 border-rose-300 text-white animate-pulse' : 'bg-rose-500/15 border-rose-400/30 text-rose-200 hover:bg-rose-500/25'}">
                <BellRing size={16} /> {status?.siren_active || status?.siren?.active ? 'Stop Sirine' : 'Sirine'}
              </button>

              <button onclick={toggleTalk}
                class="thumb-btn rounded-2xl px-3 font-black text-xs flex items-center justify-center gap-2 border
                {talking ? 'bg-cyan-500 border-cyan-300 text-slate-950 animate-pulse' : 'bg-cyan-500/15 border-cyan-400/30 text-cyan-200 hover:bg-cyan-500/25'}">
                {#if talking}<Mic size={16} /> Kirim Suara{:else}<MicOff size={16} /> Bicara 2-Arah{/if}
              </button>

              <button onclick={toggleLight} disabled={busyAction === 'light'}
                class="thumb-btn rounded-2xl px-3 font-bold text-xs flex items-center justify-center gap-2 border
                {status?.siren?.light_active ? 'bg-amber-400 border-amber-200 text-slate-950' : 'bg-white/5 border-white/10 text-slate-200 hover:bg-white/10'}">
                <Lightbulb size={16} /> {status?.siren?.light_active ? 'Lampu: ON' : 'Lampu'}
              </button>

              <button onclick={togglePrivacy} disabled={busyAction === 'privacy'}
                class="thumb-btn rounded-2xl px-3 font-bold text-xs flex items-center justify-center gap-2 border
                {status?.privacy_mode ? 'bg-amber-500 border-amber-300 text-slate-950' : 'bg-white/5 border-white/10 text-slate-200 hover:bg-white/10'}">
                <EyeOff size={16} /> {status?.privacy_mode ? 'Privasi: ON' : 'Privasi'}
              </button>

              <button onclick={() => postAction('/api/sweep180/run', {}, 'Sweep 180° dimulai!', 'sweep')} disabled={busyAction === 'sweep'}
                class="thumb-btn rounded-2xl px-3 font-bold text-xs flex items-center justify-center gap-2 border bg-indigo-500/15 border-indigo-400/30 text-indigo-200 hover:bg-indigo-500/25">
                <Compass size={16} /> Sweep 180°
              </button>
            </div>
          </section>

          <!-- GRID 2 KOLOM: PTZ + ANALISA AI LIVE + KESEHATAN & PDF 06:00 -->
          <div class="grid grid-cols-1 lg:grid-cols-12 gap-4">
            <!-- KIRI: PTZ JOYSTICK & PRESETS -->
            <section class="lg:col-span-5 glass-card rounded-3xl p-4 space-y-4">
              <div class="flex items-center justify-between">
                <h2 class="text-sm font-black text-white flex items-center gap-2">🕹️ Kontrol PTZ Kamera</h2>
                <span class="text-[10px] px-2.5 py-1 rounded-full font-bold bg-white/5 text-slate-300 border border-white/10">
                  {status?.patrol?.enabled ? 'Patroli Aktif' : 'Manual Diam'}
                </span>
              </div>

              <!-- D-Pad Besar untuk Jempol -->
              <div class="grid grid-cols-3 gap-2.5 max-w-[230px] mx-auto">
                <div></div>
                <button onclick={() => movePTZ('up')} class="thumb-btn rounded-2xl bg-white/10 hover:bg-emerald-500/25 border border-white/10 flex items-center justify-center"><ArrowUp size={22} /></button>
                <div></div>
                <button onclick={() => movePTZ('left')} class="thumb-btn rounded-2xl bg-white/10 hover:bg-emerald-500/25 border border-white/10 flex items-center justify-center"><ArrowLeft size={22} /></button>
                <button onclick={stopPTZ} class="thumb-btn rounded-2xl bg-rose-500/20 hover:bg-rose-500/35 border border-rose-400/30 text-rose-200 flex items-center justify-center"><Square size={18} /></button>
                <button onclick={() => movePTZ('right')} class="thumb-btn rounded-2xl bg-white/10 hover:bg-emerald-500/25 border border-white/10 flex items-center justify-center"><ArrowRight size={22} /></button>
                <div></div>
                <button onclick={() => movePTZ('down')} class="thumb-btn rounded-2xl bg-white/10 hover:bg-emerald-500/25 border border-white/10 flex items-center justify-center"><ArrowDown size={22} /></button>
                <div></div>
              </div>

              {#if presets.length > 0}
                <div class="space-y-1.5 pt-2 border-t border-white/10">
                  <div class="text-[11px] font-bold text-slate-400">Posisi Preset Tersimpan</div>
                  <div class="flex flex-wrap gap-1.5">
                    {#each presets as pr}
                      <button onclick={() => gotoPreset(pr.name)}
                        class="px-3 py-2 rounded-xl text-xs font-bold bg-emerald-500/10 border border-emerald-400/25 text-emerald-200 hover:bg-emerald-500/25">
                        📍 {pr.name}
                      </button>
                    {/each}
                  </div>
                </div>
              {/if}
              {#if isAdmin}
                <div class="flex flex-wrap items-center gap-1.5 pt-2 border-t border-white/10">
                  <input bind:value={newPresetName} placeholder="Nama posisi sekarang" maxlength="40" class="flex-1 min-w-[130px] px-3 py-2 rounded-xl bg-slate-950/70 border border-white/10 text-xs text-white" />
                  <label class="flex items-center gap-1 text-[11px] text-slate-300"><input type="checkbox" bind:checked={newPresetHome} class="accent-emerald-500" /> Home</label>
                  <button onclick={savePreset} disabled={busyAction === 'preset-save'} class="px-3 py-2 rounded-xl text-xs font-bold bg-white/10 hover:bg-white/15 text-white">Simpan</button>
                </div>
              {/if}
            </section>

            <!-- KANAN: ANALISA AI LIVE + KESEHATAN & PDF 06:00 -->
            <section class="lg:col-span-7 space-y-4">
              <!-- ANALISA AI LIVE -->
              <div class="glass-card rounded-3xl p-4 space-y-3">
                <div class="flex items-center justify-between">
                  <h2 class="text-sm font-black text-white flex items-center gap-2"><Sparkles size={16} class="text-emerald-400" /> Analisa AI Live</h2>
                  <button onclick={() => openTab('events')} class="text-xs font-bold text-emerald-400 hover:underline">Lihat Semua →</button>
                </div>

                {#if latestPerson?.profile && Object.keys(latestPerson.profile).length > 0}
                  {@const prof = latestPerson.profile}
                  {@const score = Number(prof.threat_score || 0)}
                  <div class="p-3 rounded-2xl bg-slate-950/70 border border-white/10 space-y-2">
                    <div class="flex items-center justify-between">
                      <span class="text-xs font-bold text-white">Profil Orang Terakhir</span>
                      <span class="px-2 py-0.5 rounded-full text-[11px] font-black {score >= 60 ? 'bg-rose-500/25 text-rose-300' : score >= 30 ? 'bg-amber-500/25 text-amber-300' : 'bg-emerald-500/20 text-emerald-300'}">
                        Skor Ancaman: {score}/100
                      </span>
                    </div>
                    <div class="w-full h-1.5 rounded-full bg-slate-800 overflow-hidden">
                      <div class="h-full {score >= 60 ? 'bg-rose-500' : score >= 30 ? 'bg-amber-400' : 'bg-emerald-400'}" style="width: {Math.min(100, score)}%"></div>
                    </div>
                    <div class="text-xs text-slate-300 leading-relaxed">
                      <b>Pakaian:</b> {prof.clothing || '-'} · <b>Aktivitas:</b> {prof.activity || prof.posture || '-'}
                    </div>
                  </div>
                {/if}

                <!-- 3 Kejadian Terbaru -->
                <div class="space-y-2">
                  {#each events.slice(0, 3) as ev}
                    <div class="p-2.5 rounded-2xl bg-white/[0.03] border border-white/10 flex items-center gap-3">
                      {#if ev.photo_path}
                        <button onclick={() => (previewPhoto = eventPhoto(ev))} class="shrink-0">
                          <img src={eventPhoto(ev)} alt={ev.label} class="w-14 h-10 rounded-xl object-cover border border-white/10" />
                        </button>
                      {/if}
                      <div class="min-w-0 flex-1">
                        <div class="flex items-center gap-1.5">
                          <span class="text-xs font-bold text-white truncate">{ev.label}</span>
                          {#if ev.suspicious}<span class="px-1.5 py-0.5 rounded bg-rose-500/25 text-rose-300 text-[10px] font-black">WASPADA</span>{/if}
                          <span class="ml-auto text-[10px] text-slate-400">{String(ev.ts || '').slice(11, 19)}</span>
                        </div>
                        <p class="text-[11px] text-slate-400 truncate">{ev.ai_summary || (ev.reasons || []).join(', ') || 'Terdeteksi sensor kamera'}</p>
                      </div>
                    </div>
                  {:else}
                    <p class="text-xs text-slate-400 py-2">Belum ada aktivitas tercatat hari ini.</p>
                  {/each}
                </div>
              </div>

              <!-- STATUS KESEHATAN & LAPORAN PDF 06:00 -->
              <div class="glass-card rounded-3xl p-4 space-y-3">
                <div class="grid grid-cols-2 sm:grid-cols-4 gap-2">
                  <div class="p-2.5 rounded-2xl bg-slate-950/70 border border-white/10">
                    <div class="text-[10px] text-slate-400 flex items-center gap-1"><Radio size={11} /> Kamera</div>
                    <div class="text-xs font-black mt-0.5 {status?.camera_online ? 'text-emerald-400' : 'text-rose-400'}">{status?.camera_online ? 'ONLINE' : 'OFFLINE'}</div>
                  </div>
                  <div class="p-2.5 rounded-2xl bg-slate-950/70 border border-white/10">
                    <div class="text-[10px] text-slate-400 flex items-center gap-1"><Film size={11} /> Perekam</div>
                    <div class="text-xs font-black mt-0.5 text-cyan-300">{status?.recorder_running ? '24J AKTIF' : 'STANDBY'}</div>
                  </div>
                  <div class="p-2.5 rounded-2xl bg-slate-950/70 border border-white/10">
                    <div class="text-[10px] text-slate-400 flex items-center gap-1"><HardDrive size={11} /> Disk Bebas</div>
                    <div class="text-xs font-black mt-0.5 text-white">{status?.disk_free_gb ?? '-'} GB</div>
                  </div>
                  <div class="p-2.5 rounded-2xl bg-slate-950/70 border border-white/10">
                    <div class="text-[10px] text-slate-400 flex items-center gap-1"><Car size={11} /> Plat OCR</div>
                    <div class="text-xs font-black mt-0.5 text-indigo-300">{plates.length} plat</div>
                  </div>
                </div>

                <!-- HERO LAPORAN PDF 06:00 -->
                <div class="p-3.5 rounded-2xl bg-gradient-to-r from-emerald-500/15 via-cyan-500/10 to-slate-900/80 border border-emerald-400/35 flex flex-wrap items-center justify-between gap-3">
                  <div>
                    <div class="text-xs font-black text-emerald-300 flex items-center gap-1.5">
                      <FileText size={15} /> Laporan PDF Lengkap (Otomatis {dailyTime} WIB)
                    </div>
                    <p class="text-[11px] text-slate-300 mt-0.5">Grafik 24 jam, bukti foto JPEG, profil orang, plat &amp; audit sistem</p>
                  </div>
                  <div class="flex items-center gap-2">
                    <a href={mediaUrl(`/api/report/daily.pdf?day=${reportDate}`)} target="_blank" rel="noopener"
                      class="px-4 py-2.5 rounded-xl bg-emerald-400 hover:bg-emerald-300 text-slate-950 font-black text-xs flex items-center gap-1.5 shadow-lg shadow-emerald-500/20">
                      <Download size={14} /> Unduh PDF
                    </a>
                    <a href={mediaUrl(`/api/report/daily.html?day=${reportDate}`)} target="_blank" rel="noopener"
                      class="px-3 py-2.5 rounded-xl bg-white/10 hover:bg-white/15 text-slate-100 font-bold text-xs">
                      Web
                    </a>
                  </div>
                </div>
              </div>
            </section>
          </div>
        </main>

      <!-- TAB 2: KEJADIAN & AI -->
      {:else if tab === 'events'}
        <main class="p-3 sm:p-4 max-w-5xl w-full mx-auto space-y-4">
          <div class="glass-card rounded-3xl p-4 space-y-3">
            <div class="flex flex-wrap items-center justify-between gap-2">
              <h2 class="text-base font-black text-white">Log Kejadian &amp; Analisa AI</h2>
              <div class="flex gap-1.5">
                {#each [['all','Semua'], ['sus','Waspada'], ['person','Orang'], ['motion','Gerakan']] as [k, lbl]}
                  <button onclick={() => (eventFilter = k as any)}
                    class="px-3 py-1.5 rounded-xl text-xs font-bold {eventFilter === k ? 'bg-emerald-500 text-slate-950' : 'bg-white/5 text-slate-300'}">
                    {lbl}
                  </button>
                {/each}
              </div>
            </div>
            <div class="relative">
              <Search size={15} class="absolute left-3.5 top-3 text-slate-400" />
              <input bind:value={eventSearch} placeholder="Cari kejadian, plat, atau ringkasan AI..." class="w-full pl-9 pr-4 py-2.5 rounded-xl bg-slate-950/70 border border-white/10 text-xs text-white focus:border-emerald-400 focus:outline-none" />
            </div>
          </div>

          <div class="grid grid-cols-1 md:grid-cols-2 gap-3">
            {#each filteredEvents as ev}
              <div class="glass-card rounded-2xl p-3 flex gap-3 border {ev.suspicious ? 'border-rose-500/40' : 'border-white/10'}">
                {#if ev.photo_path}
                  <button onclick={() => (previewPhoto = eventPhoto(ev))} class="shrink-0">
                    <img src={eventPhoto(ev)} alt={ev.label} class="w-24 h-20 rounded-xl object-cover border border-white/10" />
                  </button>
                {/if}
                <div class="min-w-0 flex-1 space-y-1">
                  <div class="flex items-center justify-between gap-2">
                    <span class="text-xs font-black text-white truncate">{ev.label}</span>
                    <span class="text-[10px] text-slate-400 shrink-0">{ev.ts}</span>
                  </div>
                  {#if ev.suspicious}
                    <span class="inline-block px-2 py-0.5 rounded-full bg-rose-500/20 text-rose-300 text-[10px] font-black">MENCURIGAKAN {ev.threat_score ? `(${ev.threat_score}/100)` : ''}</span>
                  {/if}
                  <p class="text-[11px] text-slate-300 line-clamp-2">{ev.ai_summary || (ev.reasons || []).join(', ') || '-'}</p>
                  {#if ev.plate_number}<span class="text-[10px] font-black text-cyan-300">Plat {ev.plate_number}</span>{/if}
                  {#if ev.clip_path}<a href={mediaUrl(`/api/media/${ev.clip_path}`)} target="_blank" rel="noopener" class="ml-2 text-[10px] font-bold text-emerald-300">▶ Klip</a>{/if}
                </div>
              </div>
            {:else}
              <div class="col-span-full text-center py-10 text-slate-400 text-sm">Tidak ada kejadian yang cocok.</div>
            {/each}
          </div>
        </main>

      <!-- TAB 3: REKAMAN & LAPORAN PDF -->
      {:else if tab === 'records'}
        <main class="p-3 sm:p-4 max-w-5xl w-full mx-auto space-y-4">
          <div class="glass-card rounded-3xl p-5 space-y-4 border border-emerald-400/30">
            <div class="flex flex-wrap items-center justify-between gap-3">
              <div>
                <h2 class="text-base font-black text-emerald-300 flex items-center gap-2"><FileText size={18} /> Laporan Keamanan PDF Harian</h2>
                <p class="text-xs text-slate-400 mt-0.5">Otomatis terkirim ke Telegram &amp; Discord setiap pukul <b>{dailyTime} WIB</b>.</p>
              </div>
              <input type="date" bind:value={reportDate} class="px-3 py-2 rounded-xl bg-slate-950 border border-white/15 text-xs text-white" />
            </div>
            <div class="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
              <a href={mediaUrl(`/api/report/daily.pdf?day=${reportDate}`)} target="_blank" rel="noopener"
                class="thumb-btn rounded-2xl bg-gradient-to-r from-emerald-500 to-cyan-500 text-slate-950 font-black text-xs flex items-center justify-center gap-2">
                <Download size={16} /> Unduh PDF Lengkap ({reportDate})
              </a>
              <button onclick={() => postAction('/api/timelapse/build', {}, 'Timelapse sedang dibuat...', 'timelapse')}
                class="thumb-btn rounded-2xl bg-white/10 hover:bg-white/15 text-white font-bold text-xs flex items-center justify-center gap-2">
                <Film size={16} /> Buat Video Timelapse Hari Ini
              </button>
            </div>
          </div>

          <div class="glass-card rounded-3xl p-4 space-y-3">
            <h3 class="text-sm font-black text-white">Rekaman 24 Jam Terbaru</h3>
            <div class="space-y-2">
              {#each recordings as rec}
                <div class="p-3 rounded-2xl bg-white/[0.03] border border-white/10 flex items-center justify-between gap-3">
                  <div class="min-w-0">
                    <div class="text-xs font-bold text-white truncate">{rec.name}</div>
                    <div class="text-[11px] text-slate-400">{rec.size_mb ?? '-'} MB · {rec.mtime || ''}</div>
                  </div>
                  <a href={mediaUrl(rec.url || `/api/recordings/${rec.name}`)} target="_blank" rel="noopener"
                    class="px-3 py-2 rounded-xl bg-emerald-500/20 text-emerald-300 font-bold text-xs flex items-center gap-1 shrink-0">
                    <Play size={13} /> Putar
                  </a>
                </div>
              {:else}
                <p class="text-xs text-slate-400 py-4 text-center">Belum ada daftar rekaman yang dimuat.</p>
              {/each}
            </div>
          </div>
        </main>

      <!-- TAB 4: PLAT NOMOR & WAJAH KELUARGA -->
      {:else if tab === 'plates'}
        <main class="p-3 sm:p-4 max-w-5xl w-full mx-auto space-y-4">
          <div class="glass-card rounded-3xl p-4 space-y-3">
            <div class="flex items-center justify-between">
              <h2 class="text-sm font-black text-white flex items-center gap-2"><Car size={16} class="text-cyan-400" /> Database Plat Nomor ({plates.length})</h2>
            </div>
            <input bind:value={plateSearch} placeholder="Cari plat nomor atau jenis kendaraan..." class="w-full px-3.5 py-2.5 rounded-xl bg-slate-950/70 border border-white/10 text-xs text-white" />
            <div class="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
              {#each filteredPlates as pl}
                <div class="p-3 rounded-2xl bg-slate-950/60 border border-white/10 flex items-center justify-between">
                  <div>
                    <div class="text-sm font-black tracking-wider text-white">{pl.plate}</div>
                    <div class="text-[11px] text-slate-400">{pl.vehicle_type || 'Kendaraan'} · {pl.last_seen}</div>
                  </div>
                  <span class="px-2.5 py-1 rounded-full bg-cyan-500/15 text-cyan-300 text-xs font-black">{pl.seen_count}x</span>
                </div>
              {:else}
                <p class="text-xs text-slate-400 col-span-full py-4 text-center">Belum ada plat nomor terbaca.</p>
              {/each}
            </div>
          </div>

          <div class="glass-card rounded-3xl p-4 space-y-3">
            <h2 class="text-sm font-black text-white flex items-center gap-2"><Users size={16} class="text-emerald-400" /> Wajah Keluarga Terdaftar ({faces.length})</h2>
            <div class="grid grid-cols-2 sm:grid-cols-3 gap-2.5">
              {#each faces as f}
                <div class="p-3 rounded-2xl bg-slate-950/60 border border-white/10 flex items-center justify-between gap-2">
                  <div class="min-w-0">
                    <div class="text-xs font-black text-white truncate">{f.name}</div>
                    <div class="text-[11px] {f.needs_reregister ? 'text-amber-300' : 'text-emerald-400'}">{f.needs_reregister ? 'Perlu didaftarkan ulang' : f.role || 'Keluarga'}</div>
                  </div>
                  {#if isAdmin}
                    <button onclick={() => deleteFace(f)} class="p-1.5 rounded-lg bg-white/5 hover:bg-rose-500/20 text-slate-400" title="Hapus wajah"><X size={13} /></button>
                  {/if}
                </div>
              {:else}
                <p class="text-xs text-slate-400 col-span-full py-3">Belum ada wajah keluarga terdaftar.</p>
              {/each}
            </div>
            {#if isAdmin}
              <div class="flex gap-2">
                <input bind:value={newFaceName} placeholder="Nama (menghadap kamera sekarang)" maxlength="40" class="flex-1 min-w-0 px-3 py-2 rounded-xl bg-slate-950/70 border border-white/10 text-xs text-white" />
                <button onclick={registerFace} disabled={busyAction === 'face-add'} class="px-3 py-2 rounded-xl text-xs font-bold bg-emerald-500/20 text-emerald-200">Daftarkan</button>
              </div>
            {/if}
          </div>
        </main>

      <!-- TAB 5: PENGATURAN (ADMIN) -->
      {:else if tab === 'settings'}
        <main class="p-3 sm:p-4 max-w-3xl w-full mx-auto space-y-4">
          <div class="glass-card rounded-3xl p-5 space-y-4">
            <h2 class="text-base font-black text-white flex items-center gap-2"><Settings size={18} class="text-emerald-400" /> Pengaturan Sistem &amp; Server</h2>

            {#if NEEDS_SERVER_URL}
            <div class="space-y-3">
              <div>
                <label class="text-[11px] font-bold text-slate-400">URL Server LAN (Wi-Fi Rumah)</label>
                <input bind:value={lanInput} class="mt-1 w-full px-3.5 py-2.5 rounded-xl bg-slate-950/80 border border-white/10 text-xs text-white" />
              </div>
              <div>
                <label class="text-[11px] font-bold text-slate-400">URL Remote (Cloudflare Tunnel)</label>
                <input bind:value={remoteInput} placeholder="https://..." class="mt-1 w-full px-3.5 py-2.5 rounded-xl bg-slate-950/80 border border-white/10 text-xs text-white" />
              </div>
            </div>
            {/if}

            {#if isAdmin}
              <div class="pt-3 border-t border-white/10 space-y-3">
                <div class="text-xs font-black text-emerald-300">Jadwal Laporan PDF Otomatis</div>
                <div class="flex items-center justify-between gap-3">
                  <label class="flex items-center gap-2 text-xs text-slate-200">
                    <input type="checkbox" bind:checked={dailyEnabled} onchange={() => (settingsTouched = true)} class="w-4 h-4 accent-emerald-500" />
                    Kirim PDF Harian Otomatis
                  </label>
                  <input type="time" bind:value={dailyTime} oninput={() => (settingsTouched = true)} class="px-3 py-1.5 rounded-xl bg-slate-950 border border-white/15 text-xs text-white" />
                </div>
              </div>

              <div class="grid grid-cols-1 sm:grid-cols-2 gap-2.5 pt-2">
                <button onclick={saveSettings} disabled={savingSettings}
                  class="thumb-btn rounded-2xl bg-emerald-500 hover:bg-emerald-400 text-slate-950 font-black text-xs">
                  {savingSettings ? 'Menyimpan...' : 'Simpan Pengaturan'}
                </button>
                <button onclick={() => postAction('/api/system/update-now', {}, 'Mengecek & memasang update terbaru...', 'upd')}
                  class="thumb-btn rounded-2xl bg-cyan-500/20 border border-cyan-400/35 text-cyan-200 font-bold text-xs">
                  🔄 Cek &amp; Pasang Update
                </button>
              </div>
            {:else}
              <div class="p-3 rounded-xl bg-amber-500/10 border border-amber-400/30 text-amber-200 text-xs flex items-center gap-2">
                <Lock size={14} /> Pengaturan lanjutan hanya tersedia untuk akun Admin.
              </div>
            {/if}
          </div>
        </main>
      {/if}
    </div>

    <!-- MOBILE BOTTOM NAVIGATION BAR (Thumb-Friendly + Safe Area) -->
    <nav class="lg:hidden fixed bottom-0 left-0 right-0 z-40 glass-nav border-t px-2 pt-1.5 pb-safe">
      <div class="grid grid-cols-5 gap-1 max-w-md mx-auto">
        {#each navItems as item}
          {@const Icon = item.icon}
          <button onclick={() => openTab(item.id)}
            class="flex flex-col items-center justify-center py-1.5 rounded-2xl transition
            {tab === item.id ? 'text-emerald-400 bg-emerald-500/12' : 'text-slate-400'}">
            <Icon size={20} />
            <span class="text-[10px] font-bold mt-0.5">{item.label}</span>
          </button>
        {/each}
      </div>
    </nav>
  </div>
{/if}
