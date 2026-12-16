<script lang="ts">
  import { onMount } from 'svelte';
  import {
    Activity, Shield, Video, HardDrive, Car, Settings, LogOut,
    RefreshCw, Sparkles, Wifi, Play, Download, Server, AlertTriangle
  } from 'lucide-svelte';
  import {
    apiFetch, clearSession, getApiBase, getLanUrl, getRemoteUrl, getToken,
    mediaUrl, saveDualUrls, saveSession, setActiveApiBase
  } from './lib/api';

  type Tab = 'live' | 'events' | 'drive' | 'plates' | 'settings';

  let authed = $state(false);
  let email = $state(localStorage.getItem('cctv_v10_email') || '');
  let role = $state<'admin' | 'viewer'>((localStorage.getItem('cctv_v10_role') as 'admin' | 'viewer') || 'viewer');
  let tab = $state<Tab>('live');
  let toastMsg = $state('');
  let toastErr = $state(false);
  let offlineMode = $state(false);

  // Login form (100% Bebas Vercel: Direct LAN + Direct Tunnel/Tailscale)
  let loginEmail = $state('cctv@fathur.id');
  let loginPass = $state('');
  let lanUrl = $state(getLanUrl());
  let remoteUrl = $state(getRemoteUrl());
  let loginBusy = $state(false);
  let scanBusy = $state(false);

  // Live & telemetry
  let status = $state<any>(null);
  let webrtcActive = $state(false);
  let videoEl = $state<HTMLVideoElement | null>(null);
  let snapSrc = $state('');
  let pc: RTCPeerConnection | null = null;

  // Data tabs
  let events = $state<any[]>([]);
  let eventsQ = $state('');
  let eventsSus = $state(false);
  let plates = $state<any[]>([]);
  let driveQuota = $state<any>(null);
  let driveFolder = $state('rekaman');
  let driveFiles = $state<any[]>([]);
  let playingDriveId = $state('');
  let playingDriveName = $state('');

  // Admin & AI
  let aiQuestion = $state('');
  let aiAnswer = $state('');
  let aiBusy = $state(false);
  let dsModel = $state('deepseek-hemat:v4-flash');
  let dsKey1 = $state('');
  let dsKey2 = $state('');
  let aiTestResult = $state('');
  let healMsg = $state('');
  let auditLogs = $state<any[]>([]);

  function toast(msg: string, isErr = false) {
    toastMsg = msg;
    toastErr = isErr;
    setTimeout(() => { if (toastMsg === msg) toastMsg = ''; }, 3500);
  }

  async function scanLan() {
    scanBusy = true;
    try {
      const raw = window.AndroidBridge?.scanLanServers?.();
      if (raw) {
        const list = JSON.parse(raw) as string[];
        if (list.length > 0) {
          lanUrl = list[0];
          saveDualUrls(lanUrl, remoteUrl);
          toast(`Server CCTV ditemukan di Wi-Fi: ${lanUrl}`);
          scanBusy = false;
          return;
        }
      }
      toast('Tidak ada server baru terdeteksi — pastikan satu Wi-Fi dengan PC server', true);
    } catch {
      toast('Pindai Wi-Fi otomatis tersedia di APK Android', true);
    }
    scanBusy = false;
  }

  async function doLogin(e: Event) {
    e.preventDefault();
    loginBusy = true;
    saveDualUrls(lanUrl, remoteUrl);
    const candidates = [lanUrl.trim().replace(/\/+$/, ''), remoteUrl.trim().replace(/\/+$/, '')].filter(Boolean);
    let loggedIn = false;
    let lastErr = 'Tidak dapat terhubung ke server LAN/Tunnel';
    for (const base of candidates) {
      try {
        const r = await fetch(`${base}/api/auth/login`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ email: loginEmail.trim(), password: loginPass }),
        });
        const d = await r.json();
        if (!r.ok) {
          lastErr = d.detail || 'Email atau password salah';
          break;
        }
        setActiveApiBase(base);
        saveSession({
          access_token: d.access_token,
          refresh_token: d.refresh_token || '',
          email: d.email,
          role: d.role === 'admin' ? 'admin' : 'viewer',
        });
        email = d.email;
        role = d.role === 'admin' ? 'admin' : 'viewer';
        authed = true;
        offlineMode = false;
        loginPass = '';
        loggedIn = true;
        await refreshAll();
        startWebRTC();
        break;
      } catch {
        continue;
      }
    }
    if (!loggedIn) toast(lastErr, true);
    loginBusy = false;
  }

  function logout() {
    if (pc) { pc.close(); pc = null; }
    clearSession();
    authed = false;
    tab = 'live';
  }

  async function startWebRTC() {
    if (!authed) return;
    if (pc) { pc.close(); pc = null; }
    webrtcActive = false;
    try {
      const conn = new RTCPeerConnection({ iceServers: [{ urls: 'stun:stun.l.google.com:19302' }] });
      pc = conn;
      conn.addTransceiver('video', { direction: 'recvonly' });
      conn.ontrack = (ev) => {
        if (videoEl && ev.streams[0]) {
          videoEl.srcObject = ev.streams[0];
          webrtcActive = true;
        }
      };
      const offer = await conn.createOffer();
      await conn.setLocalDescription(offer);
      const r = await apiFetch('/api/webrtc/offer', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ sdp: offer.sdp }),
      });
      if (!r.ok) throw new Error('WebRTC belum siap');
      const d = await r.json();
      await conn.setRemoteDescription({ type: 'answer', sdp: d.sdp });
    } catch {
      webrtcActive = false;
      snapSrc = mediaUrl(`/api/live.jpg?t=${Date.now()}`);
    }
  }

  async function refreshStatus() {
    try {
      const r = await apiFetch('/api/status');
      if (r.status === 401) { logout(); return; }
      if (r.ok) {
        status = await r.json();
        if (status?.ai?.primary_model) dsModel = status.ai.primary_model;
      }
    } catch {}
  }

  async function loadEvents() {
    const r = await apiFetch(`/api/events?limit=60&suspicious_only=${eventsSus}&q=${encodeURIComponent(eventsQ)}`);
    if (r.ok) events = (await r.json()).events || [];
  }

  async function loadPlates() {
    const r = await apiFetch('/api/plates?limit=100');
    if (r.ok) plates = (await r.json()).plates || [];
  }

  async function loadDrive() {
    const [qr, fr] = await Promise.all([
      apiFetch('/api/gdrive/quota'),
      apiFetch(`/api/gdrive/files?folder=${encodeURIComponent(driveFolder)}&limit=40`),
    ]);
    if (qr.ok) driveQuota = await qr.json();
    if (fr.ok) driveFiles = (await fr.json()).files || [];
  }

  async function refreshAll() {
    await refreshStatus();
    await Promise.all([loadEvents(), loadPlates(), loadDrive()]);
  }

  async function askDeepSeek(e: Event) {
    e.preventDefault();
    if (!aiQuestion.trim()) return;
    aiBusy = true;
    try {
      const r = await apiFetch('/api/ai/ask', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ question: aiQuestion.trim() }),
      });
      const d = await r.json();
      aiAnswer = `${d.answer || '-'} (${d.model || 'DeepSeek'})`;
    } catch {
      aiAnswer = 'Gagal menghubungi server.';
    }
    aiBusy = false;
  }

  async function triggerHeal() {
    healMsg = 'Memindai Wi-Fi (ARP + LAN) & berkonsultasi DeepSeek AI...';
    const r = await apiFetch('/api/camera/heal-now', { method: 'POST' });
    const d = await r.json();
    healMsg = d.message || d.diagnosis || 'Selesai';
    toast(healMsg, !d.ok);
    refreshStatus();
  }

  async function saveAI() {
    const r = await apiFetch('/api/ai/config', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        deepseek_model: dsModel,
        deepseek_api_key: dsKey1.trim(),
        deepseek_api_key_2: dsKey2.trim(),
      }),
    });
    if (r.ok) {
      dsKey1 = ''; dsKey2 = '';
      toast('Konfigurasi Pool DeepSeek disimpan!');
      refreshStatus();
    } else toast('Gagal menyimpan AI', true);
  }

  async function testAI() {
    aiTestResult = 'Menguji 2 API Key DeepSeek...';
    const r = await apiFetch('/api/ai/test', { method: 'POST' });
    const d = await r.json();
    aiTestResult = `${d.keys_active || 0}/${d.keys_total || 0} API Key aktif (${d.model}) — ${(d.results || []).map((x: any) => `Key#${x.key_index}:${x.ok ? 'OK' : 'Gagal'}`).join(', ')}`;
    toast(aiTestResult, !d.ok);
  }

  async function syncDriveNow() {
    const r = await apiFetch('/api/gdrive/sync-now', { method: 'POST' });
    const d = await r.json();
    toast(d.ok ? `Sync selesai: +${d.uploaded || 0} upload, -${d.deleted || 0} lokal dihapus` : (d.error || 'Sync gagal'), !d.ok);
    loadDrive();
  }

  async function loadAudit() {
    const r = await apiFetch('/api/audit/logs?limit=60');
    if (r.ok) auditLogs = (await r.json()).logs || [];
  }

  onMount(() => {
    if (getToken()) {
      apiFetch('/api/auth/me').then(async (r) => {
        if (r.ok) {
          const d = await r.json();
          email = d.email;
          role = d.role === 'admin' ? 'admin' : 'viewer';
          authed = true;
          await refreshAll();
          startWebRTC();
        }
      }).catch(() => {});
    }
    const timer = setInterval(() => {
      if (authed) {
        refreshStatus();
        if (!webrtcActive && tab === 'live') snapSrc = mediaUrl(`/api/live.jpg?t=${Date.now()}`);
      }
    }, 5000);
    return () => { clearInterval(timer); if (pc) pc.close(); };
  });
</script>

{#if toastMsg}
  <div class="fixed top-4 right-4 z-50 rounded-xl px-4 py-3 text-sm font-semibold shadow-2xl border {toastErr ? 'bg-rose-950/95 border-rose-500/40 text-rose-100' : 'bg-emerald-950/95 border-emerald-500/40 text-emerald-100'}">
    {toastMsg}
  </div>
{/if}

{#if !authed}
  <main class="min-h-screen flex items-center justify-center p-4 bg-gradient-to-b from-[#060911] to-[#0c1322]">
    <form onsubmit={doLogin} class="w-full max-w-md rounded-2xl border border-white/10 bg-slate-900/80 p-6 shadow-2xl backdrop-blur">
      <div class="flex items-center gap-3 mb-6">
        <div class="h-11 w-11 rounded-xl bg-emerald-500/20 border border-emerald-500/30 flex items-center justify-center text-emerald-400">
          <Shield size={24} />
        </div>
        <div>
          <h1 class="text-xl font-bold tracking-tight">CCTV Satpam v10</h1>
          <p class="text-xs text-slate-400">Command Center · WebRTC · DeepSeek · Google One</p>
        </div>
      </div>

      <div class="space-y-4">
        <div>
          <label for="inp-lan" class="block text-xs font-semibold text-slate-300 mb-1">Server Wi-Fi Rumah (Direct LAN · Tanpa Vercel)</label>
          <div class="flex gap-2">
            <input id="inp-lan" bind:value={lanUrl} type="url" class="flex-1 rounded-xl bg-slate-950 border border-white/10 px-3 py-2.5 text-sm focus:border-emerald-500 outline-none" placeholder="http://192.168.1.11:8000" />
            <button type="button" disabled={scanBusy} onclick={scanLan} class="px-3 rounded-xl bg-emerald-500/20 border border-emerald-500/30 text-emerald-300 text-xs font-bold hover:bg-emerald-500/30">
              {scanBusy ? '...' : 'Pindai Wi-Fi'}
            </button>
          </div>
        </div>
        <div>
          <label for="inp-rem" class="block text-xs font-semibold text-slate-300 mb-1">Server Luar Rumah (Cloudflare Tunnel / Tailscale · Opsional)</label>
          <input id="inp-rem" bind:value={remoteUrl} type="url" class="w-full rounded-xl bg-slate-950 border border-white/10 px-3 py-2.5 text-sm focus:border-emerald-500 outline-none" placeholder="https://xxxx.trycloudflare.com" />
        </div>
        <div>
          <label for="inp-em" class="block text-xs font-semibold text-slate-300 mb-1">Email</label>
          <input id="inp-em" bind:value={loginEmail} type="email" required class="w-full rounded-xl bg-slate-950 border border-white/10 px-3 py-2.5 text-sm focus:border-emerald-500 outline-none" />
        </div>
        <div>
          <label for="inp-pw" class="block text-xs font-semibold text-slate-300 mb-1">Password</label>
          <input id="inp-pw" bind:value={loginPass} type="password" required class="w-full rounded-xl bg-slate-950 border border-white/10 px-3 py-2.5 text-sm focus:border-emerald-500 outline-none" />
        </div>
        <button disabled={loginBusy} class="w-full rounded-xl bg-emerald-500 hover:bg-emerald-400 text-slate-950 font-bold py-2.5 text-sm transition disabled:opacity-50">
          {loginBusy ? 'Menyambungkan...' : 'Masuk Standalone'}
        </button>
      </div>
    </form>
  </main>
{:else}
  <div class="min-h-screen flex flex-col">
    <!-- Top Enterprise Telemetry Header -->
    <header class="sticky top-0 z-30 border-b border-white/10 bg-[#070b14]/90 backdrop-blur px-4 py-3 flex items-center justify-between gap-3">
      <div class="flex items-center gap-2.5">
        <Shield class="text-emerald-400" size={22} />
        <div>
          <div class="font-bold text-sm leading-tight">CCTV Satpam <span class="text-emerald-400">v10</span></div>
          <div class="text-[11px] text-slate-400">{email} · <span class="uppercase font-semibold {role === 'admin' ? 'text-emerald-400' : 'text-sky-400'}">{role === 'admin' ? 'Admin' : 'View-Only'}</span></div>
        </div>
      </div>

      <div class="flex items-center gap-2 text-xs">
        <span class="hidden sm:inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full border border-white/10 bg-white/5">
          <span class="h-2 w-2 rounded-full {status?.detector_online ? 'bg-emerald-400' : 'bg-amber-400'}"></span>
          {status?.detector_online ? `Live ${status.fps || 0} FPS` : 'Menghubungkan...'}
        </span>
        <span class="hidden md:inline-flex items-center gap-1 px-2.5 py-1 rounded-full border border-white/10 bg-white/5 text-slate-300">
          Disk {status?.disk_free_gb ?? '-'} GB
        </span>
        <button onclick={logout} title="Keluar" class="p-2 rounded-lg bg-white/5 hover:bg-rose-500/20 text-slate-300 hover:text-rose-300">
          <LogOut size={16} />
        </button>
      </div>
    </header>

    <!-- Main Content -->
    <main class="flex-1 max-w-6xl w-full mx-auto p-4 pb-24 space-y-4">
      {#if tab === 'live'}
        <!-- Video Stage -->
        <section class="rounded-2xl border border-white/10 bg-slate-900/70 overflow-hidden shadow-xl">
          <div class="relative aspect-video bg-black flex items-center justify-center">
            <video bind:this={videoEl} autoplay playsinline muted class="w-full h-full object-contain {webrtcActive ? '' : 'hidden'}"></video>
            {#if !webrtcActive}
              {#if snapSrc}
                <img src={snapSrc} alt="Live CCTV" class="w-full h-full object-contain" />
              {:else}
                <div class="text-slate-500 text-sm flex flex-col items-center gap-2">
                  <Video size={36} />
                  <span>Menunggu stream go2rtc...</span>
                </div>
              {/if}
            {/if}
            <div class="absolute top-3 left-3 flex items-center gap-2">
              <span class="px-2.5 py-1 rounded-full text-[11px] font-bold bg-black/70 border border-white/15 {webrtcActive ? 'text-emerald-400' : 'text-amber-300'}">
                {webrtcActive ? '● WebRTC Real-Time' : '● Snapshot Cadangan'}
              </span>
            </div>
            <button onclick={startWebRTC} class="absolute bottom-3 right-3 px-3 py-1.5 rounded-lg bg-black/70 hover:bg-black border border-white/15 text-xs font-semibold flex items-center gap-1.5">
              <RefreshCw size={13} /> Sambung WebRTC
            </button>
          </div>

          <!-- Telemetry Strip -->
          <div class="grid grid-cols-2 sm:grid-cols-4 gap-2 p-3 border-t border-white/10 text-xs">
            <div class="rounded-xl bg-slate-950/70 p-2.5 border border-white/5">
              <div class="text-slate-400">Pusat Video go2rtc</div>
              <div class="font-bold mt-0.5 {status?.hub?.hub_up ? 'text-emerald-400' : 'text-amber-400'}">
                {status?.hub?.hub_up ? `Aktif (1 Koneksi EZVIZ)` : 'Cadangan RTSP'}
              </div>
            </div>
            <div class="rounded-xl bg-slate-950/70 p-2.5 border border-white/5">
              <div class="text-slate-400">Perekam 24 Jam</div>
              <div class="font-bold mt-0.5 {status?.recorder_running ? 'text-emerald-400' : 'text-rose-400'}">
                {status?.recorder_running ? 'Merekam Aktif' : 'Standby'}
              </div>
            </div>
            <div class="rounded-xl bg-slate-950/70 p-2.5 border border-white/5">
              <div class="text-slate-400">Patroli PTZ</div>
              <div class="font-bold mt-0.5 text-sky-300">
                {status?.patrol?.time_start || '21:00'}–{status?.patrol?.time_end || '05:00'} ({status?.patrol?.interval_min || 25}m)
              </div>
            </div>
            <div class="rounded-xl bg-slate-950/70 p-2.5 border border-white/5">
              <div class="text-slate-400">Pool DeepSeek AI</div>
              <div class="font-bold mt-0.5 text-emerald-300">
                {status?.ai?.keys_total || 0} Key · {status?.ai?.primary_model || 'v4-flash'}
              </div>
            </div>
          </div>
        </section>

        <!-- DeepSeek Assistant Quick Box -->
        <section class="rounded-2xl border border-white/10 bg-slate-900/70 p-4">
          <h2 class="text-sm font-bold flex items-center gap-2 mb-2"><Sparkles size={16} class="text-emerald-400" /> Asisten Keamanan DeepSeek (2 API Key)</h2>
          <form onsubmit={askDeepSeek} class="flex gap-2">
            <input bind:value={aiQuestion} placeholder="Tanya kondisi rumah, kejadian terakhir, atau status kamera..." class="flex-1 rounded-xl bg-slate-950 border border-white/10 px-3 py-2 text-sm outline-none focus:border-emerald-500" />
            <button disabled={aiBusy} class="px-4 py-2 rounded-xl bg-emerald-500 text-slate-950 font-bold text-sm disabled:opacity-50">{aiBusy ? '...' : 'Tanya'}</button>
          </form>
          {#if aiAnswer}
            <p class="mt-3 text-sm text-slate-200 bg-slate-950/80 border border-white/10 rounded-xl p-3">{aiAnswer}</p>
          {/if}
        </section>

      {:else if tab === 'events'}
        <section class="rounded-2xl border border-white/10 bg-slate-900/70 p-4 space-y-3">
          <div class="flex flex-wrap items-center gap-2">
            <input bind:value={eventsQ} oninput={loadEvents} placeholder="Cari orang, motor, plat..." class="flex-1 min-w-[180px] rounded-xl bg-slate-950 border border-white/10 px-3 py-2 text-sm" />
            <label class="flex items-center gap-2 text-xs px-3 py-2 rounded-xl bg-slate-950 border border-white/10">
              <input type="checkbox" bind:checked={eventsSus} onchange={loadEvents} /> Hanya Mencurigakan
            </label>
          </div>
          {#if !events.length}
            <p class="text-sm text-slate-400 py-8 text-center">Belum ada kejadian tercatat di v10.</p>
          {:else}
            <div class="space-y-2">
              {#each events as ev}
                <div class="rounded-xl border border-white/10 bg-slate-950/70 p-3 flex flex-col gap-1">
                  <div class="flex items-center justify-between text-xs">
                    <span class="font-bold {ev.suspicious ? 'text-rose-400' : 'text-emerald-400'}">
                      {ev.suspicious ? '🚨 MENCURIGAKAN · ' : ''}{ev.label} {ev.plate_number ? `[${ev.plate_number}]` : ''}
                    </span>
                    <span class="text-slate-400">{ev.ts}</span>
                  </div>
                  <p class="text-sm text-slate-200">{ev.ai_summary || 'Sedang diringkas di antrean background...'}</p>
                  <div class="text-[11px] text-slate-500">Sumber AI: {ev.ai_provider || 'Menunggu'} ({ev.ai_status})</div>
                </div>
              {/each}
            </div>
          {/if}
        </section>

      {:else if tab === 'drive'}
        <section class="rounded-2xl border border-white/10 bg-slate-900/70 p-4 space-y-4">
          <div class="flex flex-wrap items-center justify-between gap-2">
            <h2 class="font-bold text-sm flex items-center gap-2"><HardDrive size={16} class="text-emerald-400" /> Google Drive / Google One Cloud-First</h2>
            {#if role === 'admin'}
              <button onclick={syncDriveNow} class="px-3 py-1.5 rounded-lg bg-emerald-500 text-slate-950 font-bold text-xs">Sync ke Drive Sekarang</button>
            {/if}
          </div>

          {#if driveQuota?.ok}
            <div class="rounded-xl bg-slate-950 p-3 border border-white/10">
              <div class="flex justify-between text-xs mb-1.5">
                <span class="font-semibold">{driveQuota.user_email}</span>
                <span>{driveQuota.used_gb} GB / {driveQuota.limit_gb} GB ({driveQuota.pct}%)</span>
              </div>
              <div class="h-2 rounded-full bg-white/10 overflow-hidden">
                <div class="h-full {driveQuota.pct >= 85 ? 'bg-rose-500' : 'bg-emerald-500'}" style="width:{Math.min(100, driveQuota.pct)}%"></div>
              </div>
            </div>
          {/if}

          <div class="flex gap-2">
            <select bind:value={driveFolder} onchange={loadDrive} class="rounded-xl bg-slate-950 border border-white/10 px-3 py-2 text-sm flex-1">
              <option value="rekaman">Rekaman 24 Jam</option>
              <option value="clips">Klip Event</option>
              <option value="photos">Foto Deteksi</option>
              <option value="database">Backup Database</option>
            </select>
            <button onclick={loadDrive} class="px-3 py-2 rounded-xl bg-white/10 text-xs font-semibold">Muat Ulang</button>
          </div>

          {#if playingDriveId}
            <div class="rounded-xl bg-black border border-white/10 p-2">
              <video controls autoplay playsinline src={mediaUrl(`/api/gdrive/stream/${encodeURIComponent(playingDriveId)}`)} class="w-full max-h-80 rounded-lg"></video>
              <div class="text-xs text-slate-400 mt-1 px-1">Memutar dari Google Drive: {playingDriveName}</div>
            </div>
          {/if}

          <div class="space-y-2 max-h-96 overflow-auto">
            {#each driveFiles as f}
              <div class="rounded-xl bg-slate-950/80 border border-white/10 px-3 py-2.5 flex items-center justify-between gap-2">
                <div class="min-w-0">
                  <div class="text-xs font-semibold truncate">{f.name}</div>
                  <div class="text-[11px] text-slate-400">{f.size_mb} MB · {(f.created_time || '').replace('T', ' ').slice(0, 16)}</div>
                </div>
                <div class="flex gap-1.5">
                  {#if (f.mime_type || '').startsWith('video/')}
                    <button onclick={() => { playingDriveId = f.id; playingDriveName = f.name; }} class="px-2.5 py-1 rounded-lg bg-emerald-500/20 text-emerald-300 text-xs font-semibold flex items-center gap-1"><Play size={12} /> Putar</button>
                  {/if}
                </div>
              </div>
            {/each}
          </div>
        </section>

      {:else if tab === 'plates'}
        <section class="rounded-2xl border border-white/10 bg-slate-900/70 p-4 space-y-3">
          <h2 class="font-bold text-sm flex items-center gap-2"><Car size={16} class="text-emerald-400" /> Database Plat Nomor (OCR Lokal)</h2>
          <p class="text-xs text-slate-400">Plat nomor dibaca oleh OCR lokal di laptop server (tanpa AI gambar). Diurutkan dari yang paling sering melintas.</p>
          {#if !plates.length}
            <p class="text-sm text-slate-400 py-8 text-center">Belum ada plat nomor terbaca.</p>
          {:else}
            <div class="grid sm:grid-cols-2 gap-2">
              {#each plates as p}
                <div class="rounded-xl bg-slate-950/80 border border-white/10 p-3 flex items-center justify-between">
                  <div>
                    <div class="font-mono font-bold text-base tracking-wider">{p.plate}</div>
                    <div class="text-xs text-slate-400">{p.vehicle_type} · Terakhir: {p.last_seen}</div>
                  </div>
                  <span class="px-2.5 py-1 rounded-full bg-emerald-500/15 text-emerald-300 text-xs font-bold">{p.seen_count}x</span>
                </div>
              {/each}
            </div>
          {/if}
        </section>

      {:else if tab === 'settings' && role === 'admin'}
        <!-- Penjaga Kamera & Pencari Wi-Fi + DeepSeek -->
        <section class="rounded-2xl border border-white/10 bg-slate-900/70 p-4 space-y-3">
          <h2 class="font-bold text-sm flex items-center gap-2"><Wifi size={16} class="text-emerald-400" /> Penjaga Kamera &amp; Pencari Wi-Fi (DeepSeek AI)</h2>
          <p class="text-xs text-slate-400">Jika EZVIZ tidak merespons, sistem otomatis memindai ARP &amp; LAN Wi-Fi lalu meminta analisis DeepSeek sampai kamera kembali online.</p>
          <div class="text-xs rounded-xl bg-slate-950 border border-white/10 p-3 text-slate-300">
            Status: <b>{status?.watchdog?.status || 'idle'}</b> · Percobaan: <b>{status?.watchdog?.attempts || 0}</b> · Dipulihkan: <b>{status?.watchdog?.recovered_count || 0}</b>
            {#if healMsg}<div class="mt-1 text-emerald-300">{healMsg}</div>{/if}
          </div>
          <button onclick={triggerHeal} class="w-full py-2.5 rounded-xl bg-emerald-500 hover:bg-emerald-400 text-slate-950 font-bold text-sm">
            Cari &amp; Pulihkan Kamera Sekarang (Wi-Fi + DeepSeek)
          </button>
        </section>

        <!-- DeepSeek Pool 2 Key x 5 Model -->
        <section class="rounded-2xl border border-white/10 bg-slate-900/70 p-4 space-y-3">
          <h2 class="font-bold text-sm flex items-center gap-2"><Sparkles size={16} class="text-emerald-400" /> Pool DeepSeek AI (2 API Key × 5 Model)</h2>
          <div class="grid sm:grid-cols-2 gap-3">
            <div>
              <label class="block text-xs text-slate-400 mb-1">Model Utama</label>
              <select bind:value={dsModel} class="w-full rounded-xl bg-slate-950 border border-white/10 px-3 py-2 text-sm">
                <option value="deepseek-hemat:v4-flash">deepseek-hemat:v4-flash (Terbaik)</option>
                <option value="deepseek-hemat:flash">deepseek-hemat:flash (Tercepat)</option>
                <option value="deepseek-hemat">deepseek-hemat</option>
                <option value="deepseek-hemat:fast">deepseek-hemat:fast</option>
                <option value="deepseek-hemat:night">deepseek-hemat:night</option>
              </select>
            </div>
            <div>
              <label class="block text-xs text-slate-400 mb-1">DeepSeek API Key #1</label>
              <input bind:value={dsKey1} type="password" placeholder="Kosongkan jika tidak diubah" class="w-full rounded-xl bg-slate-950 border border-white/10 px-3 py-2 text-sm" />
            </div>
          </div>
          <div>
            <label class="block text-xs text-slate-400 mb-1">DeepSeek API Key #2 (Load Balance &amp; Failover)</label>
            <input bind:value={dsKey2} type="password" placeholder="Kosongkan jika tidak diubah" class="w-full rounded-xl bg-slate-950 border border-white/10 px-3 py-2 text-sm" />
          </div>
          <div class="flex gap-2">
            <button onclick={saveAI} class="flex-1 py-2 rounded-xl bg-emerald-500 text-slate-950 font-bold text-sm">Simpan Pool DeepSeek</button>
            <button onclick={testAI} class="px-4 py-2 rounded-xl bg-white/10 hover:bg-white/15 font-semibold text-sm">Tes 2 API Key</button>
          </div>
          {#if aiTestResult}
            <div class="text-xs text-emerald-300 bg-slate-950 border border-white/10 rounded-xl p-2.5">{aiTestResult}</div>
          {/if}
        </section>

        <!-- Audit Trail -->
        <section class="rounded-2xl border border-white/10 bg-slate-900/70 p-4 space-y-3">
          <div class="flex items-center justify-between">
            <h2 class="font-bold text-sm flex items-center gap-2"><Activity size={16} class="text-emerald-400" /> Log Audit Keamanan</h2>
            <div class="flex gap-2">
              <button onclick={loadAudit} class="px-3 py-1.5 rounded-lg bg-white/10 text-xs font-semibold">Muat Log</button>
              <a href={mediaUrl('/api/audit/export.csv')} target="_blank" class="px-3 py-1.5 rounded-lg bg-emerald-500/20 text-emerald-300 text-xs font-semibold flex items-center gap-1"><Download size={12} /> CSV</a>
            </div>
          </div>
          <div class="space-y-1.5 max-h-60 overflow-auto">
            {#each auditLogs as l}
              <div class="text-xs rounded-lg bg-slate-950/80 border border-white/10 px-3 py-2 flex justify-between gap-2">
                <span><b>{l.action}</b> · {l.actor} — {l.detail}</span>
                <span class="text-slate-500 shrink-0">{l.ts}</span>
              </div>
            {/each}
          </div>
        </section>
      {/if}
    </main>

    <!-- Bottom Navigation (Atur strictly hidden for View-Only!) -->
    <nav class="fixed bottom-0 inset-x-0 z-30 border-t border-white/10 bg-[#070b14]/95 backdrop-blur px-2 py-2 flex justify-around">
      <button onclick={() => { tab = 'live'; }} class="flex flex-col items-center gap-0.5 px-3 py-1 rounded-xl text-xs {tab === 'live' ? 'text-emerald-400 font-bold' : 'text-slate-400'}">
        <Video size={18} /> Live
      </button>
      <button onclick={() => { tab = 'events'; loadEvents(); }} class="flex flex-col items-center gap-0.5 px-3 py-1 rounded-xl text-xs {tab === 'events' ? 'text-emerald-400 font-bold' : 'text-slate-400'}">
        <AlertTriangle size={18} /> Kejadian
      </button>
      <button onclick={() => { tab = 'drive'; loadDrive(); }} class="flex flex-col items-center gap-0.5 px-3 py-1 rounded-xl text-xs {tab === 'drive' ? 'text-emerald-400 font-bold' : 'text-slate-400'}">
        <HardDrive size={18} /> Drive
      </button>
      <button onclick={() => { tab = 'plates'; loadPlates(); }} class="flex flex-col items-center gap-0.5 px-3 py-1 rounded-xl text-xs {tab === 'plates' ? 'text-emerald-400 font-bold' : 'text-slate-400'}">
        <Car size={18} /> Plat
      </button>
      {#if role === 'admin'}
        <button onclick={() => { tab = 'settings'; }} class="flex flex-col items-center gap-0.5 px-3 py-1 rounded-xl text-xs {tab === 'settings' ? 'text-emerald-400 font-bold' : 'text-slate-400'}">
          <Settings size={18} /> Atur
        </button>
      {/if}
    </nav>
  </div>
{/if}
