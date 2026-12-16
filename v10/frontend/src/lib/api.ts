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
      getAuthToken?: () => string;
      getRefreshToken?: () => string;
      setAuthSession?: (token: string, refresh: string, email: string, role: string) => void;
      clearAuthSession?: () => void;
      openServerSettings?: () => void;
    };
  }
}

export const IS_STANDALONE =
  typeof window !== 'undefined' &&
  (location.hostname === 'app.cctvsatpam.local' || !!window.AndroidBridge);

export function getApiBase(): string {
  try {
    const b = window.AndroidBridge?.getApiBase?.();
    if (b) return b.replace(/\/+$/, '');
  } catch {}
  const saved = localStorage.getItem('cctv_v10_api_base') || '';
  if (saved) return saved.replace(/\/+$/, '');
  return IS_STANDALONE ? 'https://cctv1211.vercel.app' : '';
}

export function setApiBase(url: string) {
  const clean = url.trim().replace(/\/+$/, '');
  if (clean) localStorage.setItem('cctv_v10_api_base', clean);
  else localStorage.removeItem('cctv_v10_api_base');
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

export async function apiFetch(path: string, init: RequestInit = {}): Promise<Response> {
  const base = getApiBase();
  const tok = getToken();
  const headers = new Headers(init.headers || {});
  if (tok && !headers.has('Authorization')) {
    headers.set('Authorization', `Bearer ${tok}`);
  }
  let res = await fetch(`${base}${path}`, { ...init, headers, credentials: IS_STANDALONE ? 'omit' : 'include' });
  if (res.status === 401 && getRefreshToken()) {
    const rr = await fetch(`${base}/api/auth/refresh`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ refresh_token: getRefreshToken() }),
    });
    if (rr.ok) {
      const d = await rr.json();
      saveSession({
        access_token: d.access_token,
        refresh_token: d.refresh_token || getRefreshToken(),
        email: d.email || localStorage.getItem('cctv_v10_email') || '',
        role: d.role === 'admin' ? 'admin' : 'viewer',
      });
      headers.set('Authorization', `Bearer ${d.access_token}`);
      res = await fetch(`${base}${path}`, { ...init, headers, credentials: IS_STANDALONE ? 'omit' : 'include' });
    }
  }
  return res;
}
