<script lang="ts">
  import { onMount } from 'svelte';
  import {
    Activity, Shield, Video, HardDrive, Car, Settings, LogOut,
    RefreshCw, Sparkles, Wifi, Play, Download, AlertTriangle,
    Bell, BellRing, Camera, Maximize2, PictureInPicture2,
    ArrowUp, ArrowDown, ArrowLeft, ArrowRight, Square, Users, Cloud, MessageSquare,
    EyeOff, Film, FileText, Volume2, VolumeX, ZoomIn, Mic, MicOff, Headphones, Send, Moon, Lightbulb
  } from 'lucide-svelte';
  import {
    apiFetch, clearSession, getApiBase, getLanUrl, getRemoteUrl, getToken,
    isUsingRemote, mediaUrl, saveDualUrls, saveSession, setActiveApiBase
  } from './lib/api';

  type Tab = 'live' | 'events' | 'drive' | 'plates' | 'settings';

  let authed = $state(false);
  let email = $state(localStorage.getItem('cctv_v10_email') || '');
  let role = $state<'admin' | 'viewer'>((localStorage.getItem('cctv_v10_role') as 'admin' | 'viewer') || 'viewer');
  let tab = $state<Tab>('live');
  let toastMsg = $state('');
  let toastErr = $state(false);

  // Login form (Bebas Vercel: Direct LAN + Direct Tunnel/Tailscale)
  let loginEmail = $state('cctv@fathur.id');
  let loginPass = $state('');
  let lanUrl = $state(getLanUrl());
  let remoteUrl = $state(getRemoteUrl());
  let loginBusy = $state(false);
  let scanBusy = $state(false);

  // Live & telemetry
  let status = $state<any>(null);
  let webrtcActive = $state(false);
  let liveMode = $state<'connecting' | 'webrtc' | 'mjpeg' | 'snapshot' | 'v9'>('connecting');
  let isLegacyV9 = $state(false);
  let videoEl = $state<HTMLVideoElement | null>(null);
  let videoWrapEl = $state<HTMLDivElement | null>(null);
  let snapSrc = $state('');
  let mjpegSrc = $state('');
  let liveZoom = $state(1);
  let usingRemote = $state(isUsingRemote());
  let showConnModal = $state(false);
  let lastTgCmdTs = '';
  let pc: RTCPeerConnection | null = null;
  let webrtcWatchdog: ReturnType<typeof setTimeout> | null = null;
  let snapTimer: ReturnType<typeof setInterval> | null = null;
  let webrtcGen = 0;
  let fallbackGen = 0;

  // Studio Audio (Anti-Noise DSP, Auto-Play Realtime & Anti-Delay v15.0)
  let audioMuted = $state(false);
  let audioAutoplayBlocked = $state(false);
  let audioMode = $state<'off' | 'light' | 'strong' | 'voice'>('strong');
  let audioGain = $state(1.4);
  let audioRecClean = $state(true);
  let twoWayEnabled = $state(true);
  let cleanPlayback = $state(true);
  let liveAudioEl = $state<HTMLAudioElement | null>(null);
  let liveAudioSrc = $state('');
  let talkActive = $state(false);
  let pttRecording = $state(false);
  let pttBusy = $state(false);
  let micLevel = $state(0);
  let localMicStream: MediaStream | null = null;
  let pttRecorder: MediaRecorder | null = null;
  let pttChunks: Blob[] = [];
  let micMeterRaf = 0;
  let micAudioCtx: AudioContext | null = null;
  let dspMap = new WeakMap<HTMLMediaElement, { ctx: AudioContext; hp: BiquadFilterNode; lp: BiquadFilterNode; peak: BiquadFilterNode; gain: GainNode }>();

  // Events & Analytics + AI Person Profiler v16.0
  let events = $state<any[]>([]);
  let eventsQ = $state('');
  let eventsSus = $state(false);
  let analytics = $state<any>(null);
  let openClipUid = $state('');
  let livePersonProfile = $state<any>(null);
  let livePersonSummary = $state('');
  let livePersonBusy = $state(false);
  let newPresetName = $state('');
  let newPresetHome = $state(false);
  let ptzSpeed = $state(0.45);
  let newFaceName = $state('');
  let faceBusy = $state(false);

  // Drive, Local Recordings & Timelapse
  let driveSubTab = $state<'gdrive' | 'local' | 'timelapse'>('gdrive');
  let driveQuota = $state<any>(null);
  let driveFolder = $state('rekaman');
  let driveFiles = $state<any[]>([]);
  let localRecs = $state<any[]>([]);
  let timelapseList = $state<any[]>([]);
  let timelapseFramesToday = $state(0);
  let timelapseBusy = $state(false);
  let playingSrc = $state('');
  let playingTitle = $state('');

  // Plates
  let plates = $state<any[]>([]);
  let platesQ = $state('');

  // Admin & AI settings
  let aiQuestion = $state('');
  let aiAnswer = $state('');
  let aiBusy = $state(false);
  let cfgAll = $state<any>(null);

  let dsModel = $state('deepseek-hemat:v4-flash');
  let dsKey1 = $state('');
  let dsKey2 = $state('');
  let aiTestResult = $state('');
  let healMsg = $state('');
  let rtspUrl = $state('');

  // Patrol PTZ settings (default 24 jam tiap 30 menit + kirim foto 3 kanal)
  let patEnabled = $state(true);
  let patStart = $state('00:00');
  let patEnd = $state('23:59');
  let patInterval = $state(30);
  let patMode = $state('sweep');
  let patSendPhoto = $state(true);

  // Sirine Darurat Kontinu, Lampu CCTV & Mode Penglihatan Malam (v14.0)
  let sirenAutoEnabled = $state(true);
  let sirenLightAuto = $state(true);
  let sirenPushCamera = $state(true);
  let nightVisionMode = $state<'auto' | 'enhance' | 'ir' | 'color' | 'off'>('auto');
  let nightStart = $state('18:00');
  let nightEnd = $state('06:00');
  let nightPersonAction = $state<'siaga' | 'normal'>('siaga');
  let cameraLightMode = $state<'auto' | 'on' | 'off'>('auto');
  let sirenEl = $state<HTMLAudioElement | null>(null);
  let prevSirenActive = false;

  function syncSirenAudio(active: boolean) {
    if (active && !prevSirenActive) {
      try {
        if (window.AndroidBridge?.playAlarmLoop) window.AndroidBridge.playAlarmLoop();
        else if (sirenEl) { sirenEl.loop = true; sirenEl.volume = 1.0; sirenEl.play().catch(() => {}); }
      } catch {}
    } else if (!active && prevSirenActive) {
      try {
        window.AndroidBridge?.stopAlarmSound?.();
        if (sirenEl) { sirenEl.pause(); sirenEl.currentTime = 0; }
      } catch {}
    }
    prevSirenActive = active;
  }

  async function triggerManualSiren() {
    const r = await apiFetch('/api/siren/trigger', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ reason: 'Sirine manual dari Aplikasi', turn_on_light: true }),
    });
    if (r.ok) {
      toast('🚨 Sirine darurat & lampu CCTV diaktifkan!');
      refreshStatus();
    } else toast('Gagal menyalakan sirine', true);
  }

  async function stopActiveSiren() {
    try {
      window.AndroidBridge?.stopAlarmSound?.();
      if (sirenEl) { sirenEl.pause(); sirenEl.currentTime = 0; }
    } catch {}
    const r = await apiFetch('/api/siren/stop', { method: 'POST' });
    if (r.ok) {
      prevSirenActive = false;
      toast('✅ Sirine darurat & lampu otomatis dimatikan!');
      refreshStatus();
    } else toast('Gagal mematikan sirine', true);
  }

  async function toggleCameraLight() {
    const next = !status?.siren?.light_active;
    const r = await apiFetch('/api/camera/light', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ on: next }),
    });
    const d = await r.json();
    toast(d.message || (next ? '💡 Lampu CCTV dinyalakan' : '🌑 Lampu CCTV dimatikan'), !r.ok);
    refreshStatus();
  }

  async function saveSirenNightConfig() {
    const r = await apiFetch('/api/siren/config', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        auto_enabled: sirenAutoEnabled,
        light_auto: sirenLightAuto,
        push_camera: sirenPushCamera,
        night_vision_mode: nightVisionMode,
        night_start: nightStart,
        night_end: nightEnd,
        night_person_action: nightPersonAction,
        camera_light_mode: cameraLightMode,
      }),
    });
    toast(r.ok ? 'Pengaturan Sirine, Lampu & Mode Malam disimpan!' : 'Gagal menyimpan pengaturan', !r.ok);
    refreshStatus();
  }

  function nightFilterStyle(): string {
    const active = status?.night_active || nightVisionMode === 'ir' || nightVisionMode === 'enhance' || nightVisionMode === 'color';
    if (!active || nightVisionMode === 'off') return '';
    if (nightVisionMode === 'ir') return 'filter: grayscale(1) brightness(1.48) contrast(1.25);';
    if (nightVisionMode === 'enhance') return 'filter: brightness(1.42) contrast(1.2) saturate(1.08);';
    if (nightVisionMode === 'color') return 'filter: brightness(1.36) contrast(1.16) saturate(1.22);';
    return status?.night_active ? 'filter: brightness(1.32) contrast(1.15);' : '';
  }

  // Storage (Google Drive + Cloudflare R2)
  let gdMode = $state('all_with_24h');
  let gdDeleteLocal = $state(true);
  let gdQuotaGb = $state(100);
  let r2Mode = $state('suspicious');
  let r2Endpoint = $state('');
  let r2Bucket = $state('');
  let r2Ak = $state('');
  let r2Sk = $state('');

  // Notifications & Telegram 2-way
  let tgToken = $state('');
  let tgChatId = $state('');
  let discordUrl = $state('');
  let fonnteTok = $state('');
  let waTarget = $state('');
  let dailyEnabled = $state(true);
  let dailyTime = $state('07:00');

  // Family View-Only creator
  let viewerEmail = $state('');
  let viewerPass = $state('');

  // Danger Zone, Loitering & Privacy
  let dangerRoi = $state('');
  let loiterSec = $state(15);
  let quietStart = $state('');
  let quietEnd = $state('');
  let roiDragStart = $state<{ x: number; y: number } | null>(null);
  let roiBox = $state<{ x1: number; y1: number; x2: number; y2: number } | null>(null);

  // Audit logs
  let auditLogs = $state<any[]>([]);

  function toast(msg: string, isErr = false) {
    toastMsg = msg;
    toastErr = isErr;
    setTimeout(() => { if (toastMsg === msg) toastMsg = ''; }, 3600);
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
      toast('Tidak ada server baru — pastikan 1 Wi-Fi dengan PC server', true);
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
        usingRemote = isUsingRemote();
        saveSession({
          access_token: d.access_token,
          refresh_token: d.refresh_token || '',
          email: d.email,
          role: d.role === 'admin' ? 'admin' : 'viewer',
        });
        email = d.email;
        role = d.role === 'admin' ? 'admin' : 'viewer';
        authed = true;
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
    stopLiveStreams();
    clearSession();
    authed = false;
    isLegacyV9 = false;
    tab = 'live';
  }

  function stopMicMeter() {
    if (micMeterRaf) { cancelAnimationFrame(micMeterRaf); micMeterRaf = 0; }
    if (micAudioCtx) { micAudioCtx.close().catch(() => {}); micAudioCtx = null; }
    micLevel = 0;
  }

  function stopTalkTracks() {
    stopMicMeter();
    if (localMicStream) {
      localMicStream.getTracks().forEach((t) => t.stop());
      localMicStream = null;
    }
    talkActive = false;
  }

  function stopLiveStreams() {
    webrtcGen++;
    fallbackGen++;
    if (webrtcWatchdog) { clearTimeout(webrtcWatchdog); webrtcWatchdog = null; }
    if (snapTimer) { clearInterval(snapTimer); snapTimer = null; }
    stopTalkTracks();
    if (pc) { pc.close(); pc = null; }
    webrtcActive = false;
    mjpegSrc = '';
    liveAudioSrc = '';
  }

  function applyDspToElement(el: HTMLMediaElement | null) {
    if (!el || typeof window === 'undefined') return;
    const AudioCtx = window.AudioContext || (window as any).webkitAudioContext;
    if (!AudioCtx) return;
    try {
      let chain = dspMap.get(el);
      if (!chain) {
        const ctx: AudioContext = new AudioCtx();
        const src = ctx.createMediaElementSource(el);
        const hp = ctx.createBiquadFilter();
        hp.type = 'highpass';
        const lp = ctx.createBiquadFilter();
        lp.type = 'lowpass';
        const peak = ctx.createBiquadFilter();
        peak.type = 'peaking';
        peak.frequency.value = 2200;
        peak.Q.value = 1.1;
        const comp = ctx.createDynamicsCompressor();
        comp.threshold.value = -24;
        comp.knee.value = 18;
        comp.ratio.value = 4;
        comp.attack.value = 0.005;
        comp.release.value = 0.15;
        const gain = ctx.createGain();
        src.connect(hp);
        hp.connect(lp);
        lp.connect(peak);
        peak.connect(comp);
        comp.connect(gain);
        gain.connect(ctx.destination);
        chain = { ctx, hp, lp, peak, gain };
        dspMap.set(el, chain);
      }
      if (chain.ctx.state === 'suspended') chain.ctx.resume().catch(() => {});
      if (audioMode === 'off') {
        chain.hp.frequency.value = 20;
        chain.lp.frequency.value = 20000;
        chain.peak.gain.value = 0;
      } else if (audioMode === 'light') {
        chain.hp.frequency.value = 90;
        chain.lp.frequency.value = 7800;
        chain.peak.gain.value = 1.8;
      } else if (audioMode === 'voice') {
        chain.hp.frequency.value = 200;
        chain.lp.frequency.value = 4200;
        chain.peak.gain.value = 4.2;
      } else {
        chain.hp.frequency.value = 120;
        chain.lp.frequency.value = 6800;
        chain.peak.gain.value = 3.2;
      }
      chain.gain.gain.value = Math.max(0.5, Math.min(3.0, audioGain));
    } catch {}
  }

  function updateAllAudioDsp() {
    if (!audioMuted) {
      if (webrtcActive && videoEl) applyDspToElement(videoEl);
      if (liveAudioEl && liveAudioSrc) applyDspToElement(liveAudioEl);
    }
  }

  function startFallbackAudioIfUnmuted() {
    if (audioMuted || webrtcActive || isLegacyV9 || tab !== 'live') return;
    if (!liveAudioSrc) {
      liveAudioSrc = mediaUrl(`/api/audio/live.mp3?level=${encodeURIComponent(audioMode)}&gain=${audioGain}&t=${Date.now()}`);
    }
    setTimeout(() => {
      if (liveAudioEl && !audioMuted && !webrtcActive) {
        applyDspToElement(liveAudioEl);
        liveAudioEl.play().then(() => { audioAutoplayBlocked = false; }).catch(() => {
          audioAutoplayBlocked = true;
          armAudioGestureUnlock();
        });
      }
    }, 120);
  }

  function armAudioGestureUnlock() {
    if (typeof window === 'undefined') return;
    const unlock = () => {
      window.removeEventListener('pointerdown', unlock);
      window.removeEventListener('touchstart', unlock);
      audioAutoplayBlocked = false;
      if (audioMuted || tab !== 'live') return;
      if (webrtcActive && videoEl) {
        videoEl.muted = false;
        applyDspToElement(videoEl);
        videoEl.play().catch(() => {});
      } else if (liveAudioEl && liveAudioSrc) {
        applyDspToElement(liveAudioEl);
        liveAudioEl.play().catch(() => {});
      }
    };
    window.addEventListener('pointerdown', unlock, { once: true });
    window.addEventListener('touchstart', unlock, { once: true });
  }

  function catchUpLiveAudioDrift() {
    if (!liveAudioEl || audioMuted || webrtcActive) return;
    try {
      if (liveAudioEl.buffered && liveAudioEl.buffered.length > 0) {
        const end = liveAudioEl.buffered.end(liveAudioEl.buffered.length - 1);
        if (end - liveAudioEl.currentTime > 1.2) {
          liveAudioEl.currentTime = Math.max(0, end - 0.15);
        }
      }
    } catch {}
  }

  function toggleLiveAudio() {
    audioMuted = !audioMuted;
    audioAutoplayBlocked = false;
    if (audioMuted) {
      if (videoEl) videoEl.muted = true;
      liveAudioSrc = '';
      toast('🔇 Audio CCTV dibisukan');
      return;
    }
    if (webrtcActive && videoEl) {
      videoEl.muted = false;
      liveAudioSrc = '';
      applyDspToElement(videoEl);
      videoEl.play().catch(() => {});
      toast(`🎧 Suara Live Realtime Aktif (${audioMode})`);
    } else if (!isLegacyV9) {
      liveAudioSrc = '';
      startFallbackAudioIfUnmuted();
      toast(`🎧 Suara Live Anti-Delay Aktif (${audioMode})`);
    } else {
      toast('Update server ke v13.0 untuk audio live anti-noise', true);
    }
  }

  function startMicMeter(stream: MediaStream) {
    stopMicMeter();
    const AudioCtx = window.AudioContext || (window as any).webkitAudioContext;
    if (!AudioCtx) return;
    try {
      const ctx: AudioContext = new AudioCtx();
      micAudioCtx = ctx;
      const src = ctx.createMediaStreamSource(stream);
      const analyser = ctx.createAnalyser();
      analyser.fftSize = 256;
      src.connect(analyser);
      const buf = new Uint8Array(analyser.frequencyBinCount);
      const tick = () => {
        if (!micAudioCtx) return;
        analyser.getByteFrequencyData(buf);
        let sum = 0;
        for (let i = 0; i < buf.length; i++) sum += buf[i];
        micLevel = Math.min(100, Math.round((sum / buf.length) * 1.4));
        micMeterRaf = requestAnimationFrame(tick);
      };
      tick();
    } catch {}
  }

  async function ensureMicStream(): Promise<MediaStream | null> {
    try {
      if (window.AndroidBridge?.hasMicPermission && !window.AndroidBridge.hasMicPermission()) {
        window.AndroidBridge.requestMicPermission?.();
      }
    } catch {}
    if (!navigator.mediaDevices?.getUserMedia) {
      toast('Browser/WebView tidak mendukung mikrofon', true);
      return null;
    }
    try {
      return await navigator.mediaDevices.getUserMedia({
        audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true },
        video: false,
      });
    } catch {
      toast('Izin mikrofon ditolak — aktifkan izin Mikrofon di pengaturan HP', true);
      return null;
    }
  }

  async function toggleTwoWayTalk() {
    if (!twoWayEnabled) {
      toast('Komunikasi 2-arah dimatikan di tab Atur', true);
      return;
    }
    if (talkActive) {
      stopTalkTracks();
      toast('Interkom 2-arah dimatikan');
      await startWebRTC(false);
      return;
    }
    const stream = await ensureMicStream();
    if (!stream) return;
    localMicStream = stream;
    startMicMeter(stream);
    talkActive = true;
    audioMuted = false;
    toast('🎙️ Interkom 2-Arah AKTIF — silakan bicara ke CCTV');
    await startWebRTC(true);
  }

  async function togglePushToTalkClip() {
    if (!twoWayEnabled) {
      toast('Komunikasi 2-arah dimatikan di tab Atur', true);
      return;
    }
    if (pttRecording && pttRecorder) {
      pttRecorder.stop();
      return;
    }
    const stream = await ensureMicStream();
    if (!stream) return;
    pttChunks = [];
    const mime = MediaRecorder.isTypeSupported('audio/webm;codecs=opus')
      ? 'audio/webm;codecs=opus'
      : MediaRecorder.isTypeSupported('audio/webm')
        ? 'audio/webm'
        : '';
    try {
      const rec = mime ? new MediaRecorder(stream, { mimeType: mime }) : new MediaRecorder(stream);
      pttRecorder = rec;
      startMicMeter(stream);
      rec.ondataavailable = (ev) => { if (ev.data.size > 0) pttChunks.push(ev.data); };
      rec.onstop = async () => {
        pttRecording = false;
        stopMicMeter();
        stream.getTracks().forEach((t) => t.stop());
        const blob = new Blob(pttChunks, { type: rec.mimeType || 'audio/webm' });
        if (blob.size < 200) return;
        pttBusy = true;
        try {
          const r = await apiFetch('/api/audio/talk-clip', {
            method: 'POST',
            headers: { 'Content-Type': blob.type || 'audio/webm' },
            body: blob,
          });
          const d = await r.json();
          toast(d.message || d.detail || 'Selesai', !r.ok || !d.ok);
        } catch {
          toast('Gagal mengirim pesan suara ke CCTV', true);
        }
        pttBusy = false;
      };
      rec.start();
      pttRecording = true;
      toast('🔴 Merekam pesan suara... tekan lagi untuk kirim ke speaker CCTV');
    } catch {
      stopMicMeter();
      stream.getTracks().forEach((t) => t.stop());
      toast('Perangkat belum mendukung perekaman suara', true);
    }
  }

  function personVerdictStyle(verdict: string) {
    const v = String(verdict || 'AMAN').toUpperCase();
    if (v === 'KRITIS') return 'bg-rose-600 text-white border-rose-400';
    if (v === 'BERBAHAYA') return 'bg-orange-500/25 text-orange-200 border-orange-400/60';
    if (v === 'WASPADA') return 'bg-amber-500/20 text-amber-200 border-amber-400/50';
    return 'bg-emerald-500/20 text-emerald-300 border-emerald-400/40';
  }

  function personBarColor(score: number) {
    if (score >= 75) return 'bg-rose-500';
    if (score >= 52) return 'bg-orange-500';
    if (score >= 28) return 'bg-amber-400';
    return 'bg-emerald-400';
  }

  async function savePtzPreset() {
    const nm = newPresetName.trim();
    if (!nm) { toast('Tulis nama posisi dulu (misal: Pintu, Gerbang)', true); return; }
    const r = await apiFetch('/api/ptz/presets/save', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name: nm, is_home: newPresetHome }),
    });
    const d = await r.json().catch(() => ({}));
    if (d.ok) {
      newPresetName = '';
      newPresetHome = false;
      toast(d.message || 'Posisi tersimpan!');
      refreshStatus();
    } else toast(d.error || 'Gagal menyimpan posisi', true);
  }

  async function gotoPtzPreset(presetId: number, name: string) {
    toast(`🎯 Mengarahkan kamera ke ${name}...`);
    const r = await apiFetch('/api/ptz/presets/goto', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ preset_id: presetId }),
    });
    const d = await r.json().catch(() => ({}));
    toast(d.message || d.error || 'Selesai', !d.ok);
  }

  async function deletePtzPreset(presetId: number) {
    const r = await apiFetch('/api/ptz/presets/delete', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ preset_id: presetId }),
    });
    const d = await r.json().catch(() => ({}));
    toast(d.message || 'Dihapus', !d.ok);
    refreshStatus();
  }

  async function gotoPtzHome() {
    const r = await apiFetch('/api/ptz/home', { method: 'POST' });
    const d = await r.json().catch(() => ({}));
    toast(d.message || d.error || 'Menuju Home', !d.ok);
  }

  async function updatePtzSpeed(sp: number) {
    ptzSpeed = sp;
    const step = sp <= 0.25 ? 0.35 : sp >= 0.75 ? 0.55 : 0.45;
    await apiFetch('/api/ptz/speed', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ speed: sp, step_sec: step }),
    });
    toast(`Kecepatan PTZ: ${sp <= 0.25 ? 'Pelan' : sp >= 0.75 ? 'Cepat' : 'Sedang'}`);
  }

  async function registerFamilyFace() {
    const nm = newFaceName.trim();
    if (!nm) { toast('Tulis nama anggota keluarga dulu', true); return; }
    faceBusy = true;
    try {
      const r = await apiFetch('/api/faces/register', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ name: nm, role: 'Keluarga' }),
      });
      const d = await r.json().catch(() => ({}));
      if (d.ok) { newFaceName = ''; toast(d.message || 'Wajah terdaftar!'); refreshStatus(); }
      else toast(d.error || 'Wajah belum terdeteksi jelas', true);
    } catch { toast('Gagal mendaftarkan wajah', true); }
    faceBusy = false;
  }

  async function analyzePersonNow() {
    livePersonBusy = true;
    try {
      const r = await apiFetch('/api/person/analyze-now', { method: 'POST' });
      const d = await r.json();
      if (d.found && d.profile) {
        livePersonProfile = d.profile;
        livePersonSummary = d.summary || '';
        toast(`🕵️ Profil selesai: ${d.profile.danger_verdict} (${d.profile.threat_score}/100)`);
      } else {
        livePersonSummary = d.message || 'Area depan kamera tampak kosong / aman.';
        toast(livePersonSummary);
      }
    } catch {
      toast('Gagal menganalisa frame live', true);
    }
    livePersonBusy = false;
  }

  async function saveAudioConfig() {
    const r = await apiFetch('/api/audio/config', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        denoise_level: audioMode,
        gain: audioGain,
        denoise_record: audioRecClean,
        two_way_enabled: twoWayEnabled,
      }),
    });
    if (r.ok) {
      toast('Pengaturan Audio Anti-Noise & 2-Arah disimpan!');
      updateAllAudioDsp();
      refreshStatus();
    } else toast('Gagal menyimpan pengaturan audio', true);
  }

  function switchTab(next: Tab) {
    if (next === tab) return;
    tab = next;
    if (next === 'live') startWebRTC();
    else stopLiveStreams();
    if (next === 'events') loadEvents();
    else if (next === 'drive') loadDrive();
    else if (next === 'plates') loadPlates();
    else if (next === 'settings') loadAdminConfig();
  }

  function startLiveFallback(preferMjpeg = true) {
    if (!authed || tab !== 'live') return;
    const fgen = ++fallbackGen;
    if (snapTimer) { clearInterval(snapTimer); snapTimer = null; }

    if (isLegacyV9) {
      liveMode = 'v9';
      mjpegSrc = '';
      const pollV9 = () => {
        if (fgen !== fallbackGen || webrtcActive || tab !== 'live') return;
        const url = mediaUrl(`/live.jpg?t=${Date.now()}`);
        const img = new Image();
        img.onload = () => {
          if (fgen === fallbackGen && !webrtcActive && tab === 'live') snapSrc = url;
        };
        img.src = url;
      };
      pollV9();
      snapTimer = setInterval(pollV9, 600);
      return;
    }

    if (preferMjpeg) {
      liveMode = 'mjpeg';
      mjpegSrc = mediaUrl(`/api/live.mjpeg?t=${Date.now()}`);
      startFallbackAudioIfUnmuted();
      return;
    }

    liveMode = 'snapshot';
    mjpegSrc = '';
    const pollSnap = () => {
      if (fgen !== fallbackGen || webrtcActive || tab !== 'live') return;
      const url = mediaUrl(`/api/live.jpg?t=${Date.now()}`);
      const img = new Image();
      img.onload = () => {
        if (fgen === fallbackGen && !webrtcActive && tab === 'live') snapSrc = url;
      };
      img.onerror = () => {
        const legacyUrl = mediaUrl(`/live.jpg?t=${Date.now()}`);
        const img2 = new Image();
        img2.onload = () => {
          if (fgen === fallbackGen && !webrtcActive && tab === 'live') snapSrc = legacyUrl;
        };
        img2.src = legacyUrl;
      };
      img.src = url;
    };
    pollSnap();
    snapTimer = setInterval(pollSnap, 600);
  }

  async function startWebRTC(withTalk = false) {
    if (!authed || tab !== 'live') return;
    const wgen = ++webrtcGen;
    if (webrtcWatchdog) { clearTimeout(webrtcWatchdog); webrtcWatchdog = null; }
    if (pc) { pc.close(); pc = null; }
    webrtcActive = false;

    if (isLegacyV9) {
      startLiveFallback(false);
      return;
    }

    // Tampilkan stream MJPEG langsung (<1 detik) sembari negosiasi WebRTC di latar belakang
    startLiveFallback(true);

    webrtcWatchdog = setTimeout(() => {
      if (wgen === webrtcGen && !webrtcActive) {
        if (pc) { pc.close(); pc = null; }
      }
    }, 5500);

    try {
      const conn = new RTCPeerConnection({ iceServers: [{ urls: 'stun:stun.l.google.com:19302' }] });
      pc = conn;
      conn.addTransceiver('video', { direction: 'recvonly' });
      if (withTalk && localMicStream) {
        localMicStream.getAudioTracks().forEach((tr) => conn.addTrack(tr, localMicStream!));
      } else {
        conn.addTransceiver('audio', { direction: 'recvonly' });
      }
      conn.ontrack = (ev) => {
        if (wgen !== webrtcGen) return;
        // Minimalkan jitter buffer WebRTC agar suara & video realtime anti-delay (<300ms)
        try {
          const rec: any = ev.receiver;
          if (rec && 'playoutDelayHint' in rec) rec.playoutDelayHint = 0;
          if (rec && 'jitterBufferTarget' in rec) rec.jitterBufferTarget = 0;
        } catch {}
        if (videoEl && ev.streams[0]) {
          videoEl.srcObject = ev.streams[0];
          const promoteWebRTC = () => {
            if (wgen === webrtcGen && videoEl && videoEl.videoWidth > 0) {
              webrtcActive = true;
              liveMode = 'webrtc';
              mjpegSrc = '';
              liveAudioSrc = '';
              videoEl.muted = audioMuted;
              if (!audioMuted) {
                applyDspToElement(videoEl);
                videoEl.play().then(() => { audioAutoplayBlocked = false; }).catch(() => {
                  if (videoEl) {
                    videoEl.muted = true;
                    videoEl.play().catch(() => {});
                  }
                  audioAutoplayBlocked = true;
                  armAudioGestureUnlock();
                });
              }
              fallbackGen++;
              if (snapTimer) { clearInterval(snapTimer); snapTimer = null; }
            }
          };
          videoEl.onloadeddata = promoteWebRTC;
          videoEl.onplaying = promoteWebRTC;
          videoEl.muted = audioMuted;
          videoEl.play().catch(() => {
            if (videoEl && !audioMuted) {
              videoEl.muted = true;
              videoEl.play().catch(() => {});
              audioAutoplayBlocked = true;
              armAudioGestureUnlock();
            }
          });
        }
      };
      const onConnDrop = () => {
        if (wgen !== webrtcGen) return;
        const st = conn.iceConnectionState || conn.connectionState;
        if (st === 'failed' || st === 'disconnected' || st === 'closed') {
          if (webrtcActive) {
            webrtcActive = false;
            startLiveFallback(true);
          }
        }
      };
      conn.oniceconnectionstatechange = onConnDrop;
      conn.onconnectionstatechange = onConnDrop;

      const offer = await conn.createOffer();
      await conn.setLocalDescription(offer);

      await new Promise<void>((resolve) => {
        if (conn.iceGatheringState === 'complete') { resolve(); return; }
        const done = () => {
          conn.removeEventListener('icegatheringstatechange', onGather);
          resolve();
        };
        const onGather = () => {
          if (conn.iceGatheringState === 'complete') done();
        };
        conn.addEventListener('icegatheringstatechange', onGather);
        setTimeout(done, 1500);
      });

      if (wgen !== webrtcGen) return;
      const localSdp = conn.localDescription?.sdp || offer.sdp || '';
      const r = await apiFetch('/api/webrtc/offer', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ sdp: localSdp, mode: withTalk ? 'talk' : 'view' }),
      });
      if (!r.ok) throw new Error('WebRTC belum siap');
      const d = await r.json();
      if (wgen !== webrtcGen) return;
      await conn.setRemoteDescription({ type: 'answer', sdp: d.sdp });
    } catch {
      if (wgen === webrtcGen) {
        webrtcActive = false;
        if (withTalk) {
          stopTalkTracks();
          toast('WebRTC 2-arah belum tersambung — coba tombol Kirim Pesan Suara', true);
        }
      }
    }
  }

  async function refreshStatus() {
    try {
      const r = await apiFetch('/api/status');
      if (r.status === 401) { logout(); return; }
      if (r.ok) {
        const prevV9 = isLegacyV9;
        status = await r.json();
        isLegacyV9 = Boolean(status && !status.version && (status.detektor !== undefined || status.camera_diag !== undefined));
        if (!prevV9 && isLegacyV9 && tab === 'live') {
          startLiveFallback(false);
        }
        if (status?.ai?.primary_model) dsModel = status.ai.primary_model;
        if (status?.tunnel?.url && status.tunnel.url !== remoteUrl) {
          remoteUrl = status.tunnel.url;
          saveDualUrls(lanUrl, remoteUrl);
        }
        const tgTs = status?.tg_bot?.last_command_ts || '';
        const tgCmd = status?.tg_bot?.last_command || '';
        if (tgTs) {
          if (lastTgCmdTs && tgTs !== lastTgCmdTs) {
            toast(`🤖 Sinkron Telegram: ${tgCmd}`);
            if (tab === 'events') loadEvents();
            else if (tab === 'drive') loadDrive();
          }
          lastTgCmdTs = tgTs;
        }
        syncSirenAudio(Boolean(status?.siren_active || status?.siren?.active));
      }
    } catch {}
  }

  async function loadEvents() {
    const [er, ar] = await Promise.all([
      apiFetch(`/api/events?limit=60&suspicious_only=${eventsSus}&q=${encodeURIComponent(eventsQ)}`),
      apiFetch('/api/analytics?days=7'),
    ]);
    if (er.ok) events = (await er.json()).events || [];
    if (ar.ok) analytics = await ar.json();
  }

  async function loadPlates() {
    const r = await apiFetch('/api/plates?limit=100');
    if (r.ok) plates = (await r.json()).plates || [];
  }

  async function loadDrive() {
    const [qr, fr, lr, tr] = await Promise.all([
      apiFetch('/api/gdrive/quota'),
      apiFetch(`/api/gdrive/files?folder=${encodeURIComponent(driveFolder)}&limit=40`),
      apiFetch('/api/recordings/local?limit=40'),
      apiFetch('/api/timelapse/list'),
    ]);
    if (qr.ok) driveQuota = await qr.json();
    if (fr.ok) driveFiles = (await fr.json()).files || [];
    if (lr.ok) localRecs = (await lr.json()).files || [];
    if (tr.ok) {
      const td = await tr.json();
      timelapseList = td.videos || [];
      timelapseFramesToday = td.frames_today || 0;
    }
  }

  async function buildTimelapse() {
    timelapseBusy = true;
    const r = await apiFetch('/api/timelapse/build', { method: 'POST' });
    const d = await r.json();
    toast(d.message || 'Timelapse selesai', !d.ok);
    timelapseBusy = false;
    loadDrive();
  }

  async function loadAdminConfig() {
    if (role !== 'admin') return;
    const r = await apiFetch('/api/config/all');
    if (!r.ok) return;
    const d = await r.json();
    cfgAll = d;
    rtspUrl = d.rtsp_url || '';
    dangerRoi = d.danger_roi || '';
    loiterSec = Number(d.loiter_seconds || 15);
    quietStart = d.quiet_start || '';
    quietEnd = d.quiet_end || '';
    roiBox = parseRoiBox(dangerRoi);
    if (d.gdrive) {
      gdMode = d.gdrive.mode || 'all_with_24h';
      gdDeleteLocal = d.gdrive.delete_local !== false;
      gdQuotaGb = Number(d.gdrive.quota_gb || 100);
    }
    if (d.r2) {
      r2Mode = d.r2.mode || 'suspicious';
      r2Endpoint = d.r2.endpoint || '';
      r2Bucket = d.r2.bucket || '';
    }
    if (d.notify) {
      tgChatId = d.notify.telegram_chat_id || '';
      discordUrl = d.notify.discord_webhook_url || '';
      waTarget = d.notify.wa_target || '';
      dailyEnabled = d.notify.daily_report_enabled !== false;
      dailyTime = d.notify.daily_report_time || '06:00';
    }
    if (status?.patrol) {
      patEnabled = status.patrol.enabled !== false;
      patStart = status.patrol.time_start || '00:00';
      patEnd = status.patrol.time_end || '23:59';
      patInterval = Number(status.patrol.interval_min || 30);
      patMode = status.patrol.mode || 'sweep';
      patSendPhoto = status.patrol.send_photo !== false;
    }
    if (d.audio) {
      audioMode = (d.audio.denoise_level || 'strong') as any;
      audioGain = Number(d.audio.gain || 1.4);
      audioRecClean = d.audio.denoise_record !== false;
      twoWayEnabled = d.audio.two_way_enabled !== false;
    }
    if (d.siren) {
      sirenAutoEnabled = d.siren.auto_enabled !== false;
      sirenLightAuto = d.siren.light_auto !== false;
      sirenPushCamera = d.siren.push_camera !== false;
      nightVisionMode = (d.siren.night_vision_mode || 'auto') as any;
      nightStart = d.siren.night_start || '18:00';
      nightEnd = d.siren.night_end || '06:00';
      nightPersonAction = (d.siren.night_person_action || 'siaga') as any;
      cameraLightMode = (d.siren.camera_light_mode || 'auto') as any;
    }
  }

  async function refreshAll() {
    await refreshStatus();
    await Promise.all([loadEvents(), loadPlates(), loadDrive(), loadAdminConfig()]);
  }

  async function toggleAlarm() {
    const next = !status?.instant_alarm;
    const r = await apiFetch('/api/alarm', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ enabled: next }),
    });
    if (r.ok) {
      toast(next ? '🔔 Mode Siaga Penuh AKTIF!' : 'Mode Siaga Penuh dimatikan');
      refreshStatus();
    }
  }

  async function togglePrivacy() {
    const next = !status?.privacy_mode;
    const r = await apiFetch('/api/privacy', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ enabled: next }),
    });
    if (r.ok) {
      toast(next ? '🙈 Mode Privasi AKTIF (deteksi dijeda)' : '👁️ Mode Privasi dimatikan');
      refreshStatus();
    }
  }

  function parseRoiBox(raw: string) {
    const p = (raw || '').split(',').map((v) => parseFloat(v.trim()));
    if (p.length === 4 && p.every((n) => !Number.isNaN(n)) && p[2] > p[0] && p[3] > p[1]) {
      return { x1: p[0], y1: p[1], x2: p[2], y2: p[3] };
    }
    return null;
  }

  function onRoiPointerDown(e: PointerEvent) {
    const rect = (e.currentTarget as HTMLElement).getBoundingClientRect();
    const x = Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width));
    const y = Math.max(0, Math.min(1, (e.clientY - rect.top) / rect.height));
    roiDragStart = { x, y };
    roiBox = { x1: x, y1: y, x2: x, y2: y };
  }

  function onRoiPointerMove(e: PointerEvent) {
    if (!roiDragStart) return;
    const rect = (e.currentTarget as HTMLElement).getBoundingClientRect();
    const x = Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width));
    const y = Math.max(0, Math.min(1, (e.clientY - rect.top) / rect.height));
    roiBox = {
      x1: Math.min(roiDragStart.x, x),
      y1: Math.min(roiDragStart.y, y),
      x2: Math.max(roiDragStart.x, x),
      y2: Math.max(roiDragStart.y, y),
    };
  }

  function onRoiPointerUp() {
    if (!roiDragStart || !roiBox) { roiDragStart = null; return; }
    roiDragStart = null;
    if ((roiBox.x2 - roiBox.x1) > 0.03 && (roiBox.y2 - roiBox.y1) > 0.03) {
      dangerRoi = `${roiBox.x1.toFixed(3)},${roiBox.y1.toFixed(3)},${roiBox.x2.toFixed(3)},${roiBox.y2.toFixed(3)}`;
    } else {
      roiBox = parseRoiBox(dangerRoi);
    }
  }

  async function saveDangerZone(clear = false) {
    if (clear) { dangerRoi = ''; roiBox = null; }
    const r = await apiFetch('/api/config/danger-zone', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        danger_roi: dangerRoi,
        loiter_seconds: loiterSec,
        quiet_start: quietStart,
        quiet_end: quietEnd,
      }),
    });
    toast(r.ok ? (clear ? 'Zona Terlarang dihapus' : 'Zona Terlarang & Anti Mondar-Mandir disimpan!') : 'Gagal menyimpan zona', !r.ok);
    refreshStatus();
  }

  async function movePTZ(direction: string) {
    const r = await apiFetch('/api/ptz/move', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ direction, duration: 0.8 }),
    });
    const d = await r.json();
    toast(d.message || `PTZ ${direction}`, !d.ok);
  }

  async function stopPTZ() {
    const r = await apiFetch('/api/ptz/stop', { method: 'POST' });
    const d = await r.json();
    toast(d.message || 'PTZ berhenti', !d.ok);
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

  async function saveCamera() {
    const r = await apiFetch('/api/config/camera', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ rtsp_url: rtspUrl }),
    });
    toast(r.ok ? 'URL kamera RTSP diperbarui!' : 'URL RTSP tidak valid', !r.ok);
  }

  async function savePatrol() {
    const r = await apiFetch('/api/ptz/patrol-config', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        enabled: patEnabled, time_start: patStart, time_end: patEnd,
        interval_min: patInterval, mode: patMode, step_sec: 1.2,
        send_photo: patSendPhoto,
      }),
    });
    toast(r.ok ? 'Jadwal Patroli & Foto 3 Kanal disimpan!' : 'Gagal menyimpan patroli', !r.ok);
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

  async function saveStorage() {
    const r = await apiFetch('/api/config/storage', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        gdrive_mode: gdMode, gdrive_delete_local: gdDeleteLocal, gdrive_quota_gb: gdQuotaGb,
        r2_mode: r2Mode, r2_endpoint: r2Endpoint, r2_bucket: r2Bucket,
        r2_access_key_id: r2Ak.trim(), r2_secret_access_key: r2Sk.trim(),
      }),
    });
    r2Ak = ''; r2Sk = '';
    toast(r.ok ? 'Pengaturan Google Drive & Cloudflare R2 disimpan!' : 'Gagal menyimpan penyimpanan', !r.ok);
    refreshStatus();
  }

  async function testR2() {
    const r = await apiFetch('/api/r2/test', { method: 'POST' });
    const d = await r.json();
    toast(d.message || 'Tes R2 selesai', !d.ok);
  }

  async function syncDriveNow() {
    const r = await apiFetch('/api/gdrive/sync-now', { method: 'POST' });
    const d = await r.json();
    toast(d.ok ? `Sync selesai: +${d.uploaded || 0} upload, -${d.deleted || 0} lokal dihapus` : (d.error || 'Sync gagal'), !d.ok);
    loadDrive();
  }

  async function saveNotify() {
    const r = await apiFetch('/api/config/notify', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        telegram_token: tgToken.trim(), telegram_chat_id: tgChatId,
        discord_webhook_url: discordUrl, fonnte_token: fonnteTok.trim(), wa_target: waTarget,
        daily_report_enabled: dailyEnabled, daily_report_time: dailyTime,
      }),
    });
    tgToken = ''; fonnteTok = '';
    toast(r.ok ? 'Pengaturan Bot Telegram, WA & Discord disimpan!' : 'Gagal menyimpan notifikasi', !r.ok);
  }

  async function testNotify() {
    const r = await apiFetch('/api/notify/test', { method: 'POST' });
    const d = await r.json();
    const res = d.results || {};
    toast(`Tes kirim -> Telegram:${res.telegram ? 'OK' : '-'}, Discord:${res.discord ? 'OK' : '-'}, WA:${res.whatsapp ? 'OK' : '-'}`);
  }

  async function createViewer(e: Event) {
    e.preventDefault();
    const r = await apiFetch('/api/users/create-viewer', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ email: viewerEmail.trim(), password: viewerPass }),
    });
    const d = await r.json();
    toast(d.message || d.detail || 'Selesai', !r.ok);
    if (r.ok) {
      viewerEmail = ''; viewerPass = '';
      if (cfgAll) cfgAll.roles = d.roles;
    }
  }

  async function loadAudit() {
    const r = await apiFetch('/api/audit/logs?limit=60');
    if (r.ok) auditLogs = (await r.json()).logs || [];
  }

  let filteredPlates = $derived(
    plates.filter((p) => !platesQ.trim() || String(p.plate || '').includes(platesQ.trim().toUpperCase()))
  );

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
    const onBaseChanged = () => {
      const remNow = isUsingRemote();
      usingRemote = remNow;
      toast(remNow ? '🌐 Beralih otomatis ke Akses Luar Rumah (Tunnel)' : '🏠 Beralih ke Wi-Fi Rumah (LAN)');
      if (authed && tab === 'live') startWebRTC();
    };
    window.addEventListener('cctv-api-base-changed', onBaseChanged);
    const timer = setInterval(() => {
      if (authed) {
        refreshStatus();
      }
    }, 5000);
    return () => {
      window.removeEventListener('cctv-api-base-changed', onBaseChanged);
      clearInterval(timer);
      stopLiveStreams();
    };
  });
</script>

{#if toastMsg}
  <div class="fixed top-4 right-4 z-50 rounded-xl px-4 py-3 text-sm font-semibold shadow-2xl border {toastErr ? 'bg-rose-950/95 border-rose-500/40 text-rose-100' : 'bg-emerald-950/95 border-emerald-500/40 text-emerald-100'}">
    {toastMsg}
  </div>
{/if}

{#if !authed}
  <main class="min-h-screen flex items-center justify-center p-4 bg-gradient-to-b from-[#060911] to-[#0c1322]">
    <form onsubmit={doLogin} class="w-full max-w-md rounded-2xl border border-white/10 bg-slate-900/85 p-6 shadow-2xl backdrop-blur">
      <div class="flex items-center gap-3 mb-6">
        <div class="h-11 w-11 rounded-xl bg-emerald-500/20 border border-emerald-500/30 flex items-center justify-center text-emerald-400">
          <Shield size={24} />
        </div>
        <div>
          <h1 class="text-xl font-bold tracking-tight">CCTV Satpam v14</h1>
          <p class="text-xs text-slate-400">Sirine &amp; Lampu · Mode Malam · 2-Way Audio · Anti-Noise</p>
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
          <label for="inp-rem" class="block text-xs font-semibold text-slate-300 mb-1">Server Luar Rumah (Direct Tunnel / Tailscale · Opsional)</label>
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
          {loginBusy ? 'Menyambungkan...' : 'Masuk Command Center'}
        </button>
      </div>
    </form>
  </main>
{:else}
  <div class="min-h-screen flex flex-col">
    <!-- Top Header -->
    <header style="padding-top: max(0.75rem, env(safe-area-inset-top));" class="sticky top-0 z-30 border-b border-white/10 bg-[#070b14]/90 backdrop-blur px-4 py-3 flex items-center justify-between gap-2">
      <div class="flex items-center gap-2.5 min-w-0">
        <Shield class="text-emerald-400 shrink-0" size={22} />
        <div class="min-w-0">
          <div class="font-bold text-sm leading-tight truncate">CCTV Satpam <span class="text-emerald-400">v14</span></div>
          <div class="text-[11px] text-slate-400 truncate">{email} · <span class="uppercase font-semibold {role === 'admin' ? 'text-emerald-400' : 'text-sky-400'}">{role === 'admin' ? 'Admin' : 'View-Only'}</span></div>
        </div>
      </div>

      <div class="flex items-center gap-1.5 text-xs shrink-0">
        <button onclick={() => showConnModal = true} title="Atur Koneksi Wi-Fi / Luar Rumah" class="inline-flex items-center gap-1 px-2.5 py-1 rounded-full border text-[11px] font-semibold transition {usingRemote ? 'border-sky-500/40 bg-sky-500/15 text-sky-300' : 'border-emerald-500/35 bg-emerald-500/15 text-emerald-300'}">
          {usingRemote ? '🌐 Luar Rumah' : '🏠 Wi-Fi'}
        </button>
        <span class="hidden sm:inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full border border-white/10 bg-white/5">
          <span class="h-2 w-2 rounded-full {(status?.detector_online || status?.detektor === 'AKTIF' || (status?.fps > 0)) ? 'bg-emerald-400' : 'bg-amber-400'}"></span>
          {(status?.detector_online || status?.detektor === 'AKTIF' || (status?.fps > 0)) ? `Live ${status.fps || 0} FPS` : 'Menghubungkan...'}
        </span>
        <span class="hidden md:inline-flex items-center gap-1 px-2.5 py-1 rounded-full border border-white/10 bg-white/5 text-slate-300">
          Disk {status?.disk_free_gb ?? '-'} GB
        </span>
        <button onclick={logout} title="Keluar" class="p-2 rounded-lg bg-white/5 hover:bg-rose-500/20 text-slate-300 hover:text-rose-300">
          <LogOut size={16} />
        </button>
      </div>
    </header>

    <main class="flex-1 max-w-6xl w-full mx-auto p-4 pb-28 space-y-4">
      <audio bind:this={sirenEl} src={mediaUrl('/api/siren/sound.mp3')} preload="auto" loop class="hidden"></audio>
      {#if status?.siren_active || status?.siren?.active}
        <div class="rounded-2xl border-2 border-rose-400 bg-rose-950/95 p-4 flex flex-wrap items-center justify-between gap-3 shadow-2xl animate-pulse">
          <div class="space-y-0.5">
            <div class="font-black text-base text-rose-100">🚨🚨 ALARM SIRINE DARURAT SEDANG BERBUNYI!</div>
            <div class="text-xs text-rose-200">{status?.siren?.reason || 'Bahaya / maling terdeteksi'} · Lampu CCTV: <b>{status?.siren?.light_active ? 'MENYALA' : 'Standby'}</b></div>
          </div>
          <button onclick={stopActiveSiren} class="px-5 py-2.5 rounded-xl bg-white text-rose-700 font-black text-sm shadow-lg hover:bg-rose-100">
            🛑 MATIKAN SIRINE
          </button>
        </div>
      {/if}
      {#if tab === 'live'}
        <section class="rounded-2xl border border-white/10 bg-slate-900/70 overflow-hidden shadow-xl">
          <div bind:this={videoWrapEl} class="relative aspect-video bg-black flex items-center justify-center overflow-hidden">
            <div class="w-full h-full transition-transform duration-200 relative" style="transform: scale({liveZoom}); transform-origin: center; {nightFilterStyle()}">
              <video bind:this={videoEl} autoplay playsinline muted={audioMuted} crossorigin="anonymous" class="w-full h-full object-contain {webrtcActive ? '' : 'hidden'}">
                <track kind="captions" />
              </video>
              {#if !webrtcActive}
                {#if liveMode === 'mjpeg' && mjpegSrc}
                  <img src={mjpegSrc} alt="Live CCTV Stream" onerror={() => startLiveFallback(false)} class="w-full h-full object-contain" />
                {:else if snapSrc}
                  <img src={snapSrc} alt="Live CCTV" class="w-full h-full object-contain" />
                {:else}
                  <div class="text-slate-500 text-sm h-full flex flex-col items-center justify-center gap-2">
                    <Video size={36} />
                    <span>{status?.privacy_mode ? 'Mode Privasi Aktif (Kamera Dijeda)' : 'Menunggu stream kamera...'}</span>
                  </div>
                {/if}
              {/if}
              {#if parseRoiBox(status?.danger_roi || '')}
                {@const z = parseRoiBox(status.danger_roi)!}
                <div class="absolute border-2 border-rose-500 bg-rose-500/20 pointer-events-none" style="left:{z.x1*100}%;top:{z.y1*100}%;width:{(z.x2-z.x1)*100}%;height:{(z.y2-z.y1)*100}%">
                  <span class="text-[10px] font-bold bg-rose-600 text-white px-1.5 py-0.5 rounded-br">ZONA TERLARANG</span>
                </div>
              {/if}
            </div>
            <div class="absolute top-3 left-3 flex flex-wrap items-center gap-2">
              <span class="px-2.5 py-1 rounded-full text-[11px] font-bold bg-black/75 border border-white/15 {(webrtcActive || liveMode === 'mjpeg') ? 'text-emerald-400' : 'text-amber-300'}">
                {webrtcActive ? '● WebRTC Real-Time' : liveMode === 'mjpeg' ? '● Live Stream MJPEG' : liveMode === 'v9' ? '● Mode Kompatibel v9' : '● Live Snapshot'}
              </span>
              {#if status?.instant_alarm}
                <span class="px-2.5 py-1 rounded-full text-[11px] font-bold bg-rose-600/90 text-white animate-pulse">🔔 SIAGA PENUH</span>
              {/if}
              {#if status?.privacy_mode}
                <span class="px-2.5 py-1 rounded-full text-[11px] font-bold bg-amber-600/90 text-white">🙈 MODE PRIVASI</span>
              {/if}
              {#if status?.night_active || (nightVisionMode !== 'off' && nightVisionMode !== 'auto')}
                <span class="px-2.5 py-1 rounded-full text-[11px] font-bold bg-indigo-600/90 text-white flex items-center gap-1"><Moon size={11} /> MALAM ({nightVisionMode.toUpperCase()})</span>
              {/if}
              {#if status?.siren?.light_active}
                <span class="px-2.5 py-1 rounded-full text-[11px] font-bold bg-yellow-500/90 text-slate-950 flex items-center gap-1"><Lightbulb size={11} /> LAMPU ON</span>
              {/if}
            </div>
            <div class="absolute bottom-3 left-3 flex items-center gap-1 bg-black/75 border border-white/15 rounded-lg p-1 text-[11px]">
              <ZoomIn size={13} class="mx-1 text-slate-300" />
              {#each [1, 1.5, 2, 3] as zf}
                <button onclick={() => liveZoom = zf} class="px-1.5 py-0.5 rounded {liveZoom === zf ? 'bg-emerald-500 text-slate-950 font-bold' : 'text-slate-300'}">{zf}x</button>
              {/each}
            </div>
            <div class="absolute bottom-3 right-3 flex items-center gap-2">
              <a href={mediaUrl(isLegacyV9 ? '/live.jpg' : '/api/live.jpg')} target="_blank" rel="noopener" title="Foto Snapshot" class="p-2 rounded-lg bg-black/75 hover:bg-black border border-white/15 text-xs"><Camera size={14} /></a>
              <button onclick={() => { try { window.AndroidBridge?.enterPiP?.(); } catch {} }} title="Mode PiP" class="p-2 rounded-lg bg-black/75 hover:bg-black border border-white/15 text-xs"><PictureInPicture2 size={14} /></button>
              <button onclick={() => videoWrapEl?.requestFullscreen?.()} title="Layar Penuh" class="p-2 rounded-lg bg-black/75 hover:bg-black border border-white/15 text-xs"><Maximize2 size={14} /></button>
              <button onclick={() => startWebRTC(talkActive)} class="px-3 py-1.5 rounded-lg bg-black/75 hover:bg-black border border-white/15 text-xs font-semibold flex items-center gap-1.5">
                <RefreshCw size={13} /> {isLegacyV9 ? 'Refresh' : 'WebRTC'}
              </button>
            </div>
          </div>

          <!-- Hidden live denoised MP3 stream for MJPEG/non-WebRTC audio (anti-delay drift guard) -->
          {#if liveAudioSrc}
            <audio bind:this={liveAudioEl} src={liveAudioSrc} autoplay crossorigin="anonymous" ontimeupdate={catchUpLiveAudioDrift} class="hidden"></audio>
          {/if}
          {#if audioAutoplayBlocked && !audioMuted}
            <div class="px-3 py-1.5 bg-amber-500/15 border-t border-amber-500/30 text-amber-200 text-[11px] flex items-center justify-between">
              <span>🔊 Browser memblokir suara otomatis — ketuk layar untuk mendengar suara live realtime.</span>
              <button onclick={() => { audioAutoplayBlocked = false; if (webrtcActive && videoEl) { videoEl.muted = false; applyDspToElement(videoEl); videoEl.play().catch(() => {}); } else startFallbackAudioIfUnmuted(); }} class="px-2 py-0.5 rounded bg-amber-500 text-slate-950 font-bold">Aktifkan</button>
            </div>
          {/if}

          <!-- Studio Audio (Anti-Noise) & Komunikasi Dua Arah Bar -->
          <div class="px-3 py-2.5 border-t border-white/10 bg-slate-950/60 flex flex-wrap items-center justify-between gap-2 text-xs">
            <div class="flex flex-wrap items-center gap-2">
              <button onclick={toggleLiveAudio} class="px-3 py-1.5 rounded-xl font-bold flex items-center gap-1.5 border transition {audioMuted ? 'bg-white/5 border-white/15 text-slate-300' : 'bg-emerald-500/20 border-emerald-500/40 text-emerald-300'}">
                {#if audioMuted}<VolumeX size={14} /> Dengar Live{:else}<Volume2 size={14} /> Suara Aktif{/if}
              </button>
              {#if role === 'admin'}
                <button onclick={toggleTwoWayTalk} class="px-3 py-1.5 rounded-xl font-bold flex items-center gap-1.5 border transition {talkActive ? 'bg-rose-600 border-rose-400 text-white animate-pulse' : 'bg-sky-500/20 border-sky-500/40 text-sky-300 hover:bg-sky-500/30'}">
                  {#if talkActive}<MicOff size={14} /> Matikan Interkom{:else}<Mic size={14} /> Bicara 2-Arah{/if}
                </button>
                <button disabled={pttBusy} onclick={togglePushToTalkClip} class="px-3 py-1.5 rounded-xl font-semibold flex items-center gap-1.5 border transition {pttRecording ? 'bg-rose-500 border-rose-300 text-white' : 'bg-white/10 border-white/15 text-slate-200 hover:bg-white/15'} disabled:opacity-50">
                  <Send size={13} /> {pttBusy ? 'Mengirim...' : pttRecording ? 'Stop & Kirim' : 'Pesan Suara'}
                </button>
              {/if}
            </div>
            <div class="flex items-center gap-2">
              <span class="hidden sm:inline text-[11px] text-slate-400 flex items-center gap-1"><Headphones size={12} /></span>
              <select bind:value={audioMode} onchange={() => { updateAllAudioDsp(); if (!audioMuted && !webrtcActive && !isLegacyV9) { liveAudioSrc = mediaUrl(`/api/audio/live.mp3?level=${encodeURIComponent(audioMode)}&gain=${audioGain}&t=${Date.now()}`); } }} class="rounded-lg bg-slate-900 border border-white/15 px-2 py-1 text-[11px]">
                <option value="strong">Anti-Noise Kuat</option>
                <option value="voice">Fokus Suara</option>
                <option value="light">Ringan</option>
                <option value="off">Asli</option>
              </select>
              <label class="flex items-center gap-1 text-[11px] text-slate-300">
                <span>{audioGain.toFixed(1)}x</span>
                <input type="range" min="0.8" max="3.0" step="0.1" bind:value={audioGain} oninput={updateAllAudioDsp} class="w-16 accent-emerald-400" />
              </label>
            </div>
            {#if talkActive || pttRecording}
              <div class="w-full h-1.5 rounded-full bg-white/10 overflow-hidden mt-0.5">
                <div class="h-full bg-gradient-to-r from-emerald-400 to-sky-400 transition-all duration-75" style="width:{micLevel}%"></div>
              </div>
            {/if}
          </div>

          {#if isLegacyV9}
            <div class="mx-3 mt-3 px-3 py-2 rounded-xl bg-amber-500/15 border border-amber-500/35 text-amber-200 text-xs">
              Server laptop masih menjalankan <b>v9</b>. Klik ganda <b>UPDATE_KE_V10_KLIK_GANDA.bat</b> di laptop server untuk mengaktifkan <b>v12.1 + WebRTC Real-Time</b>.
            </div>
          {/if}

          <!-- Telemetry Grid -->
          <div class="grid grid-cols-2 sm:grid-cols-4 gap-2 p-3 border-t border-white/10 text-xs">
            <div class="rounded-xl bg-slate-950/70 p-2.5 border border-white/5">
              <div class="text-slate-400">Pusat Video go2rtc</div>
              <div class="font-bold mt-0.5 {status?.hub?.hub_up ? 'text-emerald-400' : 'text-amber-400'}">
                {status?.hub?.hub_up ? 'Aktif (1 Koneksi EZVIZ)' : 'Cadangan RTSP'}
              </div>
            </div>
            <div class="rounded-xl bg-slate-950/70 p-2.5 border border-white/5">
              <div class="text-slate-400">Perekam 24 Jam</div>
              <div class="font-bold mt-0.5 {status?.recorder_running ? 'text-emerald-400' : 'text-amber-300'}">
                {status?.recorder_running ? 'Merekam Aktif' : 'Menunggu Kamera'}
              </div>
            </div>
            <div class="rounded-xl bg-slate-950/70 p-2.5 border border-white/5">
              <div class="text-slate-400">Bot Telegram 2-Arah</div>
              <div class="font-bold mt-0.5 truncate {status?.tg_bot_active ? 'text-emerald-400' : 'text-slate-400'}">
                {status?.tg_bot_active ? (status?.tg_bot?.last_command ? `Terakhir: ${status.tg_bot.last_command}` : 'Aktif (/menu, /foto)') : 'Belum Aktif'}
              </div>
              {#if role === 'admin' && status?.tg_bot_active}
                <button onclick={async () => { const r = await apiFetch('/api/telegram/send-menu', { method: 'POST' }); const d = await r.json(); toast(d.message || 'Terkirim', !d.ok); }} class="mt-1.5 text-[10px] px-2 py-0.5 rounded bg-emerald-500/20 border border-emerald-500/35 text-emerald-300 font-semibold hover:bg-emerald-500/30">
                  Kirim Panel ke Telegram
                </button>
              {/if}
            </div>
            <div class="rounded-xl bg-slate-950/70 p-2.5 border border-white/5">
              <div class="text-slate-400">Pool DeepSeek AI</div>
              <div class="font-bold mt-0.5 text-emerald-300">
                {status?.ai?.keys_total || 0} Key · {status?.ai?.primary_model || 'v4-flash'}
              </div>
            </div>
          </div>

          {#if status?.tunnel?.url}
            <div class="px-3 pb-3 flex flex-wrap items-center justify-between gap-2 text-xs">
              <div class="px-3 py-2 rounded-xl bg-emerald-950/40 border border-emerald-500/20 text-emerald-200 flex-1 truncate">
                Akses Luar Rumah (Direct Tunnel): <b>{status.tunnel.url}</b>
              </div>
              <button onclick={() => { navigator.clipboard?.writeText?.(status.tunnel.url); toast('Link Direct Tunnel disalin!'); }} class="px-3 py-2 rounded-xl bg-white/10 hover:bg-white/15 font-semibold">Salin Link</button>
            </div>
          {/if}
        </section>

        <!-- AI Person Profiler & Behavioral Threat Intelligence v16.0 -->
        {@const activePerson = livePersonProfile || status?.latest_person}
        <section class="rounded-2xl border border-white/10 bg-slate-900/75 p-4 space-y-3 shadow-lg">
          <div class="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h2 class="text-sm font-bold flex items-center gap-2">
                <span>🕵️ Intelijen Profil Orang &amp; Gerak-Gerik</span>
                {#if activePerson?.danger_verdict}
                  <span class="px-2 py-0.5 rounded-full text-[10px] font-black border {personVerdictStyle(activePerson.danger_verdict)}">
                    {activePerson.danger_verdict} · {activePerson.threat_score ?? 0}/100
                  </span>
                {/if}
              </h2>
              <p class="text-[11px] text-slate-400">Otomatis membaca aktivitas, pakaian, ciri fisik &amp; potensi bahaya secara real-time.</p>
            </div>
            <button disabled={livePersonBusy} onclick={analyzePersonNow} class="px-3 py-1.5 rounded-xl bg-emerald-500/20 hover:bg-emerald-500/30 border border-emerald-500/35 text-emerald-200 text-xs font-bold disabled:opacity-50">
              {livePersonBusy ? 'Menganalisa...' : '🔍 Analisa Orang Sekarang'}
            </button>
          </div>
          {#if activePerson?.activity}
            <div class="w-full h-1.5 rounded-full bg-slate-800 overflow-hidden">
              <div class="h-full transition-all duration-300 {personBarColor(activePerson.threat_score ?? 0)}" style="width:{Math.max(4, Math.min(100, activePerson.threat_score ?? 0))}%"></div>
            </div>
            <div class="grid sm:grid-cols-2 gap-2 text-xs">
              <div class="rounded-xl bg-slate-950/80 border border-white/10 p-2.5">
                <div class="text-[10px] uppercase tracking-wider text-slate-400 font-bold">Sedang Apa</div>
                <div class="text-slate-100 mt-0.5 font-medium">{activePerson.activity}</div>
              </div>
              <div class="rounded-xl bg-slate-950/80 border border-white/10 p-2.5">
                <div class="text-[10px] uppercase tracking-wider text-slate-400 font-bold">Pakaian</div>
                <div class="text-slate-100 mt-0.5">{activePerson.clothing}</div>
              </div>
              <div class="rounded-xl bg-slate-950/80 border border-white/10 p-2.5">
                <div class="text-[10px] uppercase tracking-wider text-slate-400 font-bold">Ciri-Ciri &amp; Bawaan</div>
                <div class="text-slate-100 mt-0.5">{activePerson.traits}</div>
              </div>
              <div class="rounded-xl bg-slate-950/80 border border-white/10 p-2.5">
                <div class="text-[10px] uppercase tracking-wider text-slate-400 font-bold">Gerak-Gerik &amp; Penilaian Bahaya</div>
                <div class="text-slate-100 mt-0.5">{activePerson.behavior}</div>
              </div>
            </div>
            {#if livePersonSummary}
              <p class="text-xs text-emerald-200/90 bg-emerald-950/30 border border-emerald-500/20 rounded-xl p-2.5">🤖 {livePersonSummary}</p>
            {/if}
            <div class="text-[10px] text-slate-500 flex justify-between">
              <span>Identitas: <b class="text-slate-200">{activePerson.identity_label || 'Belum teridentifikasi'}</b> · {activePerson.ts || '-'}</span>
              <span>{activePerson.ai_refined ? 'Diperkaya DeepSeek AI' : 'Analisa CV Lokal Realtime'}</span>
            </div>
          {:else}
            <p class="text-xs text-slate-400 bg-slate-950/60 border border-white/5 rounded-xl p-3">
              {livePersonSummary || 'Belum ada orang terdeteksi di depan kamera. Profil pakaian, ciri-ciri & gerak-gerik akan muncul otomatis saat orang terlihat.'}
            </p>
          {/if}
          {#if role === 'admin'}
            <div class="pt-1 border-t border-white/10 flex flex-wrap items-center gap-2 text-xs">
              <span class="text-slate-400">👨‍👩‍👧‍👦 Wajah Keluarga ({status?.known_faces_count || 0}):</span>
              <input bind:value={newFaceName} placeholder="Nama (misal: Ayah)" class="flex-1 min-w-[120px] rounded-lg bg-slate-950 border border-white/10 px-2.5 py-1 text-xs" />
              <button disabled={faceBusy} onclick={registerFamilyFace} class="px-3 py-1 rounded-lg bg-sky-500/20 border border-sky-400/40 text-sky-200 font-bold disabled:opacity-50">
                {faceBusy ? '...' : '+ Daftar Wajah Live'}
              </button>
            </div>
          {/if}
        </section>

        <!-- Admin Quick Controls (v17.0: Mode Siaga Manual + PTZ Preset Posisi + Default DIAM) -->
        {#if role === 'admin'}
          <section class="grid sm:grid-cols-2 gap-4">
            <div class="rounded-2xl border border-white/10 bg-slate-900/70 p-4 flex flex-col justify-between gap-3">
              <div>
                <h2 class="text-sm font-bold flex items-center justify-between gap-2">
                  <span class="flex items-center gap-2">
                    {#if status?.instant_alarm}<BellRing size={16} class="text-rose-400" />{:else}<Bell size={16} class="text-emerald-400" />{/if}
                    Mode Siaga Manual &amp; Keamanan
                  </span>
                  <span class="text-[10px] px-2 py-0.5 rounded-full font-bold {status?.instant_alarm ? 'bg-rose-500/25 text-rose-200 border border-rose-400/50' : 'bg-slate-800 text-slate-400'}">
                    {status?.instant_alarm ? 'SIAGA AKTIF' : 'NORMAL'}
                  </span>
                </h2>
                <p class="text-xs text-slate-400 mt-1">Mode Siaga hanya aktif saat Anda nyalakan manual. Keluarga terdaftar tidak memicu alarm palsu.</p>
              </div>
              <div class="grid grid-cols-2 gap-2">
                <button onclick={toggleAlarm} class="col-span-2 py-2.5 rounded-xl font-black text-xs {status?.instant_alarm ? 'bg-rose-600 text-white shadow-lg shadow-rose-600/30' : 'bg-emerald-500/20 border border-emerald-500/40 text-emerald-200 hover:bg-emerald-500/30'}">
                  {status?.instant_alarm ? '🔓 MATIKAN MODE SIAGA' : '🛡️ AKTIFKAN MODE SIAGA'}
                </button>
                <button onclick={() => { if (status?.siren_active || status?.siren?.active) stopActiveSiren(); else triggerManualSiren(); }} class="py-2 rounded-xl font-bold text-xs flex items-center justify-center gap-1 {status?.siren_active || status?.siren?.active ? 'bg-rose-600 text-white animate-pulse' : 'bg-rose-500/20 border border-rose-500/40 text-rose-200 hover:bg-rose-500/30'}">
                  <BellRing size={13} /> {status?.siren_active || status?.siren?.active ? '🛑 Matikan Sirine' : '🚨 Sirine'}
                </button>
                <button onclick={toggleCameraLight} class="py-2 rounded-xl font-bold text-xs flex items-center justify-center gap-1 {status?.siren?.light_active ? 'bg-yellow-400 text-slate-950' : 'bg-white/10 hover:bg-white/15 text-slate-100'}">
                  <Lightbulb size={13} /> {status?.siren?.light_active ? 'Matikan Lampu' : 'Lampu'}
                </button>
                <button onclick={togglePrivacy} class="py-2 rounded-xl font-bold text-xs flex items-center justify-center gap-1 {status?.privacy_mode ? 'bg-amber-500 text-slate-950' : 'bg-white/10 hover:bg-white/15 text-slate-100'}">
                  <EyeOff size={13} /> {status?.privacy_mode ? 'Privasi: ON' : 'Privasi'}
                </button>
                <a href={mediaUrl('/api/report/daily.pdf')} target="_blank" rel="noopener" class="py-2 rounded-xl bg-gradient-to-r from-emerald-500/25 to-cyan-500/20 border border-emerald-400/40 hover:from-emerald-500/35 hover:to-cyan-500/30 text-emerald-100 font-bold text-xs flex items-center justify-center gap-1 shadow-sm">
                  <FileText size={13} /> Unduh PDF
                </a>
              </div>
              <div class="rounded-xl border border-emerald-500/25 bg-gradient-to-br from-slate-950/90 via-slate-900/80 to-emerald-950/30 p-3 flex items-center justify-between gap-2">
                <div class="min-w-0">
                  <div class="text-xs font-bold text-emerald-300 flex items-center gap-1.5">
                    <FileText size={13} /> Laporan PDF Otomatis {dailyTime || '06:00'} WIB
                  </div>
                  <p class="text-[11px] text-slate-400 mt-0.5 truncate">Grafik 24 jam, bukti foto, profil orang, plat &amp; audit</p>
                </div>
                <div class="flex items-center gap-1.5 shrink-0">
                  <a href={mediaUrl('/api/report/daily.pdf')} target="_blank" rel="noopener" class="px-2.5 py-1.5 rounded-lg bg-emerald-500 hover:bg-emerald-400 text-slate-950 font-black text-[11px]">PDF</a>
                  <a href={mediaUrl('/api/report/daily.html')} target="_blank" rel="noopener" class="px-2.5 py-1.5 rounded-lg bg-white/10 hover:bg-white/15 text-slate-200 font-semibold text-[11px]">Web</a>
                </div>
              </div>
            </div>

            <div class="rounded-2xl border border-white/10 bg-slate-900/70 p-4 space-y-3">
              <div class="flex items-center justify-between gap-2">
                <h2 class="text-sm font-bold">🕹️ PTZ &amp; Posisi Kamera</h2>
                <span class="text-[10px] px-2 py-0.5 rounded-full font-bold {status?.patrol?.enabled ? 'bg-amber-500/20 text-amber-200' : 'bg-emerald-500/15 text-emerald-300'}">
                  {status?.patrol?.enabled ? '🔄 Patroli Aktif' : '🔒 Diam (Manual)'}
                </span>
              </div>
              <div class="flex items-center justify-center gap-2">
                <button onclick={() => movePTZ('left')} class="p-2.5 rounded-xl bg-white/10 hover:bg-emerald-500/25"><ArrowLeft size={16} /></button>
                <button onclick={() => movePTZ('up')} class="p-2.5 rounded-xl bg-white/10 hover:bg-emerald-500/25"><ArrowUp size={16} /></button>
                <button onclick={stopPTZ} class="p-2.5 rounded-xl bg-rose-500/20 hover:bg-rose-500/35 text-rose-300" title="Berhenti"><Square size={16} /></button>
                <button onclick={() => movePTZ('down')} class="p-2.5 rounded-xl bg-white/10 hover:bg-emerald-500/25"><ArrowDown size={16} /></button>
                <button onclick={() => movePTZ('right')} class="p-2.5 rounded-xl bg-white/10 hover:bg-emerald-500/25"><ArrowRight size={16} /></button>
              </div>
              <div class="flex items-center justify-between gap-1 text-[11px]">
                <span class="text-slate-400">Kecepatan:</span>
                <div class="flex gap-1">
                  <button onclick={() => updatePtzSpeed(0.22)} class="px-2 py-0.5 rounded-lg {(status?.ptz_speed ?? ptzSpeed) <= 0.3 ? 'bg-emerald-500 text-slate-950 font-bold' : 'bg-white/10 text-slate-300'}">Pelan</button>
                  <button onclick={() => updatePtzSpeed(0.45)} class="px-2 py-0.5 rounded-lg {(status?.ptz_speed ?? ptzSpeed) > 0.3 && (status?.ptz_speed ?? ptzSpeed) < 0.7 ? 'bg-emerald-500 text-slate-950 font-bold' : 'bg-white/10 text-slate-300'}">Sedang</button>
                  <button onclick={() => updatePtzSpeed(0.82)} class="px-2 py-0.5 rounded-lg {(status?.ptz_speed ?? ptzSpeed) >= 0.7 ? 'bg-emerald-500 text-slate-950 font-bold' : 'bg-white/10 text-slate-300'}">Cepat</button>
                </div>
                <button onclick={gotoPtzHome} class="px-2.5 py-0.5 rounded-lg bg-sky-500/20 border border-sky-400/40 text-sky-200 font-bold">🏠 Home</button>
              </div>
              {#if (status?.ptz_presets || []).length}
                <div class="flex flex-wrap gap-1.5">
                  {#each status.ptz_presets as pr}
                    <div class="flex items-center rounded-lg bg-slate-950 border border-white/10 overflow-hidden text-xs">
                      <button onclick={() => gotoPtzPreset(pr.id, pr.name)} class="px-2.5 py-1 hover:bg-emerald-500/20 text-slate-100 font-semibold">
                        {pr.is_home ? '🏠 ' : '📍 '}{pr.name}
                      </button>
                      <button onclick={() => deletePtzPreset(pr.id)} title="Hapus posisi" class="px-1.5 py-1 text-slate-500 hover:text-rose-400 border-l border-white/10">×</button>
                    </div>
                  {/each}
                </div>
              {/if}
              <div class="flex flex-wrap items-center gap-1.5 pt-1 border-t border-white/10 text-xs">
                <input bind:value={newPresetName} placeholder="Simpan posisi ini (misal: Gerbang)" class="flex-1 min-w-[120px] rounded-lg bg-slate-950 border border-white/10 px-2.5 py-1 text-xs" />
                <label class="flex items-center gap-1 text-[11px] text-slate-300"><input type="checkbox" bind:checked={newPresetHome} /> Home</label>
                <button onclick={savePtzPreset} class="px-2.5 py-1 rounded-lg bg-emerald-500 text-slate-950 font-bold">💾 Simpan</button>
              </div>
              <button onclick={async () => { toast('🎥 Memulai Sweep 180° (Kiri → Kanan → Kembali Home)...'); const r = await apiFetch('/api/sweep180/run', { method: 'POST' }); const d = await r.json().catch(() => ({})); toast(d.message || 'Sweep 180° selesai', !d.ok); refreshStatus(); }} class="w-full py-2 rounded-xl bg-sky-500/20 border border-sky-400/40 text-sky-200 text-xs font-bold hover:bg-sky-500/30">
                🎥 Rekam Sweep 180° Sekarang (Kirim Tele &amp; Discord → Home)
              </button>
            </div>
          </section>

          <!-- v18.4 System Health Strip: Auto-Update, HUD Boxes, Sweep 180° & RAM/Disk -->
          <section class="grid sm:grid-cols-4 gap-2 text-xs">
            <div class="rounded-xl border border-white/10 bg-slate-900/70 p-3 flex flex-col gap-1">
              <span class="text-[10px] uppercase tracking-wider text-slate-400 font-bold">🔄 Auto-Update</span>
              <span class="font-bold text-emerald-300">v{status?.version || '18.4'} · {status?.updater?.enabled ? 'Otomatis 5m' : 'Manual'}</span>
              <button onclick={async () => { toast('Memeriksa update GitHub...'); const r = await apiFetch('/api/system/update-now', { method: 'POST' }); const d = await r.json().catch(() => ({})); toast(d.message || 'Selesai', !d.ok); refreshStatus(); }} class="mt-auto px-2 py-1 rounded-lg bg-white/10 hover:bg-white/15 text-[11px] font-semibold">Cek Update</button>
            </div>
            <div class="rounded-xl border border-white/10 bg-slate-900/70 p-3 flex flex-col gap-1">
              <span class="text-[10px] uppercase tracking-wider text-slate-400 font-bold">🎯 Kotak Deteksi HUD</span>
              <span class="font-bold {status?.hud_enabled !== false ? 'text-emerald-300' : 'text-slate-400'}">{status?.hud_enabled !== false ? 'AKTIF (Live & Foto)' : 'NONAKTIF'}</span>
              <button onclick={async () => { const next = status?.hud_enabled === false; await apiFetch('/api/hud/toggle', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ enabled: next }) }); toast(next ? 'HUD Kotak Deteksi ON' : 'HUD Kotak Deteksi OFF'); refreshStatus(); }} class="mt-auto px-2 py-1 rounded-lg bg-white/10 hover:bg-white/15 text-[11px] font-semibold">{status?.hud_enabled !== false ? 'Matikan' : 'Aktifkan'}</button>
            </div>
            <div class="rounded-xl border border-white/10 bg-slate-900/70 p-3 flex flex-col gap-1">
              <span class="text-[10px] uppercase tracking-wider text-slate-400 font-bold">🎥 Auto Sweep 180°</span>
              <span class="font-bold text-sky-300">{status?.sweep180?.enabled ? `Tiap ${status.sweep180.interval_min || 45}m` : 'OFF'} · {status?.sweep180?.cycles || 0}x</span>
              <span class="text-[10px] text-slate-400 truncate">{status?.sweep180?.last_time ? `Terakhir ${status.sweep180.last_time}` : 'Siap merekam'}</span>
            </div>
            <div class="rounded-xl border border-white/10 bg-slate-900/70 p-3 flex flex-col gap-1">
              <span class="text-[10px] uppercase tracking-wider text-slate-400 font-bold">⚡ Performa Server</span>
              <span class="font-bold text-slate-100">Disk {status?.perf?.disk_free_gb ?? status?.disk_free_gb ?? '-'} GB</span>
              <button onclick={async () => { const r = await apiFetch('/api/system/perf/clean', { method: 'POST' }); const d = await r.json().catch(() => ({})); toast(`🧹 Bersih: -${d.removed || 0} file (${d.freed_mb || 0} MB)`); refreshStatus(); }} class="mt-auto px-2 py-1 rounded-lg bg-white/10 hover:bg-white/15 text-[11px] font-semibold">Bersihkan RAM/Disk</button>
            </div>
          </section>
        {/if}

        <!-- DeepSeek Assistant -->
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
        {#if analytics}
          <section class="rounded-2xl border border-white/10 bg-slate-900/70 p-4">
            <div class="flex items-center justify-between text-xs mb-3">
              <span class="font-bold text-sm">Analitik 7 Hari Terakhir</span>
              <span class="text-slate-400">Total: <b class="text-slate-100">{analytics.total}</b> · Mencurigakan: <b class="text-rose-400">{analytics.suspicious}</b></span>
            </div>
            {#if (analytics.daily || []).length}
              <div class="flex items-end gap-2 h-20">
                {#each analytics.daily as d}
                  <div class="flex-1 flex flex-col items-center gap-1">
                    <div class="w-full bg-emerald-500/30 border border-emerald-400/40 rounded-t" style="height:{Math.max(8, Math.min(64, d.total * 6))}px" title="{d.day}: {d.total} kejadian"></div>
                    <span class="text-[10px] text-slate-400">{d.day.slice(5)}</span>
                  </div>
                {/each}
              </div>
            {/if}
          </section>
        {/if}

        <section class="rounded-2xl border border-white/10 bg-slate-900/70 p-4 space-y-3">
          <div class="flex flex-wrap items-center gap-2">
            <input bind:value={eventsQ} oninput={loadEvents} placeholder="Cari orang, baju merah, ransel, berbahaya, plat..." class="flex-1 min-w-[180px] rounded-xl bg-slate-950 border border-white/10 px-3 py-2 text-sm" />
            <label class="flex items-center gap-2 text-xs px-3 py-2 rounded-xl bg-slate-950 border border-white/10">
              <input type="checkbox" bind:checked={eventsSus} onchange={loadEvents} /> Hanya Mencurigakan
            </label>
          </div>
          {#if !events.length}
            <p class="text-sm text-slate-400 py-8 text-center">Belum ada kejadian tercatat.</p>
          {:else}
            <div class="space-y-3">
              {#each events as ev}
                <div class="rounded-xl border border-white/10 bg-slate-950/75 p-3 space-y-2">
                  <div class="flex items-center justify-between text-xs">
                    <span class="font-bold {ev.suspicious ? 'text-rose-400' : 'text-emerald-400'}">
                      {ev.suspicious ? '🚨 MENCURIGAKAN · ' : ''}{ev.label} {ev.plate_number ? `[${ev.plate_number}]` : ''}
                    </span>
                    <span class="text-slate-400">{ev.ts}</span>
                  </div>
                  {#if ev.photo_path}
                    <img src={mediaUrl('/api/media/' + ev.photo_path)} alt={ev.label} class="w-full max-h-56 object-cover rounded-lg bg-black" loading="lazy" />
                  {/if}
                  {#if ev.person_profile?.activity}
                    <div class="rounded-lg bg-slate-900/90 border border-white/10 p-2.5 space-y-1.5 text-xs">
                      <div class="flex items-center justify-between gap-2">
                        <span class="font-bold text-slate-200">🕵️ Profil &amp; Gerak-Gerik Orang</span>
                        <span class="px-2 py-0.5 rounded-full text-[10px] font-black border {personVerdictStyle(ev.person_profile.danger_verdict)}">
                          {ev.person_profile.danger_verdict || 'AMAN'} · {ev.person_profile.threat_score ?? ev.threat_score ?? 0}/100
                        </span>
                      </div>
                      <div class="grid sm:grid-cols-2 gap-1.5 text-[11px] text-slate-300">
                        <div><b class="text-slate-400">Sedang Apa:</b> {ev.person_profile.activity}</div>
                        <div><b class="text-slate-400">Pakaian:</b> {ev.person_profile.clothing}</div>
                        <div><b class="text-slate-400">Ciri-Ciri:</b> {ev.person_profile.traits}</div>
                        <div><b class="text-slate-400">Gerak-Gerik:</b> {ev.person_profile.behavior}</div>
                      </div>
                    </div>
                  {/if}
                  <p class="text-sm text-slate-200">{ev.ai_summary || 'Sedang diringkas di antrean background...'}</p>
                  <div class="flex items-center justify-between text-[11px] text-slate-500">
                    <span>AI: {ev.ai_provider || 'Menunggu'} ({ev.ai_status})</span>
                    {#if ev.clip_path}
                      <button onclick={() => openClipUid = openClipUid === ev.uid ? '' : ev.uid} class="px-2.5 py-1 rounded bg-emerald-500/20 text-emerald-300 font-semibold">
                        {openClipUid === ev.uid ? 'Tutup Klip' : '▶ Putar Klip MP4'}
                      </button>
                    {/if}
                  </div>
                  {#if openClipUid === ev.uid && ev.clip_path}
                    {@const clipParts = String(ev.clip_path).split('/')}
                    {@const clipUrl = cleanPlayback && clipParts.length === 2 ? mediaUrl(`/api/media/clean/${clipParts[0]}/${encodeURIComponent(clipParts[1])}?level=${encodeURIComponent(audioMode)}`) : mediaUrl('/api/media/' + ev.clip_path)}
                    <div class="space-y-1.5">
                      <video controls autoplay playsinline crossorigin="anonymous" onplay={(e) => applyDspToElement(e.currentTarget as HTMLVideoElement)} src={clipUrl} class="w-full max-h-64 rounded-lg bg-black">
                        <track kind="captions" />
                      </video>
                      <button onclick={() => cleanPlayback = !cleanPlayback} class="text-[11px] px-2.5 py-1 rounded-lg border {cleanPlayback ? 'bg-emerald-500/20 border-emerald-500/40 text-emerald-300' : 'bg-white/5 border-white/15 text-slate-300'}">
                        🎧 Suara Jernih (Anti-Noise): {cleanPlayback ? 'AKTIF' : 'Asli'}
                      </button>
                    </div>
                  {/if}
                </div>
              {/each}
            </div>
          {/if}
        </section>

      {:else if tab === 'drive'}
        <section class="rounded-2xl border border-white/10 bg-slate-900/70 p-4 space-y-4">
          <div class="flex flex-wrap items-center justify-between gap-2">
            <div class="flex flex-wrap gap-2">
              <button onclick={() => driveSubTab = 'gdrive'} class="px-3 py-1.5 rounded-xl text-xs font-bold {driveSubTab === 'gdrive' ? 'bg-emerald-500 text-slate-950' : 'bg-white/10 text-slate-300'}">Google One Drive</button>
              <button onclick={() => driveSubTab = 'local'} class="px-3 py-1.5 rounded-xl text-xs font-bold {driveSubTab === 'local' ? 'bg-emerald-500 text-slate-950' : 'bg-white/10 text-slate-300'}">Rekaman Lokal ({localRecs.length})</button>
              <button onclick={() => driveSubTab = 'timelapse'} class="px-3 py-1.5 rounded-xl text-xs font-bold flex items-center gap-1 {driveSubTab === 'timelapse' ? 'bg-emerald-500 text-slate-950' : 'bg-white/10 text-slate-300'}"><Film size={12} /> Timelapse ({timelapseFramesToday} frame)</button>
            </div>
            {#if role === 'admin'}
              <button onclick={syncDriveNow} class="px-3 py-1.5 rounded-lg bg-emerald-500/20 border border-emerald-500/30 text-emerald-300 font-bold text-xs">Sync ke Drive Sekarang</button>
            {/if}
          </div>

          {#if playingSrc}
            <div class="rounded-xl bg-black border border-white/10 p-2 space-y-1.5">
              <video controls autoplay playsinline crossorigin="anonymous" onplay={(e) => applyDspToElement(e.currentTarget as HTMLVideoElement)} src={playingSrc} class="w-full max-h-80 rounded-lg">
                <track kind="captions" />
              </video>
              <div class="flex flex-wrap items-center justify-between gap-2 px-1">
                <div class="text-xs text-slate-400">Memutar: {playingTitle}</div>
                <button onclick={() => cleanPlayback = !cleanPlayback} class="text-[11px] px-2.5 py-1 rounded-lg border {cleanPlayback ? 'bg-emerald-500/20 border-emerald-500/40 text-emerald-300' : 'bg-white/5 border-white/15 text-slate-300'}">
                  🎧 Filter Anti-Noise: {cleanPlayback ? 'AKTIF' : 'Asli'}
                </button>
              </div>
            </div>
          {/if}

          {#if driveSubTab === 'gdrive'}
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
            <div class="space-y-2 max-h-96 overflow-auto">
              {#each driveFiles as f}
                <div class="rounded-xl bg-slate-950/80 border border-white/10 px-3 py-2.5 flex items-center justify-between gap-2">
                  <div class="min-w-0">
                    <div class="text-xs font-semibold truncate">{f.name}</div>
                    <div class="text-[11px] text-slate-400">{f.size_mb} MB · {(f.created_time || '').replace('T', ' ').slice(0, 16)}</div>
                  </div>
                  {#if (f.mime_type || '').startsWith('video/')}
                    <button onclick={() => { playingSrc = mediaUrl(`/api/gdrive/stream/${encodeURIComponent(f.id)}`); playingTitle = `Google Drive: ${f.name}`; }} class="px-2.5 py-1 rounded-lg bg-emerald-500/20 text-emerald-300 text-xs font-semibold flex items-center gap-1"><Play size={12} /> Putar</button>
                  {/if}
                </div>
              {/each}
            </div>
          {:else if driveSubTab === 'local'}
            <div class="space-y-2 max-h-96 overflow-auto">
              {#if !localRecs.length}
                <p class="text-xs text-slate-400 py-6 text-center">Belum ada segmen rekaman lokal (atau sudah terupload &amp; dibersihkan otomatis ke Google Drive).</p>
              {:else}
                {#each localRecs as lr}
                  <div class="rounded-xl bg-slate-950/80 border border-white/10 px-3 py-2.5 flex items-center justify-between gap-2">
                    <div class="min-w-0">
                      <div class="text-xs font-semibold truncate">{lr.name}</div>
                      <div class="text-[11px] text-slate-400">{lr.size_mb} MB · {lr.mtime}</div>
                    </div>
                    <button onclick={() => { playingSrc = mediaUrl(cleanPlayback ? `/api/media/clean/rekaman/${encodeURIComponent(lr.name)}?level=${encodeURIComponent(audioMode)}` : `/api/media/rekaman/${encodeURIComponent(lr.name)}`); playingTitle = `Lokal${cleanPlayback ? ' (Anti-Noise)' : ''}: ${lr.name}`; }} class="px-2.5 py-1 rounded-lg bg-emerald-500/20 text-emerald-300 text-xs font-semibold flex items-center gap-1"><Play size={12} /> Putar</button>
                  </div>
                {/each}
              {/if}
            </div>
          {:else}
            <div class="space-y-3">
              <div class="flex flex-wrap items-center justify-between gap-2 rounded-xl bg-slate-950/80 border border-white/10 p-3 text-xs">
                <span>Frame terkumpul hari ini (1 foto/menit): <b>{timelapseFramesToday}</b></span>
                {#if role === 'admin'}
                  <button disabled={timelapseBusy} onclick={buildTimelapse} class="px-3 py-1.5 rounded-lg bg-emerald-500 text-slate-950 font-bold disabled:opacity-50">
                    {timelapseBusy ? 'Merangkai MP4...' : 'Buat Timelapse Hari Ini'}
                  </button>
                {/if}
              </div>
              <div class="space-y-2 max-h-80 overflow-auto">
                {#if !timelapseList.length}
                  <p class="text-xs text-slate-400 py-6 text-center">Belum ada video Timelapse harian.</p>
                {:else}
                  {#each timelapseList as tv}
                    <div class="rounded-xl bg-slate-950/80 border border-white/10 px-3 py-2.5 flex items-center justify-between gap-2">
                      <div>
                        <div class="text-xs font-semibold">{tv.name}</div>
                        <div class="text-[11px] text-slate-400">{tv.size_mb} MB · {tv.mtime}</div>
                      </div>
                      <button onclick={() => { playingSrc = mediaUrl(`/api/media/timelapse/${encodeURIComponent(tv.name)}`); playingTitle = `Timelapse: ${tv.name}`; }} class="px-2.5 py-1 rounded-lg bg-emerald-500/20 text-emerald-300 text-xs font-semibold flex items-center gap-1"><Play size={12} /> Putar</button>
                    </div>
                  {/each}
                {/if}
              </div>
            </div>
          {/if}
        </section>

      {:else if tab === 'plates'}
        <section class="rounded-2xl border border-white/10 bg-slate-900/70 p-4 space-y-3">
          <div class="flex flex-wrap items-center justify-between gap-2">
            <h2 class="font-bold text-sm flex items-center gap-2"><Car size={16} class="text-emerald-400" /> Database Plat Nomor (OCR Lokal)</h2>
            <input bind:value={platesQ} placeholder="Cari plat..." class="rounded-xl bg-slate-950 border border-white/10 px-3 py-1.5 text-xs" />
          </div>
          {#if !filteredPlates.length}
            <p class="text-sm text-slate-400 py-8 text-center">Belum ada plat nomor terbaca.</p>
          {:else}
            <div class="grid sm:grid-cols-2 gap-2">
              {#each filteredPlates as p}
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
        <!-- 1. Kamera & Penjaga Wi-Fi + DeepSeek -->
        <section class="rounded-2xl border border-white/10 bg-slate-900/70 p-4 space-y-3">
          <h2 class="font-bold text-sm flex items-center gap-2"><Wifi size={16} class="text-emerald-400" /> Kamera RTSP &amp; Penjaga Wi-Fi (DeepSeek AI)</h2>
          <div class="flex gap-2">
            <input bind:value={rtspUrl} placeholder="rtsp://admin:PASSWORD@192.168.1.3:554/h264_stream" class="flex-1 rounded-xl bg-slate-950 border border-white/10 px-3 py-2 text-xs font-mono" />
            <button onclick={saveCamera} class="px-4 py-2 rounded-xl bg-white/10 hover:bg-white/15 text-xs font-bold">Simpan RTSP</button>
          </div>
          <div class="text-xs rounded-xl bg-slate-950 border border-white/10 p-3 text-slate-300">
            Status: <b>{status?.watchdog?.status || 'idle'}</b> · Percobaan: <b>{status?.watchdog?.attempts || 0}</b> · Dipulihkan: <b>{status?.watchdog?.recovered_count || 0}</b>
            {#if healMsg}<div class="mt-1 text-emerald-300">{healMsg}</div>{/if}
          </div>
          <button onclick={triggerHeal} class="w-full py-2.5 rounded-xl bg-emerald-500 hover:bg-emerald-400 text-slate-950 font-bold text-sm">
            Cari &amp; Pulihkan Kamera Sekarang (Wi-Fi + DeepSeek)
          </button>
        </section>

        <!-- 1b. Zona Terlarang Interaktif (ROI) + Anti Mondar-Mandir + Jam Hening -->
        <section class="rounded-2xl border border-white/10 bg-slate-900/70 p-4 space-y-3">
          <h2 class="font-bold text-sm">Zona Terlarang Interaktif, Anti Mondar-Mandir &amp; Jam Hening</h2>
          <p class="text-xs text-slate-400">Seret kotak merah di gambar kamera untuk menandai pagar/pintu sebagai Zona Terlarang.</p>
          <div
            role="presentation"
            onpointerdown={onRoiPointerDown}
            onpointermove={onRoiPointerMove}
            onpointerup={onRoiPointerUp}
            class="relative aspect-video bg-black rounded-xl overflow-hidden border border-white/15 cursor-crosshair select-none touch-none"
          >
            <img src={mediaUrl(`/api/live.jpg?t=${Date.now()}`)} alt="Pilih Zona Terlarang" class="w-full h-full object-contain pointer-events-none" />
            {#if roiBox}
              <div class="absolute border-2 border-rose-500 bg-rose-500/25 pointer-events-none" style="left:{roiBox.x1*100}%;top:{roiBox.y1*100}%;width:{(roiBox.x2-roiBox.x1)*100}%;height:{(roiBox.y2-roiBox.y1)*100}%"></div>
            {/if}
          </div>
          <div class="grid grid-cols-3 gap-2 text-xs">
            <div><label for="loit-s" class="block text-slate-400 mb-1">Anti Mondar-Mandir (dtk)</label><input id="loit-s" type="number" min="5" max="120" bind:value={loiterSec} class="w-full rounded-xl bg-slate-950 border border-white/10 px-2.5 py-2" /></div>
            <div><label for="qh-s" class="block text-slate-400 mb-1">Jam Hening Mulai</label><input id="qh-s" type="time" bind:value={quietStart} class="w-full rounded-xl bg-slate-950 border border-white/10 px-2.5 py-2" /></div>
            <div><label for="qh-e" class="block text-slate-400 mb-1">Jam Hening Selesai</label><input id="qh-e" type="time" bind:value={quietEnd} class="w-full rounded-xl bg-slate-950 border border-white/10 px-2.5 py-2" /></div>
          </div>
          <div class="flex gap-2">
            <button onclick={() => saveDangerZone(false)} class="flex-1 py-2 rounded-xl bg-emerald-500 text-slate-950 font-bold text-sm">Simpan Zona Terlarang</button>
            <button onclick={() => saveDangerZone(true)} class="px-4 py-2 rounded-xl bg-white/10 text-xs font-semibold">Hapus Zona</button>
          </div>
        </section>

        <!-- 2. Jadwal Patroli Putar Kamera (30 Menit + Kirim Foto 3 Kanal) -->
        <section class="rounded-2xl border border-white/10 bg-slate-900/70 p-4 space-y-3">
          <div class="flex flex-wrap items-center justify-between gap-2">
            <h2 class="font-bold text-sm">Patroli Putar Kamera &amp; Foto 3 Kanal</h2>
            <div class="flex gap-1.5 text-[11px]">
              <button type="button" onclick={() => { patEnabled = true; patStart = '00:00'; patEnd = '23:59'; patInterval = 30; patSendPhoto = true; }} class="px-2.5 py-1 rounded-lg bg-emerald-500/20 border border-emerald-500/35 text-emerald-300 font-semibold">24 Jam (Tiap 30m)</button>
              <button type="button" onclick={() => { patEnabled = true; patStart = '21:00'; patEnd = '05:00'; patInterval = 30; }} class="px-2.5 py-1 rounded-lg bg-white/10 text-slate-300 font-semibold">Malam (21–05)</button>
            </div>
          </div>
          <label class="flex items-center gap-2 text-xs">
            <input type="checkbox" bind:checked={patEnabled} /> Aktifkan Putar Otomatis (cek lokasi sekitar)
          </label>
          <label class="flex items-center gap-2 text-xs text-emerald-300">
            <input type="checkbox" bind:checked={patSendPhoto} /> Kirim foto lokasi ke Telegram, Discord &amp; WhatsApp setiap selesai memutar
          </label>
          <div class="grid grid-cols-2 sm:grid-cols-4 gap-2 text-xs">
            <div><label for="pat-st" class="block text-slate-400 mb-1">Jam Mulai</label><input id="pat-st" bind:value={patStart} class="w-full rounded-xl bg-slate-950 border border-white/10 px-2.5 py-2" /></div>
            <div><label for="pat-en" class="block text-slate-400 mb-1">Jam Selesai</label><input id="pat-en" bind:value={patEnd} class="w-full rounded-xl bg-slate-950 border border-white/10 px-2.5 py-2" /></div>
            <div><label for="pat-iv" class="block text-slate-400 mb-1">Jeda (menit)</label><input id="pat-iv" type="number" min="5" max="180" bind:value={patInterval} class="w-full rounded-xl bg-slate-950 border border-white/10 px-2.5 py-2" /></div>
            <div><label for="pat-md" class="block text-slate-400 mb-1">Mode</label><select id="pat-md" bind:value={patMode} class="w-full rounded-xl bg-slate-950 border border-white/10 px-2.5 py-2"><option value="sweep">Sweep (Kiri-Kanan)</option><option value="step">Step</option><option value="presets">Presets</option></select></div>
          </div>
          <div class="flex flex-wrap gap-2">
            <button onclick={savePatrol} class="flex-1 py-2 rounded-xl bg-emerald-500 text-slate-950 font-bold text-sm">Simpan Jadwal Patroli</button>
            <button onclick={async () => { toast('Memutar kamera & mengirim foto ke 3 kanal...'); const r = await apiFetch('/api/ptz/patrol-test', { method: 'POST' }); const d = await r.json(); toast(d.message || 'Tes PTZ selesai', !d.ok); refreshStatus(); }} class="px-4 py-2 rounded-xl bg-white/10 hover:bg-white/15 text-xs font-semibold">Tes Putar + Kirim 3 Kanal</button>
          </div>
        </section>

        <!-- 2b. Audio Jernih (Anti-Noise) & Komunikasi Dua Arah -->
        <section class="rounded-2xl border border-white/10 bg-slate-900/70 p-4 space-y-3">
          <h2 class="font-bold text-sm flex items-center gap-2"><Headphones size={16} class="text-emerald-400" /> Audio Jernih (Anti-Noise) &amp; Komunikasi Dua Arah</h2>
          <div class="grid sm:grid-cols-2 gap-3 text-xs">
            <div>
              <label for="au-md" class="block text-slate-400 mb-1">Profil Filter Anti-Noise (Server FFmpeg &amp; DSP HP)</label>
              <select id="au-md" bind:value={audioMode} class="w-full rounded-xl bg-slate-950 border border-white/10 px-3 py-2">
                <option value="strong">Jernih Kuat (Anti-Noise + Stabilizer)</option>
                <option value="voice">Fokus Suara Manusia (Hapus Angin/Hiss)</option>
                <option value="light">Ringan (Hapus Dengung Halus)</option>
                <option value="off">Asli (Tanpa Filter)</option>
              </select>
            </div>
            <div>
              <label for="au-gn" class="block text-slate-400 mb-1">Penguatan Suara (Gain Boost): <b>{audioGain.toFixed(1)}x</b></label>
              <input id="au-gn" type="range" min="0.5" max="3.0" step="0.1" bind:value={audioGain} class="w-full mt-2 accent-emerald-400" />
            </div>
          </div>
          <label class="flex items-center gap-2 text-xs">
            <input type="checkbox" bind:checked={audioRecClean} /> Bersihkan noise otomatis pada rekaman 24 jam (FFmpeg afftdn, otomatis fallback jika tanpa mic)
          </label>
          <label class="flex items-center gap-2 text-xs">
            <input type="checkbox" bind:checked={twoWayEnabled} /> Aktifkan Komunikasi Dua Arah (Interkom WebRTC, Pesan Suara &amp; Voice Note Telegram)
          </label>
          <div class="text-[11px] rounded-xl bg-slate-950 border border-white/10 px-3 py-2 text-slate-300">
            FFmpeg: <b class="{status?.audio?.ffmpeg_ready ? 'text-emerald-300' : 'text-amber-300'}">{status?.audio?.ffmpeg_ready ? 'Siap' : 'Belum terpasang'}</b> ·
            Audio Kamera: <b>{status?.audio?.stream?.has_audio ? 'Terdeteksi' : 'Menunggu'}</b> ·
            Backchannel 2-Arah: <b>{status?.audio?.stream?.has_backchannel ? 'Siap' : 'Standby'}</b>
          </div>
          <button onclick={saveAudioConfig} class="w-full py-2 rounded-xl bg-emerald-500 text-slate-950 font-bold text-sm">Simpan Audio &amp; Interkom</button>
        </section>

        <!-- 2c. Sirine Darurat, Lampu CCTV & Mode Penglihatan Malam -->
        <section class="rounded-2xl border border-rose-500/25 bg-slate-900/70 p-4 space-y-3">
          <h2 class="font-bold text-sm flex items-center gap-2"><BellRing size={16} class="text-rose-400" /> Sirine Darurat, Lampu CCTV &amp; Mode Penglihatan Malam</h2>
          <p class="text-xs text-slate-400">Sirine memakai audio khusus Anda dan akan <b>berbunyi terus-menerus</b> hingga dimatikan dari Aplikasi atau Telegram (<b>/stop</b>).</p>
          <label class="flex items-center gap-2 text-xs">
            <input type="checkbox" bind:checked={sirenAutoEnabled} /> Bunyikan Sirine Otomatis saat malam / terdeteksi maling &amp; bahaya (matikan untuk Manual Saja)
          </label>
          <label class="flex items-center gap-2 text-xs">
            <input type="checkbox" bind:checked={sirenLightAuto} /> Nyalakan Lampu Sorot CCTV otomatis saat sirine berbunyi
          </label>
          <label class="flex items-center gap-2 text-xs">
            <input type="checkbox" bind:checked={sirenPushCamera} /> Putar sirine juga ke speaker kamera CCTV (FFmpeg backchannel)
          </label>
          <div class="grid sm:grid-cols-2 gap-3 text-xs pt-1">
            <div>
              <label for="nv-m" class="block text-slate-400 mb-1">Mode Penglihatan Malam</label>
              <select id="nv-m" bind:value={nightVisionMode} class="w-full rounded-xl bg-slate-950 border border-white/10 px-3 py-2">
                <option value="auto">Otomatis (Sesuai Jam / Gelap)</option>
                <option value="enhance">Enhanced Low-Light (Terang)</option>
                <option value="ir">Infrared B/W (Malam Tajam)</option>
                <option value="color">Full Color + Lampu Sorot</option>
                <option value="off">Nonaktif (Normal Siang)</option>
              </select>
            </div>
            <div>
              <label for="nv-act" class="block text-slate-400 mb-1">Jika Terdeteksi Orang di Mode Malam</label>
              <select id="nv-act" bind:value={nightPersonAction} class="w-full rounded-xl bg-slate-950 border border-white/10 px-3 py-2">
                <option value="siaga">🚨 Langsung Mode Siaga &amp; Sirine</option>
                <option value="normal">📌 Seperti Biasanya (Notif Normal)</option>
              </select>
            </div>
            <div><label for="nv-st" class="block text-slate-400 mb-1">Mulai Mode Malam</label><input id="nv-st" type="time" bind:value={nightStart} class="w-full rounded-xl bg-slate-950 border border-white/10 px-3 py-2" /></div>
            <div><label for="nv-en" class="block text-slate-400 mb-1">Selesai Mode Malam</label><input id="nv-en" type="time" bind:value={nightEnd} class="w-full rounded-xl bg-slate-950 border border-white/10 px-3 py-2" /></div>
            <div class="sm:col-span-2">
              <label for="cl-m" class="block text-slate-400 mb-1">Mode Lampu CCTV</label>
              <select id="cl-m" bind:value={cameraLightMode} class="w-full rounded-xl bg-slate-950 border border-white/10 px-3 py-2">
                <option value="auto">Otomatis (Mati saat standby, Menyala saat alarm)</option>
                <option value="on">Selalu Menyala (Manual ON)</option>
                <option value="off">Selalu Mati (Manual OFF)</option>
              </select>
            </div>
          </div>
          <div class="flex flex-wrap gap-2">
            <button onclick={saveSirenNightConfig} class="flex-1 py-2 rounded-xl bg-emerald-500 text-slate-950 font-bold text-sm">Simpan Sirine &amp; Mode Malam</button>
            <button onclick={() => { if (status?.siren_active || status?.siren?.active) stopActiveSiren(); else triggerManualSiren(); }} class="px-4 py-2 rounded-xl bg-rose-600/90 hover:bg-rose-500 text-white font-bold text-xs">
              {status?.siren_active || status?.siren?.active ? '🛑 Matikan Sirine' : '🚨 Tes Sirine'}
            </button>
          </div>
        </section>

        <!-- 3. Pool DeepSeek 2 Key x 5 Model -->
        <section class="rounded-2xl border border-white/10 bg-slate-900/70 p-4 space-y-3">
          <h2 class="font-bold text-sm flex items-center gap-2"><Sparkles size={16} class="text-emerald-400" /> Pool DeepSeek AI (2 API Key × 5 Model)</h2>
          <div class="grid sm:grid-cols-2 gap-3">
            <div>
              <label for="ds-mod" class="block text-xs text-slate-400 mb-1">Model Utama</label>
              <select id="ds-mod" bind:value={dsModel} class="w-full rounded-xl bg-slate-950 border border-white/10 px-3 py-2 text-sm">
                <option value="deepseek-hemat:v4-flash">deepseek-hemat:v4-flash (Terbaik)</option>
                <option value="deepseek-hemat:flash">deepseek-hemat:flash (Tercepat)</option>
                <option value="deepseek-hemat">deepseek-hemat</option>
                <option value="deepseek-hemat:fast">deepseek-hemat:fast</option>
                <option value="deepseek-hemat:night">deepseek-hemat:night</option>
              </select>
            </div>
            <div>
              <label for="ds-k1" class="block text-xs text-slate-400 mb-1">DeepSeek API Key #1</label>
              <input id="ds-k1" bind:value={dsKey1} type="password" placeholder="Kosongkan jika tetap" class="w-full rounded-xl bg-slate-950 border border-white/10 px-3 py-2 text-sm" />
            </div>
          </div>
          <div>
            <label for="ds-k2" class="block text-xs text-slate-400 mb-1">DeepSeek API Key #2 (Load Balance &amp; Failover)</label>
            <input id="ds-k2" bind:value={dsKey2} type="password" placeholder="Kosongkan jika tetap" class="w-full rounded-xl bg-slate-950 border border-white/10 px-3 py-2 text-sm" />
          </div>
          <div class="flex gap-2">
            <button onclick={saveAI} class="flex-1 py-2 rounded-xl bg-emerald-500 text-slate-950 font-bold text-sm">Simpan Pool DeepSeek</button>
            <button onclick={testAI} class="px-4 py-2 rounded-xl bg-white/10 hover:bg-white/15 font-semibold text-sm">Tes 2 API Key</button>
          </div>
          {#if aiTestResult}<div class="text-xs text-emerald-300 bg-slate-950 border border-white/10 rounded-xl p-2.5">{aiTestResult}</div>{/if}
        </section>

        <!-- 4. Google Drive Cloud-First & Cloudflare R2 (10 GB) -->
        <section class="rounded-2xl border border-white/10 bg-slate-900/70 p-4 space-y-3">
          <h2 class="font-bold text-sm flex items-center gap-2"><Cloud size={16} class="text-emerald-400" /> Google Drive Cloud-First &amp; Cloudflare R2 (10 GB)</h2>
          <div class="grid sm:grid-cols-2 gap-3 text-xs">
            <div>
              <label for="gd-md" class="block text-slate-400 mb-1">Mode Google Drive</label>
              <select id="gd-md" bind:value={gdMode} class="w-full rounded-xl bg-slate-950 border border-white/10 px-3 py-2">
                <option value="all_with_24h">Upload SEMUA + Rekaman 24 Jam</option>
                <option value="all_clips">Klip &amp; Foto Saja</option>
                <option value="suspicious">Hanya Mencurigakan</option>
                <option value="off">Nonaktif</option>
              </select>
            </div>
            <div>
              <label for="gd-qb" class="block text-slate-400 mb-1">Kuota Google One (GB)</label>
              <input id="gd-qb" type="number" bind:value={gdQuotaGb} class="w-full rounded-xl bg-slate-950 border border-white/10 px-3 py-2" />
            </div>
          </div>
          <label class="flex items-center gap-2 text-xs">
            <input type="checkbox" bind:checked={gdDeleteLocal} /> Auto-Hapus File Lokal Setelah Aman di Google Drive (SSD anti penuh)
          </label>
          <div class="border-t border-white/10 pt-3 grid sm:grid-cols-2 gap-2 text-xs">
            <div><label for="r2-m" class="block text-slate-400 mb-1">Mode R2 (10 GB Gratis)</label><select id="r2-m" bind:value={r2Mode} class="w-full rounded-xl bg-slate-950 border border-white/10 px-2.5 py-2"><option value="suspicious">Mencurigakan</option><option value="all_clips">Semua Klip</option><option value="off">Nonaktif</option></select></div>
            <div><label for="r2-b" class="block text-slate-400 mb-1">Bucket R2</label><input id="r2-b" bind:value={r2Bucket} class="w-full rounded-xl bg-slate-950 border border-white/10 px-2.5 py-2" placeholder="cctv-backup" /></div>
            <div class="sm:col-span-2"><label for="r2-e" class="block text-slate-400 mb-1">Endpoint R2</label><input id="r2-e" bind:value={r2Endpoint} class="w-full rounded-xl bg-slate-950 border border-white/10 px-2.5 py-2" placeholder="https://ACCOUNT_ID.r2.cloudflarestorage.com" /></div>
            <div><label for="r2-ak" class="block text-slate-400 mb-1">Access Key ID</label><input id="r2-ak" type="password" bind:value={r2Ak} placeholder="Kosongkan jika tetap" class="w-full rounded-xl bg-slate-950 border border-white/10 px-2.5 py-2" /></div>
            <div><label for="r2-sk" class="block text-slate-400 mb-1">Secret Access Key</label><input id="r2-sk" type="password" bind:value={r2Sk} placeholder="Kosongkan jika tetap" class="w-full rounded-xl bg-slate-950 border border-white/10 px-2.5 py-2" /></div>
          </div>
          <div class="flex gap-2">
            <button onclick={saveStorage} class="flex-1 py-2 rounded-xl bg-emerald-500 text-slate-950 font-bold text-sm">Simpan Drive &amp; R2</button>
            <button onclick={testR2} class="px-4 py-2 rounded-xl bg-white/10 text-xs font-semibold">Tes R2</button>
          </div>
        </section>

        <!-- 5. Notifikasi & Bot Telegram 2-Arah -->
        <section class="rounded-2xl border border-white/10 bg-slate-900/70 p-4 space-y-3">
          <h2 class="font-bold text-sm flex items-center gap-2"><MessageSquare size={16} class="text-emerald-400" /> Bot Telegram 2-Arah, WhatsApp Fonnte &amp; Discord</h2>
          <p class="text-xs text-slate-400">Ketik <b>/menu</b> (Panel Kontrol Interaktif), <b>/dengar</b> (Rekam suara jernih 10d), <b>/audio strong|voice|light|off</b>, kirim <b>Voice Note</b> untuk bicara ke speaker CCTV, <b>/link</b> (Link 4G), <b>/foto</b>, <b>/klip</b>, <b>/kejadian</b>, <b>/analitik</b>, <b>/drive</b>, <b>/timelapse</b>, <b>/laporan</b>, <b>/plat</b>, <b>/patroli</b>, <b>/alarm</b>, <b>/privasi</b>, atau langsung ketik pertanyaan AI.</p>
          <div class="grid sm:grid-cols-2 gap-2 text-xs">
            <div><label for="tg-t" class="block text-slate-400 mb-1">Telegram Bot Token</label><input id="tg-t" type="password" bind:value={tgToken} placeholder="Kosongkan jika tetap" class="w-full rounded-xl bg-slate-950 border border-white/10 px-2.5 py-2" /></div>
            <div><label for="tg-c" class="block text-slate-400 mb-1">Telegram Chat ID</label><input id="tg-c" bind:value={tgChatId} class="w-full rounded-xl bg-slate-950 border border-white/10 px-2.5 py-2" /></div>
            <div><label for="wa-t" class="block text-slate-400 mb-1">Fonnte Token</label><input id="wa-t" type="password" bind:value={fonnteTok} placeholder="Kosongkan jika tetap" class="w-full rounded-xl bg-slate-950 border border-white/10 px-2.5 py-2" /></div>
            <div><label for="wa-n" class="block text-slate-400 mb-1">Nomor WhatsApp</label><input id="wa-n" bind:value={waTarget} class="w-full rounded-xl bg-slate-950 border border-white/10 px-2.5 py-2" /></div>
            <div class="sm:col-span-2"><label for="dc-w" class="block text-slate-400 mb-1">Discord Webhook URL</label><input id="dc-w" type="url" bind:value={discordUrl} placeholder="https://discord.com/api/webhooks/..." class="w-full rounded-xl bg-slate-950 border border-white/10 px-2.5 py-2" /></div>
          </div>
          <div class="flex flex-wrap items-center gap-3 text-xs">
            <label class="flex items-center gap-2"><input type="checkbox" bind:checked={dailyEnabled} /> Laporan Harian DeepSeek ke Telegram</label>
            <input type="time" bind:value={dailyTime} class="rounded-lg bg-slate-950 border border-white/10 px-2 py-1" />
          </div>
          <div class="flex gap-2">
            <button onclick={saveNotify} class="flex-1 py-2 rounded-xl bg-emerald-500 text-slate-950 font-bold text-sm">Simpan Notifikasi</button>
            <button onclick={testNotify} class="px-4 py-2 rounded-xl bg-white/10 text-xs font-semibold">Tes Kirim</button>
          </div>
        </section>

        <!-- 6. Akun Keluarga View-Only -->
        <section class="rounded-2xl border border-white/10 bg-slate-900/70 p-4 space-y-3">
          <h2 class="font-bold text-sm flex items-center gap-2"><Users size={16} class="text-emerald-400" /> Akun Keluarga View-Only (Tanpa Menu Atur)</h2>
          {#if cfgAll?.roles}
            <div class="text-xs text-slate-400">
              Admin: <b class="text-emerald-300">{cfgAll.roles.admin_email}</b> · View-Only: {(cfgAll.roles.viewer_emails || []).join(', ') || '-'}
            </div>
          {/if}
          <form onsubmit={createViewer} class="flex flex-wrap gap-2">
            <input bind:value={viewerEmail} type="email" required placeholder="Email keluarga (mis. ibu@gmail.com)" class="flex-1 min-w-[160px] rounded-xl bg-slate-950 border border-white/10 px-3 py-2 text-xs" />
            <input bind:value={viewerPass} type="password" required minlength="6" placeholder="Password (min 6)" class="flex-1 min-w-[130px] rounded-xl bg-slate-950 border border-white/10 px-3 py-2 text-xs" />
            <button class="px-4 py-2 rounded-xl bg-emerald-500 text-slate-950 font-bold text-xs">+ Buat View-Only</button>
          </form>
        </section>

        <!-- 7. Audit Trail -->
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

    {#if showConnModal}
      <div class="fixed inset-0 z-50 bg-black/75 backdrop-blur-sm flex items-end sm:items-center justify-center p-3">
        <div class="w-full max-w-md rounded-2xl border border-white/15 bg-slate-900 p-4 space-y-3 shadow-2xl">
          <div class="flex items-center justify-between">
            <h3 class="font-bold text-sm flex items-center gap-2"><Wifi size={16} class="text-emerald-400" /> Koneksi Wi-Fi &amp; Luar Rumah (4G)</h3>
            <button onclick={() => showConnModal = false} class="text-xs px-2.5 py-1 rounded-lg bg-white/10 hover:bg-white/15">Tutup</button>
          </div>
          <div class="text-[11px] rounded-xl bg-slate-950 border border-white/10 px-3 py-2 text-slate-300 break-all">
            Server aktif: <b class="text-emerald-300">{getApiBase() || '-'}</b>
          </div>
          <div class="space-y-2.5 text-xs">
            <div>
              <label for="c-lan" class="block text-slate-400 mb-1">Server Wi-Fi Rumah (LAN)</label>
              <input id="c-lan" bind:value={lanUrl} type="url" placeholder="http://192.168.1.11:8000" class="w-full rounded-xl bg-slate-950 border border-white/10 px-3 py-2" />
            </div>
            <div>
              <label for="c-rem" class="block text-slate-400 mb-1">Server Luar Rumah (Direct Cloudflare Tunnel)</label>
              <input id="c-rem" bind:value={remoteUrl} type="url" placeholder="https://xxxx.trycloudflare.com" class="w-full rounded-xl bg-slate-950 border border-white/10 px-3 py-2" />
            </div>
          </div>
          <div class="grid grid-cols-2 gap-2 text-xs">
            <button onclick={() => { saveDualUrls(lanUrl, remoteUrl); setActiveApiBase(lanUrl); usingRemote = isUsingRemote(); showConnModal = false; refreshAll(); if (tab === 'live') startWebRTC(); }} class="py-2 rounded-xl bg-emerald-500/20 border border-emerald-500/35 text-emerald-300 font-bold">🏠 Pakai Wi-Fi Rumah</button>
            <button onclick={() => { if (!remoteUrl.trim()) { toast('Isi URL Tunnel dulu atau ketik /link di Telegram', true); return; } saveDualUrls(lanUrl, remoteUrl); setActiveApiBase(remoteUrl); usingRemote = isUsingRemote(); showConnModal = false; refreshAll(); if (tab === 'live') startWebRTC(); }} class="py-2 rounded-xl bg-sky-500/20 border border-sky-500/35 text-sky-300 font-bold">🌐 Pakai Luar Rumah (4G)</button>
          </div>
          <button onclick={() => { saveDualUrls(lanUrl, remoteUrl); if (usingRemote && remoteUrl.trim()) setActiveApiBase(remoteUrl); else setActiveApiBase(lanUrl); usingRemote = isUsingRemote(); showConnModal = false; toast('Pengaturan koneksi disimpan!'); refreshAll(); }} class="w-full py-2.5 rounded-xl bg-emerald-500 text-slate-950 font-bold text-xs">Simpan &amp; Sambung</button>
          <p class="text-[11px] text-slate-400 leading-relaxed">Ketik <b>/link</b> di Bot Telegram kapan saja untuk mendapat link Luar Rumah terbaru (otomatis pindah ke Tunnel saat keluar rumah tanpa perlu keluar akun).</p>
        </div>
      </div>
    {/if}

    <!-- Bottom Navigation (Atur strictly hidden for View-Only) -->
    <nav style="padding-bottom: max(0.5rem, env(safe-area-inset-bottom));" class="fixed bottom-0 inset-x-0 z-30 border-t border-white/10 bg-[#070b14]/95 backdrop-blur px-2 py-2 flex justify-around">
      <button onclick={() => switchTab('live')} class="flex flex-col items-center gap-0.5 px-3 py-1 rounded-xl text-xs {tab === 'live' ? 'text-emerald-400 font-bold' : 'text-slate-400'}">
        <Video size={18} /> Live
      </button>
      <button onclick={() => switchTab('events')} class="flex flex-col items-center gap-0.5 px-3 py-1 rounded-xl text-xs {tab === 'events' ? 'text-emerald-400 font-bold' : 'text-slate-400'}">
        <AlertTriangle size={18} /> Kejadian
      </button>
      <button onclick={() => switchTab('drive')} class="flex flex-col items-center gap-0.5 px-3 py-1 rounded-xl text-xs {tab === 'drive' ? 'text-emerald-400 font-bold' : 'text-slate-400'}">
        <HardDrive size={18} /> Drive
      </button>
      <button onclick={() => switchTab('plates')} class="flex flex-col items-center gap-0.5 px-3 py-1 rounded-xl text-xs {tab === 'plates' ? 'text-emerald-400 font-bold' : 'text-slate-400'}">
        <Car size={18} /> Plat
      </button>
      {#if role === 'admin'}
        <button onclick={() => switchTab('settings')} class="flex flex-col items-center gap-0.5 px-3 py-1 rounded-xl text-xs {tab === 'settings' ? 'text-emerald-400 font-bold' : 'text-slate-400'}">
          <Settings size={18} /> Atur
        </button>
      {/if}
    </nav>
  </div>
{/if}
