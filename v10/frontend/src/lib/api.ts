export interface Session {
  access_token: string;
  refresh_token: string;
  email: string;
  role: 'admin' | 'viewer';
}

declare global {
  interface Window {
    AndroidBridge?: {
      getApiBase?: () => string;
      setActiveApiBase?: (url: string) => void;
      getLanUrl?: () => string;
      getRemoteUrl?: () => string;
      setDualUrls?: (lanUrl: string, remoteUrl: string) => void;
      scanLanServers?: () => string;
      getAuthToken?: () => string;
      getRefreshToken?: () => string;
      setAuthSession?: (token: string, refresh: string, email: string, role: string) => void;
      clearAuthSession?: () => void;
      openServerSettings?: () => void;
      playAlarmSound?: () => void;
      playAlarmLoop?: () => void;
      stopAlarmSound?: () => void;
      isAlarmPlaying?: () => boolean;
      enterPiP?: () => void;
      hasMicPermission?: () => boolean;
      requestMicPermission?: () => void;
      getAppInfo?: () => string;
    };
  }
}

export const IS_STANDALONE =
  typeof window !== 'undefined' &&
  (location.hostname === 'app.cctvsatpam.local' || !!window.AndroidBridge);

/** Alamat server perlu diisi hanya bila halaman ini bukan disajikan oleh server CCTV-nya sendiri (APK, Vercel, mode dev). */
export const NEEDS_SERVER_URL =
  IS_STANDALONE ||
  (typeof window !== 'undefined' && (location.hostname.endsWith('.vercel.app') || location.port === '5173'));

export const DEFAULT_LAN_URL = 'http://192.168.1.11:8000';

export function getLanUrl(): string {
  try {
    const u = window.AndroidBridge?.getLanUrl?.();
    if (u) return u.replace(/\/+$/, '');
  } catch {}
  return (localStorage.getItem('cctv_v10_lan_url') || DEFAULT_LAN_URL).replace(/\/+$/, '');
}

export function getRemoteUrl(): string {
  try {
    const u = window.AndroidBridge?.getRemoteUrl?.();
    if (u) return u.replace(/\/+$/, '');
  } catch {}
  return (localStorage.getItem('cctv_v10_remote_url') || '').replace(/\/+$/, '');
}

export function saveDualUrls(lanUrl: string, remoteUrl: string) {
  const lan = lanUrl.trim().replace(/\/+$/, '') || DEFAULT_LAN_URL;
  const rem = remoteUrl.trim().replace(/\/+$/, '');
  localStorage.setItem('cctv_v10_lan_url', lan);
  localStorage.setItem('cctv_v10_remote_url', rem);
  const cur = (localStorage.getItem('cctv_v10_api_base') || '').replace(/\/+$/, '');
  if (!cur || (cur !== lan && cur !== rem)) {
    localStorage.setItem('cctv_v10_api_base', lan);
  }
  try {
    window.AndroidBridge?.setDualUrls?.(lan, rem);
  } catch {}
}

export function getApiBase(): string {
  // Dibuka lewat Wi-Fi rumah atau link tunnel: server-nya adalah alamat yang sedang dibuka
  if (!NEEDS_SERVER_URL) return '';
  try {
    const b = window.AndroidBridge?.getApiBase?.();
    if (b) return b.replace(/\/+$/, '');
  } catch {}
  const saved = localStorage.getItem('cctv_v10_api_base') || '';
  if (saved) return saved.replace(/\/+$/, '');
  return getLanUrl();
}

export function setActiveApiBase(url: string) {
  const clean = url.trim().replace(/\/+$/, '');
  if (!clean) return;
  const prev = getApiBase();
  localStorage.setItem('cctv_v10_api_base', clean);
  try {
    window.AndroidBridge?.setActiveApiBase?.(clean);
  } catch {}
  if (clean !== prev && typeof window !== 'undefined') {
    window.dispatchEvent(new CustomEvent('cctv-api-base-changed', { detail: clean }));
  }
}

export function isUsingRemote(): boolean {
  if (!NEEDS_SERVER_URL) return location.protocol === 'https:';
  const rem = getRemoteUrl();
  return Boolean(rem && getApiBase() === rem);
}

export function getToken(): string {
  try {
    const t = window.AndroidBridge?.getAuthToken?.();
    if (t) return t;
  } catch {}
  return localStorage.getItem('cctv_v10_token') || '';
}

export function getRefreshToken(): string {
  try {
    const t = window.AndroidBridge?.getRefreshToken?.();
    if (t) return t;
  } catch {}
  return localStorage.getItem('cctv_v10_refresh') || '';
}

export function saveSession(s: Session) {
  localStorage.setItem('cctv_v10_token', s.access_token);
  localStorage.setItem('cctv_v10_refresh', s.refresh_token || '');
  localStorage.setItem('cctv_v10_email', s.email);
  localStorage.setItem('cctv_v10_role', s.role);
  try {
    window.AndroidBridge?.setAuthSession?.(s.access_token, s.refresh_token || '', s.email, s.role);
  } catch {}
}

export function getSession(): Session | null {
  const token = getToken();
  if (!token) return null;
  const email = localStorage.getItem('cctv_v10_email') || 'admin@cctv.local';
  const role = (localStorage.getItem('cctv_v10_role') === 'viewer' ? 'viewer' : 'admin') as 'admin' | 'viewer';
  return { access_token: token, refresh_token: getRefreshToken(), email, role };
}

export function clearSession() {
  localStorage.removeItem('cctv_v10_token');
  localStorage.removeItem('cctv_v10_refresh');
  localStorage.removeItem('cctv_v10_email');
  localStorage.removeItem('cctv_v10_role');
  try {
    window.AndroidBridge?.clearAuthSession?.();
  } catch {}
}

export function mediaUrl(path: string): string {
  const base = getApiBase();
  const tok = getToken();
  const sep = path.includes('?') ? '&' : '?';
  return `${base}${path}${tok ? `${sep}access_token=${encodeURIComponent(tok)}` : ''}`;
}

async function _fetchWithTimeout(url: string, init: RequestInit, ms = 6000): Promise<Response> {
  const ctrl = new AbortController();
  const t = setTimeout(() => ctrl.abort(), ms);
  try {
    return await fetch(url, { ...init, signal: ctrl.signal });
  } finally {
    clearTimeout(t);
  }
}

export interface ApiInit extends RequestInit {
  /** Batas waktu tunggu. Bawaan: GET singkat, perintah (POST/DELETE) 60 detik. */
  timeoutMs?: number;
  /** Izinkan perintah diulang ke alamat lain saat waktu habis (hanya untuk perintah yang aman diulang, mis. login). */
  retryOnTimeout?: boolean;
}

/** Smart Dual-Link Fetch: coba server aktif (LAN); jika gagal & ada Direct Remote (Tunnel/Tailscale), otomatis failover! */
export async function apiFetch(path: string, init: ApiInit = {}): Promise<Response> {
  const { timeoutMs, retryOnTimeout, ...rest } = init;
  let base = getApiBase();
  const tok = getToken();
  const headers = new Headers(rest.headers || {});
  if (tok && !headers.has('Authorization')) {
    headers.set('Authorization', `Bearer ${tok}`);
  }
  const opts: RequestInit = { ...rest, headers, credentials: IS_STANDALONE ? 'omit' : 'include' };
  const isRead = !rest.method || rest.method === 'GET';

  let res: Response;
  const hasAlt = Boolean(IS_STANDALONE && getRemoteUrl());
  const readMs = hasAlt ? 3200 : IS_STANDALONE ? 4500 : 10000;
  const ms = timeoutMs ?? (isRead ? readMs : 60000);
  try {
    res = await _fetchWithTimeout(`${base}${path}`, opts, ms);
  } catch (err: any) {
    const alt = base === getLanUrl() ? getRemoteUrl() : getLanUrl();
    // Perintah yang kehabisan waktu mungkin sudah dijalankan server: jangan dikirim dua kali (sirine, PTZ, suara).
    const safeToRepeat = isRead || retryOnTimeout || err?.name !== 'AbortError';
    if (IS_STANDALONE && alt && alt !== base && safeToRepeat) {
      res = await _fetchWithTimeout(`${alt}${path}`, opts, isRead ? 8000 : Math.max(ms, 15000));
      setActiveApiBase(alt);
      base = alt;
    } else {
      throw err;
    }
  }

  if (res.status === 401 && path !== '/api/auth/login') {
    const fresh = getRefreshToken() ? await refreshAccessToken(base) : '';
    if (fresh) {
      headers.set('Authorization', `Bearer ${fresh}`);
      res = await _fetchWithTimeout(`${base}${path}`, { ...opts, headers }, Math.max(ms, 8000));
    }
    if (res.status === 401 && typeof window !== 'undefined') {
      window.dispatchEvent(new CustomEvent('cctv-session-expired'));
    }
  }
  return res;
}

let refreshing: Promise<string> | null = null;

/** Satu permintaan refresh untuk semua panggilan paralel: refresh token Supabase hanya berlaku sekali pakai. */
function refreshAccessToken(base: string): Promise<string> {
  refreshing ??= (async () => {
    try {
      const rr = await _fetchWithTimeout(`${base}/api/auth/refresh`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ refresh_token: getRefreshToken() }),
      }, 15000);
      if (!rr.ok) return '';
      const d = await rr.json();
      saveSession({
        access_token: d.access_token,
        refresh_token: d.refresh_token || getRefreshToken(),
        email: d.email || localStorage.getItem('cctv_v10_email') || '',
        role: d.role === 'admin' ? 'admin' : 'viewer',
      });
      return d.access_token as string;
    } catch {
      return '';
    } finally {
      refreshing = null;
    }
  })();
  return refreshing;
}
