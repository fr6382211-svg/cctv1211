// Tampilan CCTV Satpam, dipakai di aplikasi Android, browser, dan Telegram. Semua teks dari server dipasang sebagai teks biasa (bukan HTML).
const app = document.getElementById('app');
const ICON = {
  live: 'M3 7h12v10H3zM15 11l6-3v8l-6-3', bell: 'M6 16V11a6 6 0 0 1 12 0v5l2 2H4zM10 21h4', film: 'M4 5h16v14H4zM8 5v14M16 5v14M4 12h16', gear: 'M4 7h10M18 7h2M4 17h2M10 17h10M14 5v4M8 15v4',
  up: 'M6 15l6-6 6 6', down: 'M6 9l6 6 6-6', left: 'M15 6l-6 6 6 6', right: 'M9 6l6 6-6 6', home: 'M4 11l8-7 8 7v9h-5v-6H9v6H4z', mic: 'M12 3a3 3 0 0 1 3 3v6a3 3 0 0 1-6 0V6a3 3 0 0 1 3-3zM5 11a7 7 0 0 0 14 0M12 18v3',
  eye: 'M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12zM12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6', shut: 'M3 3l18 18M10 6a9 9 0 0 1 12 6 14 14 0 0 1-3 4M6 8a14 14 0 0 0-4 4s4 7 10 7a10 10 0 0 0 4-1', turn: 'M4 12a8 8 0 0 1 14-5l2 2M20 4v5h-5M20 12a8 8 0 0 1-14 5l-2-2M4 20v-5h5',
  light: 'M9 18h6M10 21h4M8 14a6 6 0 1 1 8 0v1H8z', cam: 'M4 8h4l2-3h4l2 3h4v11H4zM12 16a3 3 0 1 0 0-6 3 3 0 0 0 0 6', siren: 'M6 18v-5a6 6 0 0 1 12 0v5M4 21h16M12 2v2M3 7l2 1M21 7l-2 1', full: 'M4 9V4h5M15 4h5v5M20 15v5h-5M9 20H4v-5',
  mute: 'M4 9v6h4l5 4V5L8 9zM17 9l4 6M21 9l-4 6', sound: 'M4 9v6h4l5 4V5L8 9zM17 8a6 6 0 0 1 0 8', star: 'M12 4l2.500 5 5.500.800-4 3.900 1 5.500-5-2.600-5 2.600 1-5.500-4-3.900 5.500-.800z', zin: 'M5 12h14M12 5v14', zout: 'M5 12h14',
  line: 'M3 12h18M7 8v8M12 5v14M17 9v6', find: 'M11 18a7 7 0 1 0 0-14 7 7 0 0 0 0 14zM16 16l5 5', shield: 'M12 3l8 3v6c0 5-3.500 8-8 9-4.500-1-8-4-8-9V6zM9 12l2 2 4-4',
  grid: 'M4 4h6v6H4zM14 4h6v6h-6zM4 14h6v6H4zM14 14h6v6h-6z', chart: 'M5 20V11M12 20V4M19 20v-6', chat: 'M4 5h16v11H10l-5 4v-4H4zM8 9h8M8 12h5', phone: 'M7 3h10v18H7zM11 18h2', help: 'M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zM9.500 9.500a2.500 2.500 0 1 1 3.500 2.300c-.700.300-1 .700-1 1.700M12 17v.1',
  wifi: 'M3 9a13 13 0 0 1 18 0M6 12.500a8.500 8.500 0 0 1 12 0M9 16a4 4 0 0 1 6 0M12 19.500v.1', off: 'M3 3l18 18M3 9a13 13 0 0 1 5-3M12 5a13 13 0 0 1 9 4M6 12.500a8.500 8.500 0 0 1 4-2.300M9 16a4 4 0 0 1 6 0M12 19.500v.1', share: 'M8 12H5v9h14v-9h-3M12 15V3M8 7l4-4 4 4', dl: 'M12 3v12M8 11l4 4 4-4M4 20h16', pip: 'M3 5h18v14H3zM12 12h7v5h-7z',
  user: 'M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM4 21a8 8 0 0 1 16 0', sun: 'M12 16a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM12 2v2M12 20v2M2 12h2M20 12h2M5 5l1.400 1.400M17.600 17.600L19 19M5 19l1.400-1.400M17.600 6.400L19 5', lock: 'M6 11h12v9H6zM8.500 11V8a3.500 3.500 0 0 1 7 0v3', x: 'M6 6l12 12M18 6L6 18', check: 'M5 12.500l4.500 4.500L19 7.500', warn: 'M12 4l9 16H3zM12 10v4M12 17v.1',
  cal: 'M4 6h16v14H4zM4 10h16M8 3v4M16 3v4', people: 'M9 11a3.500 3.500 0 1 0 0-7 3.500 3.500 0 0 0 0 7zM2 20a7 7 0 0 1 14 0M16 4.500a3.500 3.500 0 0 1 0 6.500M18 14a7 7 0 0 1 4 6', ruler: 'M8 3h8v18H8zM8 7h3M8 11h4M8 15h3', zone: 'M5 5l10-1 5 7-4 9-11-2z', cog: 'M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM12 2v3M12 19v3M4 6l2.500 1.500M17.500 16.500L20 18M4 18l2.500-1.500M17.500 7.500L20 6', drive: 'M7 18a4.500 4.500 0 0 1-.500-9A6 6 0 0 1 18 10a4 4 0 0 1 0 8z', rec: 'M12 20a8 8 0 1 0 0-16 8 8 0 0 0 0 16zM12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6z', clock: 'M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zM12 7v5l3 2', save: 'M6 3h12v18l-6-5-6 5z',
};
const icon = n => { const s = document.createElementNS('http://www.w3.org/2000/svg', 'svg'); s.setAttribute('viewBox', '0 0 24 24'); s.setAttribute('class', 'i'); s.setAttribute('aria-hidden', 'true'); const p = document.createElementNS(s.namespaceURI, 'path'); p.setAttribute('d', ICON[n] || ICON.cog); s.append(p); return s; };
function h(tag, props, ...kids) {
  const [name, ...cls] = tag.split('.'), e = document.createElement(name); if (cls.length) e.className = cls.join(' ');
  for (const [k, v] of Object.entries(props || {})) { if (v == null || v === false) continue; if (k.startsWith('on')) e.addEventListener(k.slice(2), v); else if (k in e && k !== 'list') e[k] = v; else e.setAttribute(k, v); }
  e.append(...kids.flat(3).filter(x => x != null && x !== false)); return e;
}
let tt; const toast = m => { if (!m) return; const t = document.getElementById('toast'); t.textContent = m; t.className = 'on'; clearTimeout(tt); tt = setTimeout(() => t.className = '', 4500); };

// ---------------------------------------------------------------- kemampuan HP, hanya ada di dalam aplikasi Android
const inApp = location.hostname === '127.0.0.1' && /CCTVSatpamApp\//.test(navigator.userAgent), old = window.SatpamHP || null;      // old: aplikasi 1.0, sampai diperbarui
async function hp(what, data = {}, raw) {
  const q = raw ? '?' + new URLSearchParams(data) : '', r = await fetch('/hp/' + what + q, { method: 'POST', headers: raw ? {} : { 'Content-Type': 'application/json' }, body: raw || JSON.stringify(data) }), d = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(d.detail || 'HP ini tidak bisa menjalankannya'); return d;
}
/** Simpan ke HP atau bagikan. src: alamat di server, atau isi filenya. */
async function give(src, name, share) {
  if (inApp) { const d = { do: share ? 'bagikan' : 'simpan', name, type: src.type || '' }; return (typeof src === 'string' ? await hp(d.do, { path: src, name }) : await hp('berkas', d, src)).message; }
  const blob = typeof src === 'string' ? await api(src.replace('/api/', '')) : src;
  if (share && navigator.canShare) { const f = new File([blob], name, { type: blob.type }); if (navigator.canShare({ files: [f] })) { await navigator.share({ files: [f] }).catch(() => { }); lapor('bagikan', name); return; } }
  if (old) { const r = new FileReader(); r.onload = () => old.save(name, blob.type, r.result.slice(r.result.indexOf(',') + 1)); r.readAsDataURL(blob); return; }
  const u = URL.createObjectURL(blob); h('a', { href: u, download: name }).click(); setTimeout(() => URL.revokeObjectURL(u), 9000);
}
const save = (blob, name) => give(blob, name).then(toast, e => toast(e.message));
/** Tautan unduhan biasa juga lewat HP bila di dalam aplikasi. */
if (inApp) document.addEventListener('click', e => { const a = e.target.closest?.('a[href^="/api/"]'); if (!a) return; e.preventDefault(); const u = new URL(a.href), p = u.pathname, zip = u.searchParams.get('kind') === 'zip'; toast('Menyimpan ke HP...'); hp('simpan', { path: p + u.search, name: `cctv-${Date.now()}.` + (p.endsWith('photo') ? 'jpg' : p.endsWith('file') ? (zip ? 'zip' : 'pdf') : 'mp4') }).then(r => toast(r.message), x => toast(x.message)); });

let saved = 0;      // jam data yang sedang tampil bila laptop tidak terjangkau
async function api(path, method = 'GET', data, raw) {
  let r;
  try { r = await fetch('/api/' + path, { method, credentials: 'same-origin', headers: { 'x-satpam': '1', ...(data && !raw ? { 'Content-Type': 'application/json' } : {}) }, body: data ? (raw ? data : JSON.stringify(data)) : undefined }); }
  catch { throw new Error('Laptop CCTV tidak terjangkau. Periksa internet atau Wi-Fi.'); }
  if (r.status === 401 && me) { me = null; login(); }
  if (!r.ok) { let m = 'Gagal (' + r.status + ')'; try { m = (await r.json()).detail || m; } catch { } throw Object.assign(new Error(typeof m === 'string' ? m : 'Data tidak valid'), { status: r.status }); }
  const at = +r.headers.get('x-simpanan') || 0; if (path === 'state' || at) saved = at;
  return (r.headers.get('content-type') || '').includes('json') ? r.json() : r.blob();
}
/** Jalankan perintah tombol: tombol terkunci selama berjalan, dan hasil atau kesalahannya selalu ditampilkan. */
const run = fn => async ev => { const b = ev?.currentTarget; if (b?.disabled) return; if (b) { b.disabled = true; b.classList.add('busy'); } try { const m = await fn(ev); if (typeof m === 'string') toast(m); } catch (e) { toast(e.message); } finally { if (b) { b.disabled = false; b.classList.remove('busy'); } } };
const shutter = d => h('button.x', { type: 'button', 'aria-label': 'Tutup', onclick: () => d().close() }, icon('x'));
function sheet(...kids) { const d = h('dialog', { onclick: e => e.target === d && d.close(), onclose: () => { d.querySelectorAll('video').forEach(v => v.pause()); d.remove(); } }, shutter(() => d), h('div.in', null, kids)); document.body.append(d); d.showModal(); return d; }
const confirm = (text, yes, bad) => new Promise(done => { const d = h('dialog.ask', { onclose: () => { d.remove(); done(d.returnValue === 'y'); } }, h('div.in', null, h('p', null, text), h('button.big' + (bad ? '.alarm' : '.main'), { onclick: () => d.close('y') }, yes), h('button.big', { onclick: () => d.close('') }, 'Batal'))); document.body.append(d); d.showModal(); });
const jam = (t, d) => new Date(t * 1000).toLocaleString('id-ID', d ? { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' } : { hour: '2-digit', minute: '2-digit', second: '2-digit' });
const pukul = t => new Date(t * 1000).toLocaleTimeString('id-ID', { hour: '2-digit', minute: '2-digit' });
const hari = t => { const d = new Date(t * 1000), n = new Date(), k = Math.round((new Date(n).setHours(0, 0, 0, 0) - new Date(d).setHours(0, 0, 0, 0)) / 864e5); return k === 0 ? 'Hari ini' : k === 1 ? 'Kemarin' : d.toLocaleDateString('id-ID', { weekday: 'long', day: 'numeric', month: 'long' }); };
const koma = (n, d = 1) => Number(n).toLocaleString('id-ID', { maximumFractionDigits: d });
const LV = { waspada: 'Waspada', bahaya: 'Bahaya' }, KIND = { orang: 'Orang', kendaraan: 'Kendaraan', hewan: 'Hewan', gerakan: 'Gerakan', sistem: 'Sistem', barang: 'Barang', api: 'Api', darurat: 'Darurat', suara: 'Suara', paket: 'Paket', pintu: 'Pintu' };
let me = null, st = null, view = 'home', poll = 0, jump = 0, clean = [], phone = null;
const store = (k, v) => { try { if (v === undefined) return localStorage.getItem(k); localStorage.setItem(k, v); } catch { } };
const light = () => { const t = store('tampilan') || 'hp'; return t === 'terang' || (t === 'hp' && matchMedia('(prefers-color-scheme:light)').matches); };
const theme = () => { const r = document.documentElement; r.dataset.theme = light() ? 'terang' : 'gelap'; r.dataset.huruf = store('huruf') || 'biasa'; bars(); };
/** Warna bilah atas dan bawah Android mengikuti halaman. */
const bars = () => { if (!inApp) return; const c = getComputedStyle(document.documentElement), hex = n => parseInt(c.getPropertyValue(n).trim().slice(1), 16), blue = view === 'home' || !me, dark = view === 'live' && me; hp('warna', { atas: dark ? 0x04143a : hex(blue ? '--sky' : '--bg'), bawah: dark ? 0x04143a : hex(me ? '--card' : '--sky'), terang: light() && !dark && !!me, terang_atas: light() && !blue && !dark }).catch(() => { }); };
matchMedia('(prefers-color-scheme:light)').addEventListener?.('change', () => theme());
const isAdmin = () => me?.role === 'admin', isOfficer = () => isAdmin() || me?.role === 'petugas';
const onLeave = f => clean.push(f);
/** Yang dilakukan pengguna tanpa perintah ke server ikut dilaporkan ke Telegram. Kiriman yang gagal tidak mengganggu layar. */
const lapor = (what, value = '', result = '') => { if (me) fetch('/api/activity', { method: 'POST', credentials: 'same-origin', headers: { 'x-satpam': '1', 'Content-Type': 'application/json' }, body: JSON.stringify({ what, value, result }) }).catch(() => { }); };
const appLink = code => `intent://sambung?u=${encodeURIComponent(location.origin)}&k=${code || ''}#Intent;scheme=cctvsatpam;package=id.cctvsatpam.app;S.browser_fallback_url=${encodeURIComponent(location.origin + '/aplikasi.apk')};end`;
const onAndroid = () => !inApp && !old && /Android/.test(navigator.userAgent) && !/^#tgWebApp/.test(location.hash);
const gate = (...kids) => (delete document.documentElement.dataset.page, app.replaceChildren(h('div.gate', null, h('div.hero', null, h('img', { src: '/icon.svg', alt: '' }), h('h1', null, 'CCTV Satpam')), h('div.panel', null, kids))));
/** Tautan masuk dibuka di browser HP: tawarkan aplikasinya dulu, karena kodenya hanya berlaku sekali. */
const choose = code => new Promise(go => gate(h('h2', null, 'Mau dibuka di mana?'), h('a.btn.main.big', { href: appLink(code) }, 'Buka di aplikasi Android'), h('button.big', { onclick: () => go() }, 'Lanjut di browser'), h('small', null, 'Belum punya aplikasinya? ', h('a', { href: '/aplikasi.apk' }, 'Unduh dan pasang'), ', lalu buka tautan ini lagi.')));
theme();

// ---------------------------------------------------------------- menyambungkan HP ke laptop
/** Halaman pertama di aplikasi: cari laptop CCTV, atau tempel tautan dari bot. */
function connect(note) {
  leave(); me = null; bars();
  const out = h('div.list2', { 'aria-live': 'polite' }), word = h('input', { placeholder: '192.168.1.11 atau tautan dari bot', autocapitalize: 'none', 'aria-label': 'Alamat atau tautan' });
  const use = (url, all, code) => run(async () => { await hp('pakai', { url, lain: all }); await begin(code); });
  const show = d => { if (d.langsung) return begin(d.kode); out.replaceChildren(...(d.alamat.length ? [h('h3', null, 'Laptop CCTV ditemukan'), ...d.alamat.map(u => h('button.big.main', { onclick: use(u, d.alamat, d.kode) }, 'Sambungkan ke ' + u.replace(/^https?:\/\//, ''))), h('small', null, 'Lanjutkan hanya bila alamat ini dari laptop atau bot Telegram milikmu sendiri.')] : [h('p', null, h('b', null, 'Laptop belum ketemu.')), h('p.dim', null, 'Periksa dua hal: laptop CCTV menyala, dan HP ini memakai Wi-Fi rumah. Dari luar rumah, ketik /link di bot Telegram, lalu bagikan pesannya ke aplikasi ini.')])); };
  const seek = h('button.big.main', { onclick: run(async () => { out.replaceChildren(h('div.radar', null, icon('wifi')), h('p.mid', null, 'Mencari di Wi-Fi rumah, sekitar 15 detik...')); try { await show(await hp('cari')); } catch (e) { out.replaceChildren(); throw e; } }) }, icon('find'), 'Cari laptop CCTV');
  gate(h('h2', null, 'Sambungkan ke rumah'), note && h('p.note', { role: 'alert' }, note), seek, out, h('details', null, h('summary', null, 'Punya alamat atau tautan?'), h('form.stack', { onsubmit: e => e.preventDefault() }, word, h('button.big', { onclick: run(async () => show(await hp('sambung', { teks: word.value }))) }, 'Sambungkan'))),
    phone?.kamera ? h('button.big', { onclick: run(() => hp('langsung').then(() => { })) }, icon('cam'), 'Buka kamera tanpa laptop') : h('button.plain', { onclick: () => camKit() }, 'Laptop mati? Buka kamera langsung'));
}
/** Mode tanpa laptop: kamera dibuka HP sendiri di Wi-Fi rumah. */
async function camKit() {
  phone = await hp('info').catch(() => phone); const ip = h('input', { inputMode: 'decimal', placeholder: 'Kosongkan, nanti dicari sendiri' }), pw = h('input', { autocapitalize: 'characters', autocomplete: 'off', placeholder: 'ABCDEF' });
  const act = aksi => run(async () => { const r = await hp('bekal', { aksi, host: ip.value, password: pw.value }); d.close(); phone = await hp('info'); if (view === 'phone') shell.go('phone'); return r.message; });
  const d = sheet(h('h2', null, 'Kamera tanpa laptop'), h('p', null, 'Saat laptop mati, HP ini membuka kamera langsung lewat Wi-Fi rumah. Kamu juga bisa menjadikan HP ini penjaga: berbunyi dan mengirim foto ke Telegram saat ada gerakan.'),
    phone?.kamera && [h('button.big.main', { onclick: run(async () => { await hp('langsung'); d.close(); }) }, icon('cam'), 'Buka kamera sekarang'), h('button.big.bad', { onclick: act('hapus') }, 'Hapus data kamera dari HP ini')],
    isAdmin() && !phone?.telegram && [h('h3', null, 'Cara cepat'), h('p.dim', null, 'Alamat kamera dan bot Telegram diambil dari laptop, lalu disandikan di HP ini. Siapkan hanya di HP milikmu sendiri.'), h('button.big' + (phone?.kamera ? '' : '.main'), { onclick: act('ambil') }, 'Siapkan dari laptop')],
    !phone?.kamera && h('details', { open: !isAdmin() }, h('summary', null, 'Isi sendiri'), h('div.stack', null, h('label.f', null, h('span', null, 'Kode verifikasi kamera'), pw, h('small', null, 'Enam huruf besar pada stiker di badan kamera EZVIZ.')), h('label.f', null, h('span', null, 'Alamat IP kamera'), ip), h('button.big', { onclick: act('isi') }, 'Sambungkan'), h('small', null, 'Dengan cara ini HP penjaga tetap berbunyi, tetapi fotonya belum bisa dikirim ke Telegram.'))));
}

// ---------------------------------------------------------------- masuk
function login(msg) {
  leave(); bars(); const n = h('input', { autocomplete: 'username', autocapitalize: 'none', required: true }), p = h('input', { type: 'password', autocomplete: 'current-password', required: true }), c = h('input', { inputMode: 'numeric', autocomplete: 'one-time-code', maxLength: 7 }), two = h('label.f', { hidden: true }, h('span', null, 'Kode 6 angka dari aplikasi autentikator'), c), b = h('button.main.big', { type: 'submit' }, 'Masuk'), note = h('p.note', { role: 'alert', hidden: !msg }, msg || '');
  const say = m => { note.textContent = m; note.hidden = !m; };
  gate(h('h2', null, 'Masuk'), h('form.stack', { onsubmit: async e => { e.preventDefault(); b.disabled = true; say(''); try { me = await api('login', 'POST', { name: n.value, password: p.value, code: c.value }); await enter(); } catch (x) { if (/^Kode 6 angka/.test(x.message)) { two.hidden = false; c.value = ''; c.focus(); } say(x.status === 401 && /^Gagal/.test(x.message) ? 'Nama atau password salah' : x.message); b.disabled = false; } } },
    h('label.f', null, h('span', null, 'Nama atau email'), n), h('label.f', null, h('span', null, 'Password'), p), two, note, b),
    h('small', null, inApp ? 'Tanpa password: ketik /link di bot Telegram, lalu bagikan pesannya ke aplikasi ini.' : 'Tanpa password: buka layar CCTV di laptop lalu pindai kodenya, atau minta tautan ke bot Telegram dengan tombol Buka aplikasi.'), inApp && h('button.plain', { onclick: () => connect() }, 'Ganti laptop CCTV'));
}
function leave() { clean.splice(0).forEach(f => f()); }

// ---------------------------------------------------------------- kerangka
const PAGES = { home: 'Beranda', live: 'Pantau', events: 'Kejadian', more: 'Lainnya', command: 'Komando', stats: 'Wawasan', ask: 'Tanya AI', kept: 'Tersimpan', set: 'Atur', phone: 'Aplikasi di HP ini', help: 'Bantuan' };      // garis waktu dan pencarian dilaporkan server sendiri
const UNDER = { command: 'more', stats: 'more', ask: 'more', kept: 'more', set: 'more', phone: 'more', help: 'more' };
function shell() {
  const tabs = [['home', 'Beranda', 'home'], ['events', 'Kejadian', 'bell'], ['live', 'Pantau', 'live'], ['rec', 'Rekaman', 'line'], ['more', 'Lainnya', 'grid']];
  const main = h('main'), nav = h('nav', { 'aria-label': 'Menu utama' }, h('div.name', null, h('img', { src: '/icon.svg', alt: '' }), 'CCTV Satpam'), tabs.map(([id, t, ic]) => h('button', { onclick: () => go(id), 'data-id': id }, h('span.pill', null, icon(ic)), t)));
  app.replaceChildren(h('div.shell', null, main), nav);
  const trail = [];
  const go = (id, at, back) => {
    leave(); if (!back && view !== id) trail.push(view); if (trail.length > 20) trail.shift(); view = id; if (PAGES[id]) lapor('halaman', PAGES[id]); jump = at || 0;
    nav.querySelectorAll('button').forEach(b => b.dataset.id === (UNDER[id] || id) ? b.setAttribute('aria-current', 'page') : b.removeAttribute('aria-current'));
    const box = h('main'); document.querySelector('main').replaceWith(box); document.documentElement.dataset.page = id; scrollTo(0, 0); bars();
    if (UNDER[id]) box.append(h('button.back', { onclick: () => back_() }, icon('left'), 'Kembali'));
    ({ home, live, events, rec, more, command, stats, ask: askPage, kept, set, phone: phonePage, help })[id](box);
  };
  const back_ = () => { const to = trail.pop(); go(to && to !== view ? to : 'home', 0, true); };
  /** Tombol kembali Android: tutup lembaran, lalu halaman sebelumnya, lalu Beranda. */
  window.satpamBack = () => { const d = [...document.querySelectorAll('dialog[open]')].pop(); if (d) { d.close(); return 1; } if (view === 'home') return 0; back_(); return 1; };
  const mark = h('b.num', { hidden: true }); nav.querySelector('[data-id=more]').append(mark); subs.clear(); subs.add(s => { const n = isOfficer() ? s.open : 0; mark.hidden = !n; mark.textContent = n > 99 ? '99+' : n || ''; mark.title = n + ' kejadian terbuka'; });
  shell.go = go; view = 'home'; go('home'); clearInterval(poll); poll = setInterval(refresh, 3000); refresh();
}
const subs = new Set();
async function refresh() { if (!me || document.hidden) return; try { const s = await api('state'); if (saved) s.off = 'Laptop tidak terjangkau'; st = s; } catch (e) { if (!me) return; st = { ...(st || {}), off: e.message }; } alarm.on(!!st.siren?.active && !st.off); subs.forEach(f => f(st)); }
document.addEventListener('visibilitychange', () => !document.hidden && refresh());
const watch = f => { subs.add(f); onLeave(() => subs.delete(f)); if (st) f(st); };
/** Judul halaman dengan satu kalimat penjelas. */
const top = (t, sub) => h('header.top', null, h('h1', null, t), sub && h('p.dim', null, sub));
/** Pita kecil di halaman mana pun saat yang tampil adalah salinan di HP. */
const stale = box => { const n = h('div.stale', { hidden: true }, icon('off'), h('span')); box.append(n); watch(s => { n.hidden = !s.off; n.lastChild.textContent = saved ? `Laptop tidak terjangkau. Ini salinan di HP, ${hari(saved).toLowerCase()} ${pukul(saved)}.` : 'Laptop tidak terjangkau.'; }); };

// ---------------------------------------------------------------- pemutar siaran
/** Siaran langsung dengan kotak deteksi. wide: di halaman Pantau, gambarnya bisa diperbesar dengan dua jari. */
function player(wide) {
  const video = h('video', { autoplay: true, playsInline: true, muted: true }), img = h('img', { alt: 'Siaran kamera', hidden: true }), msg = h('div.msg', null, 'Menyambungkan...'), veil = document.createElementNS('http://www.w3.org/2000/svg', 'svg'), dot = h('span.dot'), tagt = h('span', null, 'Langsung');
  // Suara di elemen terpisah: bila digabung, peramban menahan gambar untuk menunggu suara yang masih diubah formatnya.
  const sound = h('audio', { autoplay: true, muted: true }), marks = h('div.marks', { 'aria-hidden': 'true' }), lag = h('span'), lens = h('div.lens', null, video, img, veil, marks);
  const mute = h('button', { 'aria-label': 'Suara', onclick: () => { loud = !heard(); store('suara', loud ? '1' : '0'); listen(); lapor('suara', loud ? 'nyala' : 'mati'); } }, icon('mute'));
  // Suara menyala sendiri. Bila peramban menolak sebelum layar disentuh, dicoba lagi pada sentuhan pertama.
  let loud = store('suara') !== '0';
  const heard = () => !(pc ? sound : video).muted, face = () => mute.replaceChildren(icon(heard() ? 'sound' : 'mute'));
  const listen = () => { const el = pc ? sound : video; el.muted = !loud; if (pc) video.muted = true; face(); el.play().catch(() => { if (!el.muted) { el.muted = true; el.play().catch(() => { }); } face(); }); };
  const touch = () => { if (loud && !heard() && (pc || pipe)) listen(); }; addEventListener('pointerdown', touch); onLeave(() => removeEventListener('pointerdown', touch));
  veil.setAttribute('class', 'veil'); veil.setAttribute('viewBox', '0 0 100 100'); veil.setAttribute('preserveAspectRatio', 'none');
  const stage = h('div.stage', null, lens, sound, msg, h('span.tag', null, dot, tagt, lag), h('div.over', null, mute, h('button', { 'aria-label': 'Layar penuh', onclick: () => (stage.requestFullscreen ? stage.requestFullscreen() : video.webkitEnterFullscreen?.()) }, icon('full'))));
  if (wide) zoomable(stage, lens); else stage.addEventListener('click', e => e.target.closest('button') || shell.go('live'));
  let pc, dead = false, timer, plain = false, wantOn = false, pipe = null, meter, es, away = false;
  const shut = () => { clearTimeout(timer); clearInterval(meter); lag.textContent = ''; es?.close(); es = null; marks.replaceChildren(); pipe?.abort(); pipe = null; pc?.close(); pc = null; sound.srcObject = null; video.srcObject = null; if (video.src) { video.removeAttribute('src'); video.load(); } img.removeAttribute('src'); img.hidden = true; };
  const fallback = () => { if (dead || !wantOn) return; shut(); watchBoxes(); plain = true; img.hidden = false; img.src = '/api/live.mjpeg?t=' + Date.now(); msg.hidden = true; mute.hidden = true; img.onerror = () => { if (!dead && plain) { msg.hidden = false; msg.textContent = 'Siaran terputus, mencoba lagi...'; timer = setTimeout(connect, 4000); } }; };
  // Kotak deteksi didorong server begitu jadi.
  const watchBoxes = () => { es?.close(); es = new EventSource('/api/live/boxes'); const live = new Map(); es.onmessage = e => { const now = new Set(), n = {}; for (const b of JSON.parse(e.data)) { const key = b.id ?? b.kind + (n[b.kind] = (n[b.kind] || 0) + 1); now.add(key); let d = live.get(key); if (!d) { d = h('div.' + b.kind, null, h('span')); live.set(key, d); marks.append(d); } const [x, y, X, Y] = b.box; d.style.cssText = `left:${x * 100}%;top:${y * 100}%;width:${(X - x) * 100}%;height:${(Y - y) * 100}%`; d.firstChild.textContent = [b.label, b.info, b.score >= 40 && 'skor ' + b.score].filter(Boolean).join(' · '); d.classList.toggle('hot', b.score >= 40); } for (const [k, d] of live) if (!now.has(k)) { d.remove(); live.delete(k); } }; };
  // Jeda yang bisa diukur HP: perjalanan di jaringan ditambah antrean pemutar. Jeda di dalam kamera tidak termasuk.
  const measure = c => { let was = null, still = 0; meter = setInterval(async () => { if (c !== pc) return; let v, rtt = 0; (await c.getStats()).forEach(s => { if (s.type === 'inbound-rtp' && s.kind === 'video') v = s; if (s.type === 'candidate-pair' && s.nominated && s.currentRoundTripTime) rtt = s.currentRoundTripTime; }); if (!v || c !== pc) return;
    if (was) { const n = v.jitterBufferEmittedCount - was.jitterBufferEmittedCount; if (n > 0) { still = 0; lag.textContent = ' · ' + ((v.jitterBufferDelay - was.jitterBufferDelay) / n + rtt / 2).toFixed(2).replace('.', ',') + ' dtk'; } else if (++still >= 3) connect(); } was = v; }, 1500); };
  // Dari luar rumah: video H.264 yang sama lewat HTTPS, dengan pemutar yang selalu mengejar gambar terbaru.
  async function stream() {
    const MS = window.ManagedMediaSource || window.MediaSource; if (dead || !wantOn) return; if (!MS) return fallback(); shut(); watchBoxes(); msg.hidden = false; msg.textContent = 'Menyambungkan...'; mute.hidden = false;
    const ctl = pipe = new AbortController(), ok = () => ctl === pipe && !dead, again = () => { if (ok()) { shut(); timer = setTimeout(stream, 1500); } };
    try {
      const ms = new MS(); video.disableRemotePlayback = true; video.src = URL.createObjectURL(ms); await new Promise(r => ms.addEventListener('sourceopen', r, { once: true })); if (!ok()) return;
      const opus = MS.isTypeSupported('video/mp4; codecs="avc1.64001f,opus"'), res = await fetch('/api/live.mp4?audio=' + (opus ? 1 : 0), { signal: ctl.signal }); if (!res.ok) throw new Error('siaran');
      const rd = res.body.getReader(); let head = new Uint8Array(0), sb, t0 = 0, m0 = 0; const q = [];
      const put = () => { if (!sb || sb.updating || !q.length) return; sb.appendBuffer(q.shift()); };
      for (; ;) {
        const { value, done } = await rd.read(); if (done || !ok()) break;
        if (!sb) {
          const j = new Uint8Array(head.length + value.length); j.set(head); j.set(value, head.length); head = j; const s = new TextDecoder('latin1').decode(head), i = s.indexOf('avcC'); if (i < 0 || s.indexOf('moof') < 0) { if (head.length > 4e6) throw new Error('format'); continue; }
          const hx = [5, 6, 7].map(k => head[i + k].toString(16).padStart(2, '0')).join(''), type = `video/mp4; codecs="avc1.${hx}${/Opus/.test(s) ? ',opus' : ''}"`; if (!MS.isTypeSupported(type)) { fallback(); return; }
          sb = ms.addSourceBuffer(type); sb.mode = 'segments'; setTimeout(listen, 300); sb.onupdateend = () => { const b = video.buffered; if (b.length) { const end = b.end(b.length - 1), d = end - video.currentTime; if (!t0) { t0 = performance.now(); m0 = end; } if (d > 1.5 || video.currentTime < b.start(0)) video.currentTime = Math.max(b.start(0), end - .25); else video.playbackRate = d > .6 ? 1.15 : 1; if (video.paused) video.play().catch(() => { }); const late = (performance.now() - t0) / 1000 - (end - m0); lag.textContent = ' · ' + (Math.max(0, late) + Math.max(0, d)).toFixed(1).replace('.', ',') + ' dtk'; if (late > 4) return again(); if (!sb.updating && end - b.start(0) > 40) { sb.remove(0, end - 15); return; } } put(); };
          q.push(head);
        } else q.push(value);
        put();
      } again();
    } catch { if (ok()) { if (video.videoWidth) again(); else fallback(); } }
  }
  const open = () => { if (wantOn && !dead) away ? stream() : connect(); };
  async function connect() {
    if (dead || !wantOn) return; shut(); watchBoxes(); plain = false; mute.hidden = false; msg.hidden = false; msg.textContent = 'Menyambungkan...';
    if (!window.RTCPeerConnection) return fallback();
    try {
      const c = pc = new RTCPeerConnection({ iceServers: [{ urls: 'stun:stun.l.google.com:19302' }] }), media = new MediaStream();
      c.addTransceiver('video', { direction: 'recvonly' }); c.addTransceiver('audio', { direction: 'recvonly' });
      c.ontrack = e => { try { e.receiver.jitterBufferTarget = 0; } catch { } if ('playoutDelayHint' in e.receiver) e.receiver.playoutDelayHint = 0; if (e.track.kind === 'audio') { sound.srcObject = new MediaStream([e.track]); listen(); return; } media.addTrack(e.track); video.muted = true; video.srcObject = media; video.play().catch(() => { }); };
      c.onconnectionstatechange = () => { if (c === pc && ['failed', 'disconnected'].includes(c.connectionState)) { clearTimeout(timer); timer = setTimeout(() => c === pc && c.connectionState !== 'connected' && connect(), 2500); } };
      timer = setTimeout(() => { if (c === pc && !video.videoWidth) { away = true; open(); } }, location.protocol === 'https:' ? 3500 : 7000); measure(c);
      await c.setLocalDescription(await c.createOffer());
      await new Promise(r => { if (c.iceGatheringState === 'complete') return r(); c.onicegatheringstatechange = () => c.iceGatheringState === 'complete' && r(); setTimeout(r, 1200); });
      const a = await api('live/webrtc', 'POST', { sdp: c.localDescription.sdp }); if (c !== pc) return;
      await c.setRemoteDescription({ type: 'answer', sdp: a.sdp });
    } catch { if (!dead) { away = true; open(); } }
  }
  video.onplaying = () => { msg.hidden = true; };
  const sleep = () => { if (document.hidden) shut(); else open(); };
  document.addEventListener('visibilitychange', sleep); onLeave(() => { dead = true; shut(); document.removeEventListener('visibilitychange', sleep); });

  let first = true;
  watch(s => {
    const on = !!s.camera?.online && !s.off, priv = s.mode === 'privasi';
    dot.className = 'dot' + (on && !priv ? ' ok' : ''); tagt.textContent = s.off ? 'Tidak tersambung' : priv ? 'Privasi' : on ? 'Langsung' : 'Terputus';
    const vk = JSON.stringify(s.masks || []); if (vk !== veil.dataset.k) { veil.dataset.k = vk; veil.replaceChildren(...(s.masks || []).map(m => { const g = document.createElementNS(veil.namespaceURI, 'polygon'); g.setAttribute('points', m.map(([x, y]) => `${x * 100},${y * 100}`).join(' ')); return g; })); }
    const want = on && !priv; if (want !== wantOn || first) { first = false; wantOn = want; if (want) open(); else shut(); }
    if (!want) { msg.hidden = false; msg.textContent = s.off ? 'Siaran berhenti karena laptop tidak terjangkau' : priv ? 'Mode privasi aktif. Kamera tidak ditayangkan dan tidak direkam.' : s.camera?.configured === false ? 'Kamera belum diatur' : 'Kamera terputus, sedang disambungkan lagi...'; }
  });
  if (inApp) { hp('tonton', { on: true }).catch(() => { }); onLeave(() => hp('tonton', { on: false }).catch(() => { })); }
  return stage;
}
/** Cubit untuk memperbesar, geser untuk melihat bagian lain, ketuk dua kali untuk kembali. */
function zoomable(box, lens) {
  const pts = new Map(); let k = 1, x = 0, y = 0, gap = 0, tap = 0;
  const put = () => { const w = box.clientWidth, t = box.clientHeight; x = Math.min(0, Math.max(w * (1 - k), x)); y = Math.min(0, Math.max(t * (1 - k), y)); lens.style.transform = k > 1 ? `translate(${x}px,${y}px) scale(${k})` : ''; box.style.touchAction = k > 1 ? 'none' : 'pan-y'; };
  const at = (n, cx, cy) => { n = Math.min(6, Math.max(1, n)); x = cx - (cx - x) * n / k; y = cy - (cy - y) * n / k; k = n; put(); };
  const two = () => { const [a, b] = [...pts.values()], r = box.getBoundingClientRect(); return [Math.hypot(a[0] - b[0], a[1] - b[1]), (a[0] + b[0]) / 2 - r.left, (a[1] + b[1]) / 2 - r.top]; };
  box.addEventListener('pointerdown', e => { if (e.target.closest('button')) return; pts.set(e.pointerId, [e.clientX, e.clientY]); if (pts.size === 2) gap = two()[0]; });
  box.addEventListener('pointermove', e => { const p = pts.get(e.pointerId); if (!p) return; const d = [e.clientX - p[0], e.clientY - p[1]]; pts.set(e.pointerId, [e.clientX, e.clientY]); if (pts.size === 2) { const [g, cx, cy] = two(); at(k * g / (gap || g), cx, cy); gap = g; } else if (k > 1) { x += d[0]; y += d[1]; put(); } });
  const end = e => { if (!pts.delete(e.pointerId) || e.type !== 'pointerup') return; const now = Date.now(), r = box.getBoundingClientRect(); if (now - tap < 300) { at(k > 1 ? 1 : 2.5, e.clientX - r.left, e.clientY - r.top); tap = 0; } else tap = now; };
  ['pointerup', 'pointercancel', 'pointerleave'].forEach(n => box.addEventListener(n, end)); box.addEventListener('wheel', e => { e.preventDefault(); const r = box.getBoundingClientRect(); at(k * (e.deltaY < 0 ? 1.2 : 1 / 1.2), e.clientX - r.left, e.clientY - r.top); }, { passive: false }); box.style.touchAction = 'pan-y';
}

// ---------------------------------------------------------------- potongan yang dipakai beberapa halaman
const act = (ic, t, fn, cls) => h('button.act' + (cls || ''), { onclick: run(fn) }, h('span.pill', null, icon(ic)), h('span', null, t));
const honk = async () => { if (await confirm('Bunyikan sirine sekarang?', 'Bunyikan sirine', true)) { await api('siren', 'POST', { on: true }); refresh(); } };
const snap = async () => { const b = await api('live.jpg?simpan=1'); return give(b, `cctv-${Date.now()}.jpg`); };
const MODES = [['normal', 'Normal', 'shield', 'Kejadian dicatat dan dikirim ke HP.'], ['siaga', 'Siaga', 'siren', 'Orang yang tidak dikenal langsung dianggap bahaya dan sirine menyala.'], ['privasi', 'Privasi', 'shut', 'Kamera tidak merekam dan tidak mendeteksi.']];
function modeCard() {
  const say = h('p.dim', { 'aria-live': 'polite' }), seg = h('div.modes', { role: 'group', 'aria-label': 'Mode' }, MODES.map(([m, t, ic]) => h('button', { 'data-m': m, disabled: !isAdmin(), onclick: run(async () => { await api('mode', 'POST', { mode: m }); await refresh(); }) }, icon(ic), t)));
  watch(s => { seg.querySelectorAll('button').forEach(b => { b.setAttribute('aria-pressed', b.dataset.m === s.mode); if (!b.classList.contains('busy')) b.disabled = !isAdmin() || !!s.off; }); say.textContent = MODES.find(m => m[0] === s.mode)?.[3] || ''; });
  return h('section.card', null, h('h2', null, 'Mode penjagaan'), seg, say);
}
function sirenBox() {
  const box = h('div'); let sig = '';
  watch(s => { const k = JSON.stringify([s.siren?.active, s.siren?.left, s.off]); if (k === sig) return; sig = k; box.replaceChildren(...(s.siren?.active && !s.off ? [h('div.siren', null, icon('siren'), h('b.grow', null, s.siren.hold ? 'Sirine menyala sampai dimatikan' : `Sirine menyala, ${s.siren.left} detik lagi`), h('button', { onclick: () => { alarm.hush(); if (inApp) hp('senyap').catch(() => { }); else old?.hush(); lapor('senyap'); } }, 'Senyapkan HP ini'), isOfficer() && h('button.alarm', { onclick: run(async () => { await api('siren', 'POST', { on: false }); refresh(); }) }, 'Matikan'))] : [])); });
  return box;
}

// ---------------------------------------------------------------- beranda
/** Satu kalimat yang menjawab: apakah rumah baik-baik saja? */
function mood(s) {
  if (s.off) return ['off', 'Laptop rumah tidak terjangkau', saved ? `Data di bawah adalah salinan ${hari(saved).toLowerCase()} pukul ${pukul(saved)}.` : 'Periksa listrik, internet, atau laptop di rumah.'];
  if (s.siren?.active) return ['siren', 'Sirine sedang menyala', 'Periksa kamera, lalu matikan bila sudah aman.'];
  if (s.mode === 'privasi') return ['shut', 'Kamera sedang ditutup', 'Mode privasi aktif, jadi tidak ada yang direkam.'];
  if (s.camera?.configured === false) return ['cam', 'Kamera belum diatur', 'Sambungkan kameranya lewat tombol di bawah.'];
  if (!s.camera?.online) return ['off', 'Kamera terputus', 'Sedang disambungkan lagi.'];
  if (isOfficer() && s.open) return ['warn', s.open === 1 ? 'Ada 1 kejadian yang perlu dilihat' : `Ada ${s.open} kejadian yang perlu dilihat`, 'Ketuk di sini untuk memeriksanya.'];
  if (s.detector && !s.detector.ready) return ['clock', 'Pengenalan belum siap', 'Siaran tetap bisa dilihat. Orang dan kendaraan belum dikenali.'];
  if (s.problems?.length) return ['check', 'Tidak ada bahaya', 'Ada catatan sistem yang perlu dibaca di bawah.'];
  return ['check', 'Rumah aman', s.mode === 'siaga' ? 'Mode siaga aktif. Orang asing langsung membunyikan sirine.' : 'Tidak ada yang perlu diperiksa.'];
}
function home(main) {
  main.className = 'home'; const hr = new Date().getHours(); document.documentElement.dataset.langit = hr < 5 || hr >= 19 ? 'malam' : hr < 9 ? 'pagi' : hr < 16 ? 'siang' : 'sore';
  const cam = h('b', null, 'CCTV Satpam'), face = h('span.face'), line = h('h1', null, 'Menghubungi rumah...'), sub = h('p'), sky = h('span.sky'), say = h('button.mood', { onclick: () => { if (st?.open && isOfficer() && !st.off) shell.go('command'); else shell.go('live'); } }, face, h('span.grow', null, line, sub));
  const gone = h('section.card.gone', { hidden: true }), prob = h('div'), recent = h('div.reel'), sums = h('div.sums'), bars2 = h('div.day', { role: 'group', 'aria-label': 'Kejadian per jam hari ini' }), pass = h('small');
  const talk = h('button.act', null, h('span.pill', null, icon('mic')), h('span', null, 'Bicara')); hookTalk(talk);
  const tile = (id, ic, t, d) => h('button.tile', { onclick: () => shell.go(id) }, h('span.pill', null, icon(ic)), h('b', null, t), h('small', null, d));
  main.append(h('div.skybox', null, h('div.hello', null, cam, sky), say),
    h('div.cols', null, h('div.col', null, h('div.float', null, player(false)), sirenBox(), gone, prob,
      isAdmin() && h('div.quick', null, act('siren', 'Sirine', honk, '.hot'), talk, act('cam', 'Foto', snap), act('light', 'Lampu', () => lamp())),
      modeCard()),
    h('div.col', null, h('section.card', null, h('div.row.sp', null, h('h2', null, 'Kejadian terbaru'), h('button.plain', { onclick: () => shell.go('events') }, 'Lihat semua')), recent),
      h('section.card', null, h('h2', null, 'Hari ini'), sums, bars2, pass),
      h('div.tiles', null, tile('stats', 'chart', 'Wawasan', 'Pola 7 dan 30 hari'), isAdmin() && tile('ask', 'chat', 'Tanya AI', 'Siapa datang semalam?'), tile('kept', 'save', 'Tersimpan', 'Yang kamu tandai'), isOfficer() && tile('command', 'shield', 'Komando', 'Tangani kejadian')))));
  const day = async () => { try {
    const d = await api('today'), hi = Math.max(1, ...d.hours), at = new Date().getHours(), c = d.counts;
    sky.textContent = d.weather ? `${d.weather.text}, ${koma(d.weather.temp)}°C` : '';
    sums.replaceChildren(...[['orang', 'orang'], ['kendaraan', 'kendaraan'], ['hewan', 'hewan']].map(([k, t]) => h('span', null, h('b', null, String(c[k] || 0)), t)), h('span' + (d.important ? '.hot' : ''), null, h('b', null, String(d.important)), 'penting'));
    pass.textContent = [`Terekam ${koma(d.recorded / 3600)} jam`, st?.detector?.passed && `lewat garis ${st.detector.passed.in} masuk, ${st.detector.passed.out} keluar`, 'ketuk batang untuk membuka jamnya'].filter(Boolean).join(', ') + '.';
    bars2.replaceChildren(...d.hours.map((n, k) => h('button' + (k === at ? '.now' : k > at ? '.next' : ''), { disabled: k > at, 'aria-label': `Jam ${k}, ${n} kejadian`, title: `${String(k).padStart(2, '0')}.00: ${n} kejadian`, onclick: () => shell.go('rec', d.start + k * 3600) }, n > 0 && h('i', { style: `height:${Math.max(8, n / hi * 100)}%` }), d.hot[k] > 0 && h('u', { style: `height:${Math.max(8, d.hot[k] / hi * 100)}%` }), k % 6 === 0 && h('em', null, String(k).padStart(2, '0')))));
  } catch { } };
  day(); const dt = setInterval(() => document.hidden || day(), 30000); onLeave(() => clearInterval(dt));
  let was = '', last = '', sig = '', offAt = null;
  watch(s => {
    cam.textContent = s.camera?.name || 'CCTV Satpam'; const [ic, t, d] = mood(s), k = ic + t + d; if (k !== was) { was = k; face.replaceChildren(icon(ic)); face.dataset.s = ic; line.textContent = t; sub.textContent = d; }
    main.querySelectorAll('.quick button').forEach(b => { if (!b.classList.contains('busy')) b.disabled = !!s.off; });
    if (!!s.off !== offAt) { offAt = !!s.off; gone.hidden = !s.off; if (s.off) gone.replaceChildren(h('h2', null, 'Yang masih bisa dipakai'), h('ul.ticks', null, h('li', null, 'Kejadian, foto, dan klip penting yang sudah tersalin di HP'), h('li', null, 'Kamera langsung, bila HP ini di Wi-Fi rumah')), inApp && h('button.main.big', { onclick: run(async () => { phone = await hp('info'); if (phone.kamera) await hp('langsung'); else camKit(); }) }, icon('cam'), 'Buka kamera tanpa laptop'), h('button.big', { onclick: run(async () => { if (!inApp) return refresh(); const r = await hp('cari'); if (r.langsung) { refresh(); return 'Laptop ditemukan lagi'; } if (r.alamat.length) { connect('Laptop ditemukan, tetapi HP ini perlu masuk lagi.'); return; } return 'Laptop belum terlihat di Wi-Fi ini'; }) }, 'Cari laptop lagi')); }
    const pk = JSON.stringify([s.problems, s.camera?.configured, !!s.off]); if (pk === sig) return; sig = pk;
    prob.replaceChildren(...(s.problems?.length && !s.off ? [h('div.warn', null, icon('warn'), h('div.grow', null, s.problems.map(p => h('div', null, p))), isAdmin() && !s.camera.configured && h('button.main', { onclick: wizard }, 'Atur kamera'))] : []));
  });
  const news = async () => { try { const r = (await api('events?limit=8')).items, k = JSON.stringify(r); if (k !== last) { last = k; recent.replaceChildren(...(r.length ? r.map(big) : [h('p.empty', null, 'Belum ada kejadian')])); } } catch { } };
  news(); const t = setInterval(() => document.hidden || news(), 8000); onLeave(() => clearInterval(t));
}
const lamp = () => { const go = on => run(async () => { const m = (await api('light', 'POST', { on })).message; d.close(); return m; }), d = sheet(h('h2', null, 'Lampu kamera'), h('button.big.main', { onclick: go(true) }, icon('light'), 'Nyalakan'), h('button.big', { onclick: go(false) }, 'Matikan')); };
const big = e => h('button.shot', { onclick: () => detail(e) }, h('span.pic', null, e.photo ? h('img', { src: `/api/media/${e.id}/photo`, alt: '', loading: 'lazy' }) : icon('film'), LV[e.level] && h('span.lv.' + e.level, null, LV[e.level])), h('b', null, title(e)), h('small', null, `${hari(e.start)}, ${pukul(e.start)}`));

// ---------------------------------------------------------------- pantau
function live(main) {
  main.className = 'watch'; const stage = player(true), presets = h('div.chips');
  const talk = h('button.talk', null, icon('mic'), h('span', null, 'Tahan untuk bicara')); hookTalk(talk);
  const step = (to, ic, label) => { const b = h('button', { 'aria-label': label }, icon(ic)); let on = false; const go = async e => { e.preventDefault(); if (on) return; on = true; b.classList.add('on'); try { do { await api('move', 'POST', { to }); } while (on); } catch (x) { toast(x.message); } on = false; b.classList.remove('on'); }, end = () => { on = false; }; b.addEventListener('pointerdown', go); ['pointerup', 'pointercancel', 'pointerleave'].forEach(n => b.addEventListener(n, end)); b.addEventListener('keydown', e => e.key === 'Enter' && go(e).then(() => { }) && end()); b.addEventListener('contextmenu', e => e.preventDefault()); onLeave(end); return b; };
  const ring = h('div.ring', null, step('atas', 'up', 'Gerakkan ke atas'), step('kiri', 'left', 'Gerakkan ke kiri'), h('button.mid', { 'aria-label': 'Ke posisi utama', onclick: run(() => { const p = st?.presets?.find(x => x.home); if (!p) throw new Error('Simpan dulu satu posisi utama'); return api(`presets/${p.id}/go`, 'POST').then(() => 'Menuju ' + p.name); }) }, icon('home')), step('kanan', 'right', 'Gerakkan ke kanan'), step('bawah', 'down', 'Gerakkan ke bawah'));
  const pip = async () => { if (inApp) return hp('mengambang').then(() => { }); const v = stage.querySelector('video'); if (!document.pictureInPictureEnabled || !v.videoWidth) throw new Error('Peramban ini tidak mendukung layar mengambang'); await v.requestPictureInPicture(); };
  const direct = inApp && h('button.main.big.keep', { hidden: true, onclick: run(async () => { phone = await hp('info'); if (phone.kamera) await hp('langsung'); else camKit(); }) }, icon('cam'), 'Buka kamera tanpa laptop');
  const film = async () => { toast('Merekam 10 detik...'); return give(await api('clip', 'POST'), `cctv-${Date.now()}.mp4`); };
  main.append(stage, h('div.deck', null, direct, h('small.tip', null, 'Cubit gambar untuk memperbesar. Ketuk dua kali untuk kembali.'), sirenBox(),
    h('div.quick', null, isAdmin() && [act('cam', 'Foto', snap), act('rec', 'Rekam', film)], act('pip', 'Mengambang', pip), act('line', 'Rekaman', async () => shell.go('rec'))),
    isAdmin() && [talk, h('div.cols2', null, h('section.card.move', null, h('h2', null, 'Gerakkan kamera'), h('div.steer', null, ring, h('div.zoom', null, step('dekat', 'zin', 'Perbesar'), step('jauh', 'zout', 'Perkecil'))), h('small', null, 'Tahan tombolnya untuk terus bergerak.')),
      h('section.card', null, h('div.row.sp', null, h('h2', null, 'Posisi tersimpan'), h('button.plain', { onclick: savePreset }, 'Simpan posisi ini')), presets)),
    h('div.quick', null, act('siren', 'Sirine', honk, '.hot'), act('light', 'Lampu', () => lamp()), act('eye', 'Analisa', look), act('find', 'Cari benda', async () => seekThing()), act('turn', 'Putar 180°', async () => { toast('Kamera berputar sambil merekam, sekitar 30 detik...'); return (await api('sweep', 'POST')).message; }))]));
  let sig = ''; watch(s => { if (direct) direct.hidden = !s.off; main.querySelectorAll('.deck button:not(.keep)').forEach(b => { if (!b.classList.contains('busy') && !b.closest('.siren')) b.disabled = !!s.off; }); const k = JSON.stringify(s.presets); if (k === sig) return; sig = k; presets.replaceChildren(...(s.presets?.length ? s.presets.map(p => h('button', { onclick: run(() => api(`presets/${p.id}/go`, 'POST').then(() => 'Menuju ' + p.name)), oncontextmenu: e => { e.preventDefault(); dropPreset(p); } }, p.home && icon('home'), p.name)) : [h('p.dim', null, 'Arahkan kamera, lalu simpan posisinya supaya bisa dituju dengan sekali ketuk.')])); });
}

// ---------------------------------------------------------------- lainnya
function more(main) {
  const go = (id, ic, t, d, extra) => h('button.line', { onclick: () => shell.go(id) }, h('span.pill', null, icon(ic)), h('span.grow', null, h('b', null, t), h('small', null, d)), extra, icon('right')), num = h('b.num.still', { hidden: true });
  const two = (k, name, list, now, set) => h('div.pick', null, h('span', null, name), h('div.seg', { role: 'group', 'aria-label': name }, list.map(([v, t]) => h('button', { 'aria-pressed': String(v === now), onclick: e => { store(k, v); e.currentTarget.parentNode.querySelectorAll('button').forEach(b => b.setAttribute('aria-pressed', b === e.currentTarget)); theme(); lapor('tampilan', `${name}: ${t}`); } }, t))));
  watch(s => { num.hidden = !s.open; num.textContent = s.open; });
  main.append(top('Lainnya'), h('section.card.who', null, h('span.face', null, icon('user')), h('div.grow', null, h('b', null, me.name), h('small', null, { admin: 'Admin, bisa mengatur semuanya', petugas: 'Petugas, memeriksa dan menangani kejadian', penonton: 'Penonton, hanya melihat' }[me.role] || me.role))),
    h('section.card.lines', null, isOfficer() && go('command', 'shield', 'Komando', 'Tangani kejadian, giliran jaga, kontak darurat', num), go('stats', 'chart', 'Wawasan', 'Pola ramai, tamu, dan plat yang sering datang'), isAdmin() && go('ask', 'chat', 'Tanya AI', 'Tanya isi catatan CCTV dengan kalimat biasa'), go('kept', 'save', 'Tersimpan', 'Kejadian yang disimpan selamanya')),
    h('section.card.lines', null, inApp && go('phone', 'phone', 'Aplikasi di HP ini', 'Alarm, jam tenang, kunci, kamera tanpa laptop'), !inApp && onAndroid() && h('a.line', { href: '/aplikasi.apk' }, h('span.pill', null, icon('phone')), h('span.grow', null, h('b', null, 'Pasang aplikasi Android'), h('small', null, 'Alarm layar penuh dan tetap bisa dibuka saat laptop mati'))), old && h('button.line', { onclick: () => old.settings() }, h('span.pill', null, icon('phone')), h('span.grow', null, h('b', null, 'Aplikasi di HP ini'), h('small', null, 'Versi baru dikirim bot, ketik /aplikasi di Telegram')), icon('right')), isAdmin() && go('set', 'cog', 'Atur CCTV', 'Kamera, zona, notifikasi, akun, sistem'), go('help', 'help', 'Bantuan', 'Cara memakai dan yang dilakukan bila ada masalah')),
    h('section.card', null, h('h2', null, 'Tampilan'), two('tampilan', 'Warna', [['terang', 'Terang'], ['gelap', 'Gelap'], ['hp', 'Ikut HP']], store('tampilan') || 'hp'), two('huruf', 'Ukuran tulisan', [['biasa', 'Biasa'], ['besar', 'Besar']], store('huruf') || 'biasa')),
    h('button.big', { onclick: run(async () => { if (!await confirm('Keluar dari CCTV di perangkat ini?' + (inApp ? ' Salinan data di HP ikut dihapus.' : ''), 'Keluar')) return; try { await api('logout', 'POST'); } catch (e) { if (!inApp) throw e; await hp('keluar'); } me = null; clearInterval(poll); try { localStorage.removeItem('tanya'); } catch { } login(); }) }, 'Keluar'));
}
function kept(main) {
  const list = h('div.days'); main.append(top('Tersimpan', 'Kejadian yang kamu tandai. Tidak akan dihapus otomatis.')); stale(main); main.append(list);
  const load = async () => { try { const r = (await api('events?limit=200&starred=1')).items.filter(e => e.starred); list.replaceChildren(...(r.length ? byDay(r, load) : [h('div.empty', null, icon('save'), h('p', null, 'Belum ada yang disimpan. Buka satu kejadian, lalu tekan Simpan selamanya.'))])); } catch (e) { toast(e.message); } }; load();
}
/** Daftar kejadian dengan judul hari. */
const byDay = (items, changed) => { const out = []; let d = ''; for (const e of items) { const k = hari(e.start); if (k !== d) { d = k; out.push(h('h2.date', null, k)); } out.push(card(e, changed)); } return out; };

// ---------------------------------------------------------------- wawasan
function stats(main) {
  let days = 7; const box = h('div.col'), seg = h('div.seg', { role: 'group', 'aria-label': 'Rentang' }, [[7, '7 hari'], [30, '30 hari']].map(([n, t]) => h('button', { 'aria-pressed': String(n === days), onclick: e => { days = n; seg.querySelectorAll('button').forEach(b => b.setAttribute('aria-pressed', b === e.currentTarget)); load(); } }, t)));
  const D = ['Senin', 'Selasa', 'Rabu', 'Kamis', 'Jumat', 'Sabtu', 'Minggu'], when = t => new Date(t * 1000).toLocaleDateString('id-ID', { weekday: 'short', day: 'numeric', month: 'short' });
  const diff = (n, b) => { if (b == null) return ''; if (!b) return n ? 'sebelumnya tidak ada' : 'sama seperti sebelumnya'; const p = Math.round((n - b) / b * 100); return p === 0 ? 'sama seperti sebelumnya' : `${p > 0 ? 'naik' : 'turun'} ${Math.abs(p)}% dari ${days} hari sebelumnya`; };
  /** Satu jenis, satu grafik: warnanya cukup satu biru dan judulnya sudah menyebut isinya. */
  const chart = (d, k, t) => { const hi = Math.max(1, ...d.rows.map(r => r[k])), tip = h('p.tip', { 'aria-live': 'polite' }, 'Ketuk satu hari untuk melihat angkanya.'); let on = null;
    return h('section.card', null, h('div.fig', null, h('h2', null, t), h('b', null, koma(d.total[k])), h('small', null, diff(d.total[k], d.before?.[k]))), h('div.cols-chart' + (days > 7 ? '.dense' : ''), { role: 'group', 'aria-label': `${t} per hari` }, d.rows.map((r, i) => h('button', { 'aria-label': `${when(r.start)}: ${r[k]}`, onclick: e => { on?.classList.remove('on'); (on = e.currentTarget).classList.add('on'); tip.replaceChildren(h('b', null, `${when(r.start)}: ${koma(r[k])}`), r[k] ? h('button.plain', { onclick: () => shell.go('rec', r.start + 43200) }, 'Buka hari itu') : ''); } }, h('i', { style: `height:${r[k] ? Math.max(3, r[k] / hi * 100) : 0}%` }), (days === 7 || i % 7 === days % 7) && h('em', null, days === 7 ? D[(new Date(r.start * 1000).getDay() + 6) % 7].slice(0, 3) : new Date(r.start * 1000).toLocaleDateString('id-ID', { day: 'numeric', month: 'short' }))))), tip); };
  async function load() {
    let d; try { d = await api('stats?days=' + days); } catch (e) { box.replaceChildren(h('div.empty', null, icon('chart'), h('p', null, e.message))); return; }
    const hi = Math.max(1, ...d.grid.flat()), cell = h('p.tip', { 'aria-live': 'polite' }, 'Ketuk satu kotak untuk melihat angkanya.'); let best = [0, 0, 0]; d.grid.forEach((r, i) => r.forEach((n, k) => { if (n > best[0]) best = [n, i, k]; }));
    const names = (t, list, none, sub) => h('section.card', null, h('h2', null, t), list.length ? h('div.rank', null, list.map(x => h('div', null, h('span', null, h('b', null, x.name), h('small', null, sub(x))), h('i', null, h('u', { style: `width:${x.n / list[0].n * 100}%` })), h('b', null, koma(x.n))))) : h('p.dim', null, none));
    box.replaceChildren(h('div.fig3', null, chart(d, 'orang', 'Orang'), chart(d, 'kendaraan', 'Kendaraan'), chart(d, 'hewan', 'Hewan')),
      h('section.card', null, h('h2', null, 'Jam ramai'), h('p', null, best[0] ? `Paling ramai ${D[best[1]]} sekitar pukul ${String(best[2]).padStart(2, '0')}.00.` : 'Belum ada yang tercatat.'), h('div.week7', null, d.grid.map((r, i) => [h('span', null, D[i].slice(0, 3)), ...r.map((n, k) => h('button', { 'aria-label': `${D[i]} pukul ${k}, ${n} kejadian`, style: n ? `--v:${Math.round(18 + 82 * n / hi)}%` : '', onclick: () => { cell.textContent = `${D[i]} pukul ${String(k).padStart(2, '0')}.00: ${n} kejadian`; } }))]), h('span'), [0, 6, 12, 18].map(k => h('em', null, String(k).padStart(2, '0')))), h('div.key', { 'aria-hidden': 'true' }, 'Sepi', h('i'), 'Ramai'), cell),
      names('Orang yang sering terlihat', d.people, 'Belum ada wajah yang dikenali. Tambahkan di Atur CCTV, bagian Wajah dan plat dikenal.', x => 'terakhir ' + jam(x.last, 1)), names('Plat yang sering datang', d.plates, 'Belum ada plat yang terbaca.', x => [x.owner, 'terakhir ' + jam(x.last, 1)].filter(Boolean).join(', ')),
      h('section.card', null, h('h2', null, 'Ketelitian'), d.accuracy.rated ? [h('div.fig', null, h('b', null, d.accuracy.pct + '%')), h('p.dim', null, `benar dari ${d.accuracy.rated} kejadian yang kamu nilai.`)] : h('p.dim', null, 'Belum ada yang dinilai. Tekan Benar atau Salah di tiap kejadian supaya alarm palsu berkurang.')),
      h('section.card', null, h('details', null, h('summary', null, 'Lihat sebagai tabel'), h('table', null, h('thead', null, h('tr', null, ['Hari', 'Orang', 'Kendaraan', 'Hewan', 'Penting'].map(t => h('th', null, t)))), h('tbody', null, d.rows.slice().reverse().map(r => h('tr', null, [when(r.start), r.orang, r.kendaraan, r.hewan, r.penting].map(v => h('td', null, String(v))))))))));
  }
  main.append(top('Wawasan', 'Kebiasaan di sekitar rumah, dari kejadian yang tercatat.')); stale(main); main.append(seg, box); load();
}

// ---------------------------------------------------------------- tanya AI
function askPage(main) {
  const log = h('div.talks', { 'aria-live': 'polite' }), q = h('input', { placeholder: 'Tulis pertanyaan', maxLength: 500, 'aria-label': 'Pertanyaan', enterKeyHint: 'send' });
  const past = JSON.parse(store('tanya') || '[]'), add = (who, t) => { const b = h('div.say.' + who, null, t); log.append(b); b.scrollIntoView({ block: 'nearest' }); return b; }, tips = h('div.tips', null, ['Siapa saja yang datang semalam?', 'Apa kejadian paling penting hari ini?', 'Ada kendaraan asing dua hari ini?', 'Jam berapa halaman paling ramai?'].map(t => h('button', { onclick: () => ask(t) }, t, icon('right'))));
  async function ask(t) { t = t.trim(); if (!t) return; q.value = ''; tips.remove(); add('aku', t); const a = add('ai', 'Sedang membaca catatan...'); a.classList.add('wait'); try { const r = (await api('ask', 'POST', { q: t })).answer; a.textContent = r; past.push([t, r]); store('tanya', JSON.stringify(past.slice(-12))); } catch (e) { a.textContent = e.message; } a.classList.remove('wait'); }
  past.forEach(([a, b]) => { add('aku', a); add('ai', b); });
  if (!past.length) log.append(tips); main.className = 'chat'; main.append(top('Tanya AI', 'Yang dikirim ke layanan AI hanya catatan kejadian, bukan gambar.'), log, h('div.ask-bar', null, h('form.find', { onsubmit: e => { e.preventDefault(); ask(q.value); } }, q, voice(t => ask(t)), h('button.main', { type: 'submit', 'aria-label': 'Kirim' }, icon('up')))));
}
/** Tombol bicara untuk mengisi kolom. Hanya ada di aplikasi Android. */
const voice = done => inApp && h('button', { type: 'button', 'aria-label': 'Ucapkan', onclick: run(async () => { const t = (await hp('dengar')).teks; if (t) done(t); }) }, icon('mic'));

// ---------------------------------------------------------------- aplikasi di HP ini
async function phonePage(main) {
  main.append(top('Aplikasi di HP ini', 'Hanya berlaku di HP ini. Telegram tetap menerima semuanya.')); const box = h('div.col'); main.append(box);
  const draw = async () => {
    let d; try { d = phone = await hp('info'); } catch (e) { return box.replaceChildren(h('p', null, e.message)); } if (!box.isConnected) return; const a = d.atur;
    const flip = (k, t, sub) => h('label.c', null, h('span.grow', null, t, sub && h('small', null, sub)), h('input', { type: 'checkbox', role: 'switch', checked: a[k], onchange: async e => { try { await hp('atur', { kunci: k, nilai: e.target.checked }); } catch (x) { toast(x.message); } draw(); } }));
    const need = (ok, t, yes, what) => !ok && h('div.warn', null, icon('warn'), h('span.grow', null, t), h('button', { onclick: run(async () => { await hp('izin', { apa: what }); }) }, yes)), time = k => h('input', { type: 'time', value: a[k], onchange: run(async e => { await hp('atur', { kunci: k, nilai: e.target.value }); }) });
    const off = new Set(a.tanpa.split(',').filter(Boolean));
    box.replaceChildren(h('div.col', null, need(d.izin.notif, 'Pemberitahuan belum diizinkan, jadi alarm tidak akan berbunyi.', 'Izinkan', 'notif'), need(d.izin.baterai, 'Penghemat baterai bisa menghentikan alarm.', 'Izinkan jalan terus', 'baterai'), need(d.izin.layar, 'Layar bahaya belum boleh muncul di atas layar kunci.', 'Izinkan', 'layar')),
      h('section.card', null, h('h2', null, 'Alarm dan pemberitahuan'), flip('alarm', 'Alarm bahaya', 'HP berbunyi dan layarnya menyala, walau aplikasinya ditutup.'), flip('hanya_bahaya', 'Hanya kejadian bahaya', 'Kejadian waspada tidak muncul di HP ini.'), flip('tenang', 'Jam tenang', 'Kejadian waspada ditahan. Bahaya tetap berbunyi.'), a.tenang && h('div.row', null, h('label.f.grow', null, h('span', null, 'Dari'), time('tenang_dari')), h('label.f.grow', null, h('span', null, 'Sampai'), time('tenang_sampai'))),
        h('h3', null, 'Kabari saya tentang'), h('div.chips.wrap', null, ['orang', 'kendaraan', 'hewan', 'barang', 'suara', 'paket', 'pintu'].map(k => h('button', { 'aria-pressed': String(!off.has(k)), onclick: run(async () => { off.has(k) ? off.delete(k) : off.add(k); await hp('atur', { kunci: 'tanpa', nilai: [...off].join(',') }); draw(); }) }, KIND[k])))),
      h('section.card', null, h('h2', null, 'Saat laptop mati'), h('p', null, d.kamera ? 'Kamera sudah siap dibuka langsung di Wi-Fi rumah.' + (d.telegram ? '' : ' Foto dari HP penjaga belum bisa dikirim ke Telegram.') : 'Siapkan sekarang, selagi laptopnya masih menyala.'), h('button.big' + (d.kamera ? '' : '.main'), { onclick: camKit }, icon('cam'), d.kamera ? 'Kamera tanpa laptop' : 'Siapkan kamera tanpa laptop'),
        flip('simpanan', 'Simpan salinan di HP', `Kejadian, foto, dan klip penting. Klip hanya disalin lewat Wi-Fi.`), a.simpanan && h('div.row.sp', null, h('small.grow', null, `${koma(d.simpanan.bytes / 1e6, 0)} MB` + (d.simpanan.at ? `, terakhir ${jam(d.simpanan.at, 1)}` : ', belum pernah')), h('button', { onclick: run(async () => { const r = await hp('salin'); draw(); return `Tersalin, ${koma(r.bytes / 1e6, 0)} MB`; }) }, 'Salin sekarang'))),
      h('section.card', null, h('h2', null, 'Keamanan dan layar'), flip('kunci', 'Kunci dengan sidik jari atau PIN', 'Diminta lagi setelah aplikasi ditinggal satu menit.'), flip('mengambang', 'Siaran mengambang otomatis', 'Saat pindah ke aplikasi lain, siaran tetap tampil kecil di pojok.')),
      h('section.card', null, h('h2', null, 'Sambungan'), h('p', null, d.alamat ? `Tersambung lewat ${d.alamat.startsWith('https') ? 'link luar rumah' : 'Wi-Fi rumah'}.` : 'Laptop sedang tidak terjangkau.'), d.alamat && h('small', { style: 'overflow-wrap:anywhere' }, d.alamat), h('button', { onclick: () => connect() }, 'Cari atau ganti laptop'), h('button', { onclick: run(async () => { const r = await hp('perbarui'); if (!r.baru) return 'Aplikasi sudah versi terbaru'; if (await confirm(`Ada versi ${r.baru}. Pasang sekarang?`, 'Pasang')) await hp('perbarui', { pasang: true }); }) }, 'Periksa pembaruan aplikasi'), h('small', null, `Versi ${d.versi}. Pemutar kamera: LibVLC (LGPL 2.1).`)));
  };
  await draw(); addEventListener('hp', draw); onLeave(() => removeEventListener('hp', draw));
}

// ---------------------------------------------------------------- bantuan
function help(main) {
  const q = (t, ...a) => h('details.card.fold', null, h('summary', null, t), h('div.body', null, a.map(x => typeof x === 'string' ? h('p', null, x) : x))), to = (t, id) => h('button', { onclick: () => shell.go(id) }, t);
  main.append(top('Bantuan'), q('Ada orang mencurigakan. Apa yang ditekan?', 'Buka Pantau untuk melihat kamera. Tekan Sirine untuk menakuti, atau tahan tombol bicara untuk menegur lewat speaker kamera.', to('Buka Pantau', 'live')), q('Apa beda Normal, Siaga, dan Privasi?', ...MODES.map(m => `${m[1]}: ${m[3]}`)), q('Mencari kejadian kemarin', 'Buka Kejadian, lalu tulis dengan kalimat biasa, misalnya "motor merah kemarin sore". Di Rekaman kamu bisa menggeser garis waktu ke jam tertentu.', to('Buka Kejadian', 'events')),
    q('Alarm sering salah', 'Di tiap kejadian ada tombol Benar dan Salah. Yang dinilai salah akan ditahan bila muncul lagi di tempat yang sama.'), q('Laptop di rumah mati', 'Aplikasi tetap terbuka dengan salinan kejadian terakhir. Di Wi-Fi rumah, kamera bisa dibuka langsung, dan HP bisa dijadikan penjaga.', 'Yang berhenti selama laptop mati: pengenalan orang, rekaman 24 jam, sirine rumah, dan melihat kamera dari luar rumah.', inApp && h('button', { onclick: camKit }, 'Kamera tanpa laptop')), q('Membuka dari luar rumah', 'Ketik /link di bot Telegram, lalu bagikan pesannya ke aplikasi ini. Link itu bisa berganti, dan aplikasi mengikutinya sendiri selama sering dibuka.'),
    q('Siapa yang tahu apa yang saya tekan?', 'Semua yang dilakukan di aplikasi dilaporkan ke Telegram pemilik, beserta hasilnya. Password dan kode tidak ikut dikirim.'), q('Nomor darurat', h('p', null, 'Polisi ', h('a.tel', { href: 'tel:110' }, '110'), ', ambulans ', h('a.tel', { href: 'tel:119' }, '119'), ', pemadam ', h('a.tel', { href: 'tel:113' }, '113'), ', darurat umum ', h('a.tel', { href: 'tel:112' }, '112'))));
  let link; if (isAdmin()) api('app/info').then(d => { if (d.drive) main.append(h('button.big', { onclick: () => { lapor('halaman', 'Google Drive'); inApp ? hp('buka', { url: d.drive }) : open(d.drive, '_blank', 'noopener'); } }, icon('drive'), 'Buka rekaman di Google Drive')); }).catch(() => { });
}

function seekThing() {
  const w = h('input', { maxLength: 40, placeholder: 'Contoh: sepeda, payung, kardus' }), out = h('div', { 'aria-live': 'polite', style: 'display:grid;gap:10px' });
  sheet(h('h2', null, 'Cari benda di gambar sekarang'), h('form.row', { onsubmit: e => e.preventDefault() }, h('span.grow', null, h('label.f', null, h('span', null, 'Nama benda'), w)), h('button.main', { onclick: run(async () => { if (!w.value.trim()) throw new Error('Tulis nama bendanya dulu'); out.textContent = 'Mencari, bisa sampai setengah menit...'; try { const d = await api('find', 'POST', { word: w.value }); out.replaceChildren(h('p', { style: 'white-space:pre-line' }, d.text), h('img.big', { src: d.photo, alt: 'Hasil pencarian' })); } catch (e) { out.textContent = ''; throw e; } }) }, 'Cari')), out);
}
async function look() {
  const d = await api('analyze', 'POST');
  sheet(h('h2', null, 'Analisa ' + jam(d.at)), h('img.big', { src: d.photo, alt: 'Gambar kamera saat ini' }), d.items.length ? h('div.list', null, d.items.map(i => h('div.row.sp', null, h('span.grow', null, h('b', null, i.label, i.plate ? ' ' + i.plate : ''), h('small', { style: 'display:block' }, i.text || 'Terlihat')), i.kind === 'orang' && meter(i.score)))) : h('p', null, 'Tidak ada orang, kendaraan, atau hewan yang terlihat saat ini.'));
}
const meter = n => h('span.lv.' + (n >= 75 ? 'bahaya' : n >= 40 ? 'waspada' : 'aman'), { title: 'Skor ancaman' }, `Skor ${n}/100`);
// HP yang membuka aplikasi ikut berbunyi selama sirine menyala.
const alarm = { ctx: null, quiet: false, t: 0, hush() { this.quiet = true; this.off(); }, off() { clearInterval(this.t); this.t = 0; this.ctx?.close(); this.ctx = null; },
  on(active) { if (!active) { this.quiet = false; if (this.t) this.off(); return; } if (this.quiet || this.t) return; const c = this.ctx = new (window.AudioContext || window.webkitAudioContext)(), o = c.createOscillator(), g = c.createGain(); o.type = 'square'; g.gain.value = .25; o.connect(g); g.connect(c.destination); o.start(); let up = false; this.t = setInterval(() => { if (c.state === 'suspended') c.resume().catch(() => { }); o.frequency.linearRampToValueAtTime((up = !up) ? 1400 : 700, c.currentTime + .45); navigator.vibrate?.(300); }, 500); } };
const dropPreset = async p => { if (await confirm(`Hapus posisi ${p.name}?`, 'Hapus', true)) { await api('presets/' + p.id, 'DELETE').catch(e => toast(e.message)); refresh(); } };
function savePreset() {
  const n = h('input', { maxLength: 32, placeholder: 'Contoh: Gerbang' }), c = h('input', { type: 'checkbox' });
  const d = sheet(h('h2', null, 'Simpan posisi kamera'), h('label.f', null, h('span', null, 'Nama posisi'), n), h('label.c', null, h('span', null, 'Jadikan posisi utama'), c), h('button.main', { onclick: run(async () => { await api('presets', 'POST', { name: n.value, home: c.checked }); d.close(); refresh(); return 'Posisi tersimpan'; }) }, 'Simpan'),
    (st?.presets || []).length > 0 && h('div.list', null, st.presets.map(p => h('div.row.sp', null, p.name, h('button.bad', { onclick: () => { d.close(); dropPreset(p); } }, 'Hapus')))));
}
function hookTalk(b) {
  let rec, parts, stream, held = false, mic = false;
  const label = t => { b.lastChild.textContent = t; b.classList.toggle('on', held); }, rest = b.lastChild.textContent;
  const start = async e => {
    e.preventDefault(); if (held) return; held = true;
    if (inApp) { try { await hp('bicara', { on: true }); mic = true; if (held) label('Lepas untuk kirim'); else stop(); } catch (x) { held = false; toast(x.message); } return; }      // mikrofon aplikasi jalan juga di Wi-Fi rumah
    if (old) { if (old.talk(true)) label('Lepas untuk kirim'); else held = false; return; }
    if (!navigator.mediaDevices?.getUserMedia || !window.MediaRecorder) { held = false; return toast('Mikrofon hanya bisa dipakai lewat link https (link luar rumah).'); }
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } });
      if (!held) return stream.getTracks().forEach(t => t.stop());
      rec = new MediaRecorder(stream); parts = []; rec.ondataavailable = x => parts.push(x.data);
      rec.onstop = async () => { stream.getTracks().forEach(t => t.stop()); label('Mengirim...'); try { toast((await api('talk', 'POST', new Blob(parts), true)).message); } catch (x) { toast(x.message); } label(rest); };
      rec.start(); label('Lepas untuk kirim');
    } catch { held = false; toast('Izin mikrofon ditolak'); }
  };
  const stop = async () => { mic = false; held = false; label('Mengirim...'); try { toast((await hp('bicara', { on: false })).message); } catch (x) { toast(x.message); } label(rest); };
  const end = () => { if (mic) { stop(); return; } if (old && held) { old.talk(false); held = false; label(rest); } held = false; if (rec?.state === 'recording') rec.stop(); };
  b.addEventListener('pointerdown', start); ['pointerup', 'pointercancel', 'pointerleave'].forEach(k => b.addEventListener(k, end)); b.addEventListener('contextmenu', e => e.preventDefault());
  b.addEventListener('keydown', e => e.key === ' ' && !e.repeat && start(e)); b.addEventListener('keyup', e => e.key === ' ' && end()); onLeave(end);
}

// ---------------------------------------------------------------- kejadian
const title = e => e.who || e.label;
function card(e, changed) {
  return h('button.ev', { onclick: () => detail(e, typeof changed === 'function' ? changed : undefined) }, e.photo ? h('img.ph', { src: `/api/media/${e.id}/photo`, alt: '', loading: 'lazy' }) : h('span.ph', null, icon('film')),
    h('span.t', null, h('b', null, title(e)), h('small', null, pukul(e.start), e.plate ? ' · ' + e.plate : '', e.clip ? ' · ada klip' : ''), e.text && h('small.two', null, e.text), h('span.row', null, LV[e.level] && h('span.lv.' + e.level, null, LV[e.level]), !!e.starred && h('span.lv.star', null, 'Tersimpan'))));
}
/** Apa yang terlihat, seberapa yakin, dan kenapa dianggap penting. */
function reason(e) {
  const x = e.explain || {}, sc = e.kind === 'orang' && e.profile?.score != null;
  return h('section', { style: 'display:grid;gap:10px' }, (x.sure || sc) && h('div.row', null, x.sure && h('span.ur', null, x.sure), sc && meter(e.profile.score)),
    x.why?.length > 0 && [h('h3', null, e.level === 'normal' ? 'Catatan' : 'Kenapa dianggap penting'), h('ul.why.' + e.level, null, x.why.map(w => h('li', null, w)))]);
}
/** Kartu ciri satu orang. Yang tidak terbaca ditulis apa adanya, bukan ditebak. */
function traits(e) {
  if (e.kind !== 'orang' || !e.profile?.activity) return e.text && h('p', null, e.text);
  const big = x => x && x[0].toUpperCase() + x.slice(1), none = 'Tidak terlihat jelas', one = (p, who) => h('dl.ciri', null, [['Sedang', big(p.activity)], ['Baju', big([p.top, p.pattern, p.sleeve && 'lengan ' + p.sleeve].filter(Boolean).join(', '))], ['Celana', big(p.bottom)], ['Dipakai', big([p.head, ...(p.worn || [])].filter(Boolean).join(', '))], ['Dibawa', p.items?.join(', ')],
    ['Tinggi', p.height?.length && `Sekitar ${p.height[0]} sampai ${p.height[1]} cm`], ['Umur', p.age && big(p.age) + ' (perkiraan)'], ['Gerak-gerik', big((p.gestures || []).join(', '))], ['Wajah', who || (p.face ? `Mirip ${p.face}, masih ragu` : 'Tidak dikenal atau tidak terlihat')], ['Kemunculan', p.visit > 1 && `Ke-${p.visit} hari ini dengan pakaian mirip`]]
    .filter(([k, v]) => v || ['Baju', 'Celana', 'Tinggi', 'Umur'].includes(k)).map(([k, v]) => [h('dt', null, k), h('dd' + (v ? '' : '.dim'), null, v || none)]));
  return h('section', null, h('h3', null, 'Kartu ciri'), one(e.profile, e.who), (e.profile.others || []).map((o, i) => [h('h3', null, 'Orang ' + (i + 2)), one(o, o.who)]), h('small', null, 'Tinggi dan umur hanya perkiraan dari gambar, bukan bukti.'));
}
/** Penilaian pemilik rumah. Dipakai untuk nilai ketelitian dan menahan alarm palsu yang mirip. */
const judge = e => h('div.row', null, h('span.grow', null, 'Apakah laporan ini benar?'), ...[[true, 'Benar'], [false, 'Salah']].map(([ok, t]) => h('button', { onclick: run(async () => { const s = await api(`events/${e.id}/rate`, 'POST', { ok }); return (ok ? 'Dicatat benar.' : 'Dicatat salah. Yang mirip di tempat yang sama akan ditahan.') + (s.rated >= 10 ? ` Ketelitian 7 hari: ${s.pct}%` : ''); }) }, t)));
function detail(e, changed) {
  lapor('kejadian', `${title(e)}, ${jam(e.start, 1)}`);
  const d = sheet(h('h2', null, title(e)), e.clip ? h('video', { src: `/api/media/${e.id}/clip`, controls: true, playsInline: true, autoplay: true, muted: true, poster: e.photo ? `/api/media/${e.id}/photo` : '' }) : e.photo && h('img.big', { src: `/api/media/${e.id}/photo`, alt: 'Foto kejadian' }),
    h('p.dim', null, new Date(e.start * 1000).toLocaleString('id-ID', { dateStyle: 'full', timeStyle: 'medium' })), h('div.quick', null, act('line', 'Di rekaman', async () => { d.close(); shell.go('rec', e.start - 4); }), (e.clip || e.photo) && act('share', 'Bagikan', () => give(`/api/media/${e.id}/${e.clip ? 'clip' : 'photo'}`, `cctv-${e.id}.${e.clip ? 'mp4' : 'jpg'}`, true)), e.photo && act('find', 'Perbesar', async () => zoomPhoto(`/api/media/${e.id}/photo`)), (e.clip || e.photo) && act('dl', 'Simpan', () => give(`/api/media/${e.id}/${e.clip ? 'clip' : 'photo'}?dl=1`, `cctv-${e.id}.${e.clip ? 'mp4' : 'jpg'}`))), reason(e), traits(e), e.plate && h('p', null, 'Plat: ' + e.plate + (e.profile?.doubt ? ' (masih ragu)' : '')), e.note && h('p', null, e.note),
    isOfficer() && !['gerakan', 'sistem', 'darurat'].includes(e.kind) && judge(e),
    isOfficer() && e.kind !== 'gerakan' && h('button.main.big', { onclick: () => { d.close(); incident(e.id); } }, icon('shield'), 'Periksa dan tangani'),
    isAdmin() && h('div.row', null, h('button', { onclick: run(async () => { e.starred = e.starred ? 0 : 1; await api('events/' + e.id, 'PATCH', { starred: e.starred }); changed?.(); return e.starred ? 'Disimpan, tidak akan dihapus otomatis' : 'Tanda simpan dilepas'; }) }, icon('star'), 'Simpan selamanya'),
      h('button.bad', { onclick: run(async () => { if (await confirm('Hapus kejadian ini beserta foto dan klipnya?', 'Hapus', true)) { await api('events/' + e.id, 'DELETE'); d.close(); changed?.(e.id); } }) }, 'Hapus')));
}
/** Foto penuh yang bisa dicubit. */
function zoomPhoto(src) { const im = h('img', { src, alt: 'Foto kejadian' }), lens = h('div.lens', null, im), box = h('div.stage', null, lens), d = h('dialog.photo', { onclose: () => d.remove() }, shutter(() => d), box); document.body.append(d); d.showModal(); zoomable(box, lens); }
function events(main) {
  let kind = '', level = '', items = [], busy = false, end = false, q = '';
  const grid = h('div.days'), more = h('button', { onclick: () => load() }, 'Muat lebih banyak'), meant = h('p.dim', { 'aria-live': 'polite', hidden: true });
  const opts = [['Semua', '', ''], ['Perlu perhatian', '', 'penting'], ['Orang', 'orang', ''], ['Kendaraan', 'kendaraan', ''], ['Hewan', 'hewan', ''], ['Barang', 'barang', ''], ['Suara', 'suara', ''], ['Paket', 'paket', ''], ['Pintu', 'pintu', ''], ['Gerakan', 'gerakan', '']];
  const changed = id => { if (typeof id === 'string') items = items.filter(x => x.id !== id); draw(); };
  const chips = h('div.chips', null, opts.map(([t, k, l], i) => h('button', { 'aria-pressed': String(!i), onclick: e => { kind = k; level = l; chips.querySelectorAll('button').forEach(b => b.setAttribute('aria-pressed', b === e.currentTarget)); items = []; end = false; grid.replaceChildren(); load(); } }, t)));
  const draw = () => { grid.replaceChildren(...byDay(items, changed)); if (!items.length) grid.replaceChildren(h('div.empty', null, icon('bell'), q ? 'Tidak ada yang cocok. Coba kata yang lebih sedikit atau waktu yang lebih luas.' : 'Belum ada kejadian di sini')); more.hidden = end; };
  async function load() {
    if (busy) return; busy = true; const key = () => kind + level + '|' + q, want = key(), before = items.at(-1)?.start || 0;
    try { const a = await api(q ? `search?q=${encodeURIComponent(q)}&before=${before}` : `events?limit=40&kind=${kind}&level=${level}&before=${before}`), r = a.items; if (want === key()) { if (!before) { meant.textContent = a.meant ? 'Dicari: ' + a.meant : ''; meant.hidden = !a.meant; } items.push(...r); end = r.length < (q ? 30 : 40); draw(); } } catch (e) { toast(e.message); }
    busy = false; if (want !== key()) load();
  }
  const word = h('input', { type: 'search', placeholder: 'motor merah kemarin sore', maxLength: 120, 'aria-label': 'Cari kejadian dengan kalimat', enterKeyHint: 'search' }), seek = () => { if (q === word.value.trim()) return; q = word.value.trim(); chips.hidden = !!q; items = []; end = false; grid.replaceChildren(); load(); };
  word.oninput = () => { if (!word.value) seek(); };
  const list = h('div.col', null, h('form.find', { onsubmit: e => { e.preventDefault(); seek(); } }, word, voice(t => { word.value = t; seek(); }), h('button.main', { type: 'submit', 'aria-label': 'Cari' }, icon('find'))), meant, chips, grid, more), map = h('div.col', { hidden: true });
  const tab = h('div.seg', { role: 'group', 'aria-label': 'Tampilan' }, [['Daftar', list], ['Peta ramai', map]].map(([t, b], i) => h('button', { 'aria-pressed': String(!i), onclick: e => { tab.querySelectorAll('button').forEach(x => x.setAttribute('aria-pressed', x === e.currentTarget)); list.hidden = b !== list; map.hidden = b !== map; if (b === map && !map.firstChild) heat(map); } }, t)));
  main.append(top('Kejadian')); stale(main); main.append(tab, list, map); load();
  const t = setInterval(async () => { if (document.hidden || busy || q || scrollY > 300 || list.hidden) return; try { const r = (await api(`events?limit=40&kind=${kind}&level=${level}`)).items; const old = new Map(items.map(x => [x.id, x])); if (r.some(x => JSON.stringify(x) !== JSON.stringify(old.get(x.id))) || (r.length && items[0]?.id !== r[0].id)) { const ids = new Set(r.map(x => x.id)); items = [...r, ...items.filter(x => !ids.has(x.id) && x.start < r.at(-1).start)]; draw(); } } catch { } }, 10000); onLeave(() => clearInterval(t));
}

/** Peta ramai: bagian gambar yang paling sering dilewati. */
function heat(box) {
  let days = 7, part = 0, kind = ''; const PARTS = [['Sepanjang hari', 0, 24], ['Pagi, 05 sampai 11', 5, 11], ['Siang, 11 sampai 15', 11, 15], ['Sore, 15 sampai 18', 15, 18], ['Malam, 18 sampai 05', 18, 5]];
  const img = h('img.heat', { alt: 'Peta bagian yang paling sering dilewati' }), say = h('p', { 'aria-live': 'polite' }), hours = h('div.day', { 'aria-hidden': 'true' }), week = h('div.week');
  const seg = h('div.seg', { role: 'group', 'aria-label': 'Rentang' }, [[1, 'Hari ini'], [7, '7 hari'], [30, '30 hari']].map(([n, t]) => h('button', { 'aria-pressed': String(n === days), onclick: e => { days = n; seg.querySelectorAll('button').forEach(b => b.setAttribute('aria-pressed', b === e.currentTarget)); load(); } }, t)));
  const pick = h('select', { 'aria-label': 'Jam', onchange: () => { part = +pick.value; load(); } }, PARTS.map(([t], i) => h('option', { value: i }, t))), who = h('select', { 'aria-label': 'Yang dihitung', onchange: () => { kind = who.value; load(); } }, [['', 'Orang dan kendaraan'], ['orang', 'Orang saja'], ['kendaraan', 'Kendaraan saja']].map(([v, t]) => h('option', { value: v }, t)));
  async function load() {
    const [, a, b] = PARTS[part], q = `days=${days}&start=${a}&end=${b}&kind=${kind}`;
    try {
      const d = await api('heat?' + q); img.src = `/api/heat.jpg?${q}&t=${Date.now()}`; const hi = Math.max(1, ...d.hours), dh = Math.max(1, ...d.days), top = d.hours.indexOf(hi);
      say.textContent = d.total ? `Paling sering dilewati: bagian ${d.place} gambar.` + (top >= 0 ? ` Jam tersibuk ${String(top).padStart(2, '0')}.00.` : '') : 'Belum ada yang tercatat untuk pilihan ini. Peta terisi sendiri saat ada yang lewat di posisi utama kamera.';
      hours.replaceChildren(...d.hours.map((n, k) => h('button', { disabled: true, tabIndex: -1, title: `${n} kejadian` }, n > 0 && h('i', { style: `height:${Math.max(8, n / hi * 100)}%` }), k % 6 === 0 && h('em', null, String(k).padStart(2, '0')))));
      week.replaceChildren(...['Sen', 'Sel', 'Rab', 'Kam', 'Jum', 'Sab', 'Min'].map((t, k) => h('div', null, h('span', null, d.days[k] || ''), h('i', { style: `height:${d.days[k] / dh * 52}px` }), t)));
    } catch (e) { toast(e.message); }
  }
  box.append(h('section.card', null, seg, h('div.row', null, h('span.grow', null, pick), h('span.grow', null, who)), img, h('div', { 'aria-hidden': 'true' }, h('div.scale'), h('div.row.sp', null, h('small', null, 'Jarang'), h('small', null, 'Sering'))), say),
    h('section.card', null, h('h2', null, 'Per jam'), hours), h('section.card', null, h('h2', null, 'Per hari'), week)); load();
}

// ---------------------------------------------------------------- komando
const UR = ['Informasi', 'Rendah', 'Sedang', 'Tinggi', 'Kritis'], urge = n => h('span.ur.u' + n, null, UR[n]);
const ago = t => { const m = Math.round((Date.now() / 1000 - t) / 60); return m < 1 ? 'baru saja' : m < 60 ? m + ' menit lalu' : m < 1440 ? Math.round(m / 60) + ' jam lalu' : jam(t, 1); };
const say = (title, label, go, extra) => { const i = h('textarea', { rows: 3, maxLength: 400 }), d = sheet(h('h2', null, title), extra, h('label.f', null, h('span', null, label), i), h('button.main', { onclick: run(async () => { const m = await go(i.value); d.close(); return m; }) }, 'Simpan')); i.focus(); };
async function panic() {
  if (!await confirm('Jalankan tombol darurat? Sirine menyala dan semua tujuan notifikasi dikabari.', 'Ya, darurat', true)) return;
  const i = await api('emergency', 'POST', {}); refresh(); incident(i.id, i); return 'Darurat dijalankan';
}
async function incident(id, first, changed) {
  let i = first; if (!i) try { i = await api('incidents/' + id); } catch (e) { return toast(e.message); }
  const box = h('div.in'), d = sheet(box), send = (what, value = '') => run(async () => { i = await api('incidents/' + id, 'POST', { do: what, value }); draw(); changed?.(); refresh(); });
  const ask = (what, title, label) => () => say(title, label, async v => { i = await api('incidents/' + id, 'POST', { do: what, value: v }); draw(); changed?.(); });
  function draw() {
    const e = i.event, open = i.status === 'baru' || i.status === 'ditangani';
    box.replaceChildren(h('div.row', null, urge(i.urgency), h('h2', null, i.type_label)),
      ...[e.clip ? h('video', { src: `/api/media/${id}/clip`, controls: true, playsInline: true, muted: true, poster: e.photo ? `/api/media/${id}/photo` : '' }) : e.photo && h('img.big', { src: `/api/media/${id}/photo`, alt: 'Foto kejadian' })].filter(Boolean),
      h('p', null, h('b', null, title(e)), ', ' + jam(i.opened, 1), e.reasons.length > 0 && h('span.dim', { style: 'display:block' }, 'Alasan: ' + e.reasons.join(', '))),
      h('p', null, 'Status: ', h('b', null, i.status_label), i.officer && ', oleh ' + i.officer),
      h('div.row', null, ...(!open ? [h('button', { onclick: send('buka') }, 'Buka lagi')] : i.status === 'baru' ? [h('button.main', { onclick: send('benar') }, 'Benar terjadi'), h('button', { onclick: send('palsu') }, 'Alarm palsu')] : [h('button.main', { onclick: ask('selesai', 'Selesaikan kejadian', 'Apa hasil penanganannya?') }, 'Selesai'), h('button', { onclick: send('palsu') }, 'Alarm palsu')]),
        open && h('button', { onclick: ask('serahkan', 'Tugaskan', 'Nama yang menangani') }, 'Tugaskan'), h('button', { onclick: ask('catatan', 'Tambah catatan', 'Catatan') }, 'Catatan')),
      h('h3', null, 'Langkah penanganan'), h('div.list', null, i.sop.map((s, n) => h('label.c', null, h('span.grow', null, s.text), h('input', { type: 'checkbox', checked: s.done, onchange: send('langkah', String(n)) })))),
      h('h3', null, 'Bukti'), h('p.dim', null, i.locked ? 'Dikunci. Foto dan klip tidak bisa dihapus, dan perubahannya bisa diketahui.' : 'Kunci supaya foto dan klip tidak terhapus dan perubahannya bisa diketahui.'),
      h('div.row', null, i.locked ? [h('button', { onclick: run(async () => (await api(`incidents/${id}/evidence`)).message) }, 'Periksa keutuhan'), isAdmin() && h('button', { onclick: send('lepas') }, 'Lepas kunci')] : h('button', { disabled: !e.photo && !e.clip, onclick: send('kunci') }, 'Kunci bukti'), h('a', { href: `/api/incidents/${id}/file` }, 'Unduh berkas PDF'), h('a', { href: `/api/incidents/${id}/file?kind=zip` }, 'Unduh semua (ZIP)'), e.clip && h('a', { href: `/api/media/${id}/clip?dl=1` }, 'Unduh klip'), e.photo && h('a', { href: `/api/media/${id}/photo?dl=1` }, 'Unduh foto')),
      h('h3', null, 'Riwayat'), h('div.list', null, i.log.slice().reverse().map(([t, w, n]) => h('div', null, h('small', null, `${jam(t, 1)} · ${w}`), h('div', null, n)))));
  }
  draw();
}
function command(main) {
  main.className = 'room'; main.append(h('div.wide', null, top('Komando', 'Kejadian yang menunggu, giliran jaga, dan keadaan sistem.'))); stale(main.firstChild.nextSibling); let days = 7, sig = '';
  const inc = h('div.list'), done = h('div.list'), kpis = h('div.kpis'), duty = h('div', { style: 'display:grid;gap:10px' }), env = h('div.list'), wx = h('div.list'), call = h('div.list'), count = h('p'), head = h('h2', null, 'Perlu ditangani');
  const row = i => h('button.inc', { onclick: () => incident(i.id, i, load) }, i.event.photo ? h('img', { src: `/api/media/${i.id}/photo`, alt: '', loading: 'lazy' }) : h('span.ph', null, icon('shield')), h('span.grow', null, h('b', null, title(i.event)), h('small', null, `${ago(i.opened)} · ${i.status_label}${i.officer ? ' · ' + i.officer : ''}`), i.event.reasons.length > 0 && h('small', null, i.event.reasons.join(', '))), urge(i.urgency));
  const pick = h('div.seg', { role: 'group', 'aria-label': 'Rentang waktu' }, [[1, 'Hari ini'], [7, '7 hari'], [30, '30 hari']].map(([n, t]) => h('button', { 'aria-pressed': String(n === days), onclick: e => { days = n; pick.querySelectorAll('button').forEach(b => b.setAttribute('aria-pressed', b === e.currentTarget)); load(); } }, t)));
  const tell = (k, v, ok) => h('div.row.sp', null, h('span', null, k), h('span', { style: 'display:flex;gap:8px;align-items:center;text-align:right' }, ok != null && h('span.dot' + (ok ? '.ok' : ''), { 'aria-hidden': 'true' }), v));
  async function load() {
    let d; try { d = await api('command?days=' + days); } catch (e) { return toast(e.message); }
    const k = JSON.stringify(d); if (k === sig) return; sig = k;
    head.textContent = d.incidents.length ? `Perlu ditangani (${d.incidents.length})` : 'Perlu ditangani'; inc.replaceChildren(...(d.incidents.length ? d.incidents.map(row) : [h('p.empty', null, 'Tidak ada kejadian yang menunggu')])); done.replaceChildren(...(d.done.length ? d.done.map(row) : [h('p.dim', null, 'Belum ada')]));
    kpis.replaceChildren(...d.kpi.map(x => h('div.kpi', null, h('small', null, x.label), h('b' + (x.value == null ? '.none' : ''), null, x.value == null ? 'Belum ada data' : String(x.value).replace('.', ',') + (x.unit === '%' ? '%' : ' ' + x.unit)), h('small' + (x.ok === false ? '.miss' : ''), null, (x.ok == null ? '' : x.ok ? 'Sesuai sasaran, ' : 'Di luar sasaran, ') + (x.low ? (x.unit === '%' ? 'paling banyak ' : 'paling lama ') : 'minimal ') + x.target + (x.unit === '%' ? '%' : ' ' + x.unit)))));
    const who = h('input', { list: 'nama', maxLength: 40, placeholder: 'Nama', 'aria-label': 'Nama yang berjaga' }); const start = h('button.main', { onclick: run(async () => { const r = await api('duty', 'POST', { on: true, who: who.value }); load(); return r.message; }) }, d.duty ? 'Ganti penjaga' : 'Mulai jaga');
    if (!duty.contains(document.activeElement) || document.activeElement.tagName !== 'INPUT') duty.replaceChildren(h('p', null, d.duty ? [h('b', null, d.duty.who), ` berjaga sejak ${jam(d.duty.start, 1)}`] : 'Belum ada yang berjaga.'), h('datalist', { id: 'nama' }, d.people.map(n => h('option', { value: n }))), h('div.row', null, h('span.grow', null, who), start),
      ...(d.duty ? [h('button', { onclick: () => say('Selesai jaga', 'Catatan untuk penjaga berikutnya', async v => { const r = await api('duty', 'POST', { on: false, note: v }); load(); return r.message; }) }, 'Selesai dan serah terima')] : []), ...(d.shifts.length ? [h('details', null, h('summary', null, 'Serah terima sebelumnya'), h('div.list', null, d.shifts.map(s => h('p', { style: 'white-space:pre-line' }, s.note))))] : []));
    const s = st || {}, e = d.env; env.replaceChildren(tell('Kamera', s.camera?.online ? 'Tersambung' : 'Terputus', !!s.camera?.online), tell('Rekaman', s.recorder?.running ? 'Berjalan' : s.recorder?.wanted ? 'Berhenti' : 'Dimatikan', s.recorder?.wanted ? !!s.recorder?.running : null), tell('Deteksi', s.detector?.ready ? 'Siap' : 'Belum siap', !!s.detector?.ready), tell('Internet', e.net == null ? 'Sedang diperiksa' : e.net ? 'Tersambung' : 'Terputus', e.net), tell('Listrik laptop', e.power == null ? 'Tidak diketahui' : (e.power ? 'Terhubung' : 'Padam') + (e.battery != null ? `, baterai ${e.battery}%` : ''), e.power), tell('Sisa disk', s.disk ? `${koma(s.disk.free)} dari ${koma(s.disk.total)} GB` : '-'));
    const c = Object.entries(d.counts); count.textContent = c.length ? 'Lewat hari ini: ' + c.map(([k, n]) => `${k.toLowerCase()} ${n}`).join(', ') : 'Belum ada orang atau kendaraan yang dihitung hari ini.';
    const w = d.weather; wx.replaceChildren(...(w.now ? [h('div', null, h('b', null, `${w.now.text}, ${String(w.now.temp).replace('.', ',')}°C`), h('small', { style: 'display:block' }, `${w.place}. Hari ini peluang hujan ${w.today.chance}%, sekitar ${w.today.rain} mm, angin sampai ${w.today.gust} km/jam`)), ...(w.quakes.length ? w.quakes.slice(0, 3).map(q => h('div', null, `Gempa M${q.mag}, ${q.km} km`, h('small', { style: 'display:block' }, `${jam(q.at, 1)}. ${q.area}`))) : [h('div', null, 'Tidak ada gempa terbaru di sekitar rumah')]), h('small', null, 'Sumber: Open-Meteo dan BMKG')] : [h('p', null, w.place || d.city ? 'Data cuaca sedang diambil.' : 'Kota rumah belum diisi.'), isAdmin() && !d.city && city()]).filter(Boolean), ...(w.error ? [h('small', null, 'Kendala: ' + w.error)] : []));
    call.replaceChildren(...d.contacts.map(c => h('div.row.sp', null, h('span', null, c.name), h('a.tel', { href: 'tel:' + c.number }, c.number))));
  }
  const city = () => { const i = h('input', { placeholder: 'Contoh: Bandung', maxLength: 60, 'aria-label': 'Kota rumah' }); return h('div.row', null, h('span.grow', null, i), h('button', { onclick: run(async () => { await api('settings', 'POST', { city: i.value }); setTimeout(load, 4000); return 'Tersimpan, cuaca sedang diambil'; }) }, 'Simpan')); };
  const col = (...k) => h('div.col', null, k);
  main.append(col(h('section.card', null, h('div.row.sp', null, head, h('button.alarm', { onclick: run(panic) }, icon('siren'), 'Darurat')), inc, h('details', null, h('summary', null, 'Sudah ditutup'), done)),
    h('section.card', null, h('h2', null, 'Angka kinerja'), pick, kpis, isAdmin() && h('div.row', null, [['mingguan', 'PDF 7 hari'], ['bulanan', 'PDF 30 hari']].map(([p, t]) => h('button', { onclick: run(async () => { toast('Sedang dibuat...'); save(await api('report/' + p, 'POST'), `laporan-${p}.pdf`); }) }, t))))),
    col(h('section.card', null, h('h2', null, 'Kondisi sistem'), env, count), h('section.card', null, h('h2', null, 'Giliran jaga'), duty), h('section.card', null, h('h2', null, 'Cuaca dan gempa'), wx), h('section.card', null, h('h2', null, 'Kontak darurat'), call)));
  load(); const t = setInterval(() => document.hidden || load(), 8000); onLeave(() => clearInterval(t));
}

// ---------------------------------------------------------------- rekaman
const gb = n => (n / 1e9).toLocaleString('id-ID', { maximumFractionDigits: 1 }) + ' GB';
const gudang = g => !g.on ? 'Google Drive: belum diatur, rekaman masih di laptop' : `Google Drive: ${g.error ? 'bermasalah, ' + g.error : 'tersambung'}${g.waiting ? `, ${g.waiting} file (${gb(g.waiting_bytes)}) menunggu dikirim` : ', semua sudah terkirim'}`;
function driveCard() {
  const fill = h('i'), bar = h('div.meter', { role: 'img' }, fill), text = h('p', null, 'Memeriksa...'), more = h('p.dim'), box = h('section.card', null, h('h2', null, 'Google Drive'), bar, text, more);
  watch(s => {
    const g = s.backup?.gdrive; if (!g) return; const pct = g.limit ? Math.min(100, g.used / g.limit * 100) : 0;
    bar.hidden = !g.on || !g.limit; fill.style.width = pct + '%'; bar.classList.toggle('full', pct > 90); bar.setAttribute('aria-label', `Terpakai ${Math.round(pct)}%`);
    text.textContent = gudang(g).replace('Google Drive: ', '').replace(/^./, c => c.toUpperCase());
    more.textContent = [g.on && g.limit && `Sisa ${gb(g.free)} dari ${gb(g.limit)}`, g.on && g.days >= 1 && `rekaman muat sekitar ${Math.round(g.days)} hari`].filter(Boolean).join(', ');
  });
  return box;
}
function rec(main) {
  const video = h('video', { controls: true, playsInline: true, style: 'width:100%;background:#000;border-radius:14px;aspect-ratio:16/9' }), day = h('select', { 'aria-label': 'Tanggal', onchange: () => load(day.value) });
  const tl = h('div.scrub', { role: 'slider', tabIndex: 0, 'aria-label': 'Garis waktu', 'aria-valuemin': 0, 'aria-valuemax': 86400 }), dl = h('div.row'), list = h('div.jump'), cur = h('s', { hidden: true });
  const pic = h('span.ph'), clock = h('b', null, '--.--'), tell = h('small', { 'aria-live': 'polite' }, 'Geser garisnya untuk memilih jam'), peek = h('div.peek', null, pic, h('div', null, clock, tell));
  let data = null, spans = [], idx = -1, wide = 24, left = 0, drag = false, here = 0, want = jump, shown = ''; jump = 0;
  const pct = t => (t - data.start - left) / (wide * 36), hm = t => new Date(t * 1000).toLocaleTimeString('id-ID', wide > 1 ? { hour: '2-digit', minute: '2-digit' } : { hour: '2-digit', minute: '2-digit', second: '2-digit' });
  const far = (r, t) => t < r.start ? r.start - t : Math.max(0, t - r.start - r.seconds), edge = v => Math.max(0, Math.min(86400 - wide * 3600, v));
  function play(t) {
    const i = data.items.reduce((b, r, n) => b < 0 || far(r, t) < far(data.items[b], t) ? n : b, -1); if (i < 0 || far(data.items[i], t) > 900) { tell.textContent = 'Tidak ada rekaman pada jam itu'; return; }
    const r = data.items[i]; t = Math.min(t, r.start + Math.max(0, r.seconds - 1)); const off = Math.max(0, t - r.start), start = () => { video.currentTime = off; video.play().catch(() => { }); }; here = t; mark();
    if (i !== idx) { idx = i; tell.textContent = 'Membuka rekaman...'; video.onerror = () => { tell.textContent = 'Rekaman ini belum bisa dibuka. Kalau sudah di Google Drive, periksa internet di rumah.'; }; video.src = '/api/recordings/' + r.name; video.onloadedmetadata = start; dl.replaceChildren(h('a', { href: `/api/recordings/${r.name}?dl=1` }, `Unduh bagian ini (${(r.bytes / 1e6).toFixed(0)} MB)`), h('small', null, r.drive ? 'Tersimpan di Google Drive' : 'Masih di laptop, menunggu dikirim')); } else start();
  }
  /** Penanda, jam, dan kejadian terdekat dari titik yang sedang dipilih. */
  function mark() {
    const p = pct(here); cur.hidden = !here || p < 0 || p > 100; cur.style.left = p + '%'; if (!here) return; clock.textContent = new Date(here * 1000).toLocaleTimeString('id-ID'); tl.setAttribute('aria-valuenow', Math.round(here - data.start)); tl.setAttribute('aria-valuetext', jam(here));
    const near = data.events.filter(e => e.kind !== 'sistem').reduce((b, e) => !b || Math.abs(e.start - here) < Math.abs(b.start - here) ? e : b, null), ok = near && Math.abs(near.start - here) < Math.max(45, wide * 30), id = ok ? near.id : '';
    if (drag || video.readyState > 1) tell.textContent = ok ? `${near.who || near.label}, ${hm(near.start)}` : drag ? 'Lepas untuk memutar' : 'Memutar rekaman';
    if (id !== shown) { shown = id; peek.firstChild.replaceWith(ok && near.photo ? h('img', { src: `/api/media/${id}/photo`, alt: '' }) : h('span.ph')); }
  }
  function draw() {
    const step = wide === 24 ? 3 : wide === 6 ? 1 : 1 / 6, marks = []; for (let x = Math.ceil(left / 3600 / step) * step; x <= left / 3600 + wide + .001; x += step) { const p = (x * 3600 - left) / (wide * 36); if (p > 3 && p < 97) marks.push(h('em', { style: `left:${p}%` }, String(Math.floor(x + .001)).padStart(2, '0') + (wide === 24 ? '' : '.' + String(Math.round(x % 1 * 60) % 60).padStart(2, '0')))); }
    const seen = (t, d = 0) => pct(t + d) >= 0 && pct(t) <= 100;
    tl.replaceChildren(...spans.filter(([a, z]) => seen(a, z - a)).map(([a, z]) => h('i', { style: `left:${pct(a)}%;width:max(1px,${(z - a) / (wide * 36)}%)` })), ...data.events.filter(e => e.kind !== 'sistem' && seen(e.start)).map(e => h('u.' + e.level, { style: `left:${pct(e.start)}%` })), ...marks, cur); mark();
  }
  const at = e => { const b = tl.getBoundingClientRect(); return data.start + left + Math.max(0, Math.min(1, (e.clientX - b.left) / b.width)) * wide * 3600; };
  tl.onpointerdown = e => { if (!data || e.button) return; drag = true; tl.setPointerCapture(e.pointerId); video.pause(); here = at(e); mark(); };
  tl.onpointermove = e => { if (drag) { here = at(e); mark(); } };
  tl.onpointerup = e => { if (!drag) return; here = at(e); drag = false; play(here); };
  tl.onpointercancel = () => { drag = false; mark(); };
  tl.onkeydown = e => { const d = { ArrowLeft: -60, ArrowRight: 60, PageUp: -3600, PageDown: 3600 }[e.key]; if (d && data && here) { e.preventDefault(); play(here + d); } };
  const zoom = h('div.seg', { role: 'group', 'aria-label': 'Lebar garis waktu' }, [[24, '24 jam'], [6, '6 jam'], [1, '1 jam']].map(([n, t]) => h('button', { 'aria-pressed': String(n === wide), onclick: () => look(n) }, t)));
  const look = (n, mid = here || (data.items.at(-1)?.start ?? data.start + 43200)) => { if (!data) return; wide = n; left = edge(mid - data.start - n * 1800); zoom.querySelectorAll('button').forEach((b, i) => b.setAttribute('aria-pressed', [24, 6, 1][i] === n)); pan.hidden = n === 24; draw(); };
  const slide = d => { left = edge(left + d * wide * 1800); draw(); }, pan = h('div.row.sp', { hidden: true }, h('button', { onclick: () => slide(-1) }, icon('left'), 'Lebih awal'), h('button', { onclick: () => slide(1) }, 'Lebih akhir', icon('right')));
  video.ontimeupdate = () => { const r = data?.items[idx]; if (!r || drag || video.seeking || video.readyState < 2) return; here = r.start + video.currentTime; if (wide < 24 && (pct(here) > 100 || pct(here) < 0) && !video.paused) { left = edge(here - data.start - wide * 360); draw(); } else mark(); };
  video.onended = () => { const n = data.items[idx + 1]; if (n) play(n.start); };
  async function load(d = '') {
    try {
      const r = await api('recordings?day=' + d); data = r; idx = -1; here = 0; spans = r.items.reduce((l, x) => { const p = l.at(-1); if (p && x.start - p[1] < 20) p[1] = Math.max(p[1], x.start + x.seconds); else l.push([x.start, x.start + x.seconds]); return l; }, []); day.replaceChildren(...(r.days.length ? r.days : [r.day]).map(x => h('option', { value: x, selected: x === r.day }, new Date(x + 'T12:00').toLocaleDateString('id-ID', { weekday: 'long', day: 'numeric', month: 'long' }))));
      clock.textContent = '--.--'; draw();
      list.replaceChildren(...r.events.filter(e => e.level !== 'normal' || e.kind === 'orang').slice(0, 24).map(e => h('button.inc', { onclick: () => { play(e.start - 4); scrollTo({ top: 0, behavior: 'smooth' }); } }, e.photo ? h('img', { src: `/api/media/${e.id}/photo`, alt: '', loading: 'lazy' }) : h('span.ph', null, icon('film')), h('span.grow', null, h('b', null, e.who || e.label), h('small', null, jam(e.start))), LV[e.level] && h('span.lv.' + e.level, null, LV[e.level]))));
      if (!list.firstChild) list.replaceChildren(h('p.dim', null, 'Belum ada kejadian di hari ini.'));
      tell.textContent = r.items.length ? 'Geser garisnya untuk memilih jam' : 'Belum ada rekaman yang selesai. Rekaman muncul beberapa menit setelah kamera menyala.';
      if (want) { const t = want; want = 0; if (t >= r.start && t < r.start + 86400) { look(6, t + 1800); play(t); } }
    } catch (e) { toast(e.message); }
  }
  main.append(top('Rekaman', 'Geser garis waktu untuk memutar jam tertentu.')); stale(main); main.append(h('section.card', null, day, video, peek, tl, zoom, pan, dl), h('section.card', null, h('h2', null, 'Lompat ke kejadian'), list), driveCard(), isAdmin() && h('section.card', null, h('h2', null, 'Timelapse hari ini'), h('p.dim', null, 'Seluruh hari dalam sekitar satu menit.'), h('button', { onclick: run(async () => { toast('Sedang dibuat, sekitar satu menit...'); save(await api('flash', 'POST'), 'timelapse-cctv.mp4'); }) }, 'Buat dan unduh')));
  load(want ? new Date(want * 1000).toLocaleDateString('sv-SE') : ''); onLeave(() => { video.onerror = null; video.pause(); video.removeAttribute('src'); video.load(); });
}

// ---------------------------------------------------------------- atur
const fold = (t, fill, ic = 'cog', sub) => { const b = h('div.body'); let done = false; return h('details.card.fold', { ontoggle: e => { if (e.target !== e.currentTarget) return; if (e.target.open) lapor('bagian', t); if (e.target.open && !done) { done = true; fill(b); } } }, h('summary', null, h('span.pill', null, icon(ic)), h('span.grow', null, t, sub && h('small', null, sub))), b); };
const LOOKS = { Notifikasi: ['bell', 'Telegram, WhatsApp, Discord, jam kirim'], Deteksi: ['eye', 'Apa yang dikenali dan seberapa peka'], Rekaman: ['rec', 'Rekaman 24 jam dan lama simpannya'], Kamera: ['cam', 'Alamat, nama, dan gambar kamera'], Siaga: ['siren', 'Jam siaga dan sirine'], 'Asisten AI': ['chat', 'Layanan AI yang menjawab pertanyaan'], 'Pusat komando': ['shield', 'Sasaran kerja, kota, nomor darurat'], 'Gerak kamera': ['turn', 'Mengikuti orang dan putaran'], 'Akses luar rumah': ['wifi', 'Membuka CCTV dari luar rumah'], Cadangan: ['save', 'Salinan ke tempat lain'], 'Google Drive': ['drive', 'Tempat semua rekaman disimpan'], Pembaruan: ['dl', 'Kapan versi baru dipasang'] };
async function set(main) {
  main.append(top('Atur CCTV', 'Berlaku untuk rumah dan semua HP yang tersambung.')); stale(main);
  if (!isAdmin()) return main.append(h('p', null, 'Hanya admin yang bisa mengubah pengaturan.'));
  let s; try { s = await api('settings'); } catch (e) { return main.append(h('div.empty', null, icon('off'), h('p', null, 'Pengaturan hanya bisa dibuka saat laptop terjangkau.'))); }
  const groups = {}; s.fields.forEach(f => (groups[f.group] ??= []).push(f)); const head = t => h('h2.date', null, t);
  main.append(head('Kamera'), fold('Sambungan kamera', b => b.append(h('button.main', { onclick: wizard }, 'Cari atau ganti kamera'), h('button', { onclick: run(async () => (await api('camera/hunt', 'POST')).message) }, 'Sambungkan ulang')), 'cam', 'Cari kamera di Wi-Fi atau sambungkan ulang'), fold('Zona di gambar', b => zones(b, s.zones), 'zone', 'Zona bahaya, garis hitung, pintu, privasi'), fold('Ukur tinggi orang', tall, 'ruler', 'Supaya perkiraan tinggi lebih tepat'),
    head('Orang dan akses'), fold('Wajah dan plat dikenal', people, 'people', 'Yang dikenal tidak memicu sirine'), fold('HP dan akun', users, 'phone', 'Tambah HP keluarga, cabut perangkat'),
    head('Cara kerja'), ...Object.entries(groups).map(([g, fs]) => fold(g, b => form(b, fs, g), ...(LOOKS[g] || ['cog']))), head('Laptop'), fold('Sistem', system, 'shield', 'Periksa diri, pembaruan, mulai ulang'));
}
function form(box, fields, group) {
  const get = {}, f = h('form', { style: 'display:grid;gap:14px', onsubmit: async e => { e.preventDefault(); const d = {}; for (const [k, g] of Object.entries(get)) { const v = g(); if (v !== undefined) d[k] = v; } b.disabled = true; try { const r = await api('settings', 'POST', d); toast(r.changed.length ? (r.restart ? 'Tersimpan. Mulai ulang aplikasi di bagian Sistem agar berlaku.' : 'Tersimpan') : 'Tidak ada yang berubah'); refresh(); } catch (x) { toast(x.message); } b.disabled = false; } }), b = h('button.main', { type: 'submit' }, 'Simpan');
  for (const x of fields) {
    if (x.kind === 'bool') { const i = h('input', { type: 'checkbox', checked: x.value }); get[x.key] = () => i.checked; f.append(h('label.c', null, h('span', null, x.label, x.help && h('small', { style: 'display:block' }, x.help)), i)); continue; }
    let i, extra = '';
    if (x.kind === 'choice') { i = h('select', null, x.choices.map(([v, t]) => h('option', { value: v, selected: v === x.value }, t))); get[x.key] = () => i.value; }
    else if (x.kind === 'secret') { let wipe = false; i = h('input', { type: 'password', autocomplete: 'new-password', placeholder: x.is_set ? 'Sudah diisi, kosongkan bila tidak diubah' : 'Belum diisi' }); get[x.key] = () => wipe ? '' : i.value || undefined; if (x.is_set) extra = h('button.plain', { type: 'button', onclick: e => { wipe = !wipe; i.disabled = wipe; e.currentTarget.textContent = wipe ? 'Batal hapus' : 'Hapus isi'; } }, 'Hapus isi'); }
    else { i = h('input', { type: x.kind === 'time' ? 'time' : x.kind === 'text' ? 'text' : 'number', value: x.value, step: x.kind === 'float' ? 'any' : 1, ...(x.min != null ? { min: x.min, max: x.max } : {}) }); get[x.key] = () => i.value; }
    f.append(h('label.f', null, h('span', null, x.label), i, x.help && h('small', null, x.help), x.hint && h('small', null, 'Sekarang: ' + x.hint)), extra);
  }
  f.append(b); box.append(f); if (group === 'Notifikasi') box.append(h('button', { onclick: run(async () => (await api('test/notify', 'POST')).message) }, 'Kirim pesan percobaan'));
}
function wizard() {
  const list = h('div.row'), ip = h('input', { inputMode: 'decimal', placeholder: '192.168.1.3' }), pw = h('input', { autocapitalize: 'characters', autocomplete: 'off', placeholder: 'ABCDEF' }), us = h('input', { value: 'admin', autocapitalize: 'none' });
  const d = sheet(h('h2', null, 'Sambungkan kamera'), h('p', null, 'Kamera harus memakai Wi-Fi yang sama dengan laptop.'), h('button', { onclick: run(async () => { const r = (await api('camera/scan', 'POST')).hosts; list.replaceChildren(...r.map(x => h('button', { onclick: () => { ip.value = x; } }, x))); return r.length ? 'Pilih alamat yang muncul' : 'Tidak ada kamera yang terlihat di Wi-Fi'; }) }, 'Cari kamera di Wi-Fi'), list,
    h('label.f', null, h('span', null, 'Alamat kamera'), ip), h('label.f', null, h('span', null, 'Kode verifikasi'), pw, h('small', null, 'Enam huruf besar pada stiker di badan kamera EZVIZ.')), h('label.f', null, h('span', null, 'Nama pengguna'), us),
    h('button.main', { onclick: run(async () => { const r = await api('camera/connect', 'POST', { host: ip.value.trim(), password: pw.value.trim(), user: us.value.trim() }); d.close(); refresh(); return r.message; }) }, 'Sambungkan'));
}
function zones(box, list) {
  let zs = structuredClone(list), draft = [], type = 'bahaya';
  const NS = 'http://www.w3.org/2000/svg', svg = document.createElementNS(NS, 'svg'), img = h('img', { src: '/api/live.jpg?' + Date.now(), alt: 'Gambar kamera' }); svg.setAttribute('viewBox', '0 0 1000 1000'); svg.setAttribute('preserveAspectRatio', 'none');
  const line = pts => { const g = document.createElementNS(NS, 'g'), [a, b] = pts.map(([x, y]) => [x * 1000, y * 1000]), mx = (a[0] + b[0]) / 2, my = (a[1] + b[1]) / 2, k = 16 / 9, dx = (b[0] - a[0]) * k, dy = b[1] - a[1], n = Math.hypot(dx, dy) || 1, tip = [mx - dy / n * 90 / k, my + dx / n * 90]; for (const [u, v, w] of [[a, b, 5], [[mx, my], tip, 3]]) { const l = document.createElementNS(NS, 'line'); l.setAttribute('x1', u[0]); l.setAttribute('y1', u[1]); l.setAttribute('x2', v[0]); l.setAttribute('y2', v[1]); l.setAttribute('stroke', '#ffd24a'); l.setAttribute('stroke-width', w); l.setAttribute('vector-effect', 'non-scaling-stroke'); g.append(l); } const c = document.createElementNS(NS, 'ellipse'); c.setAttribute('cx', tip[0]); c.setAttribute('cy', tip[1]); c.setAttribute('rx', 9); c.setAttribute('ry', 16); c.setAttribute('fill', '#ffd24a'); g.append(c); return g; };
  const poly = (pts, t, open) => { const p = document.createElementNS(NS, open ? 'polyline' : 'polygon'); p.setAttribute('points', pts.map(([x, y]) => `${x * 1000},${y * 1000}`).join(' ')); p.setAttribute('fill', open ? 'none' : t === 'bahaya' ? '#e5393555' : '#0009'); p.setAttribute('stroke', t === 'bahaya' ? '#ff6b61' : '#ddd'); p.setAttribute('stroke-width', '3'); p.setAttribute('vector-effect', 'non-scaling-stroke'); return p; };
  const LINE = t => t === 'garis' || t === 'searah';
  const names = h('div.list'), draw = () => { svg.replaceChildren(...zs.map(z => LINE(z.type) ? line(z.points) : poly(z.points, z.type)), ...(draft.length ? [poly(draft.length > 1 ? draft : [draft[0], [draft[0][0] + .006, draft[0][1]]], type, true)] : [])); names.replaceChildren(...zs.map((z, i) => h('div.row.sp', null, h('span.grow', null, `${i + 1}. ${{ bahaya: 'Zona bahaya', garis: 'Garis hitung', searah: 'Garis satu arah', parkir: 'Dilarang parkir', samar: 'Ditutup demi privasi', pintu: 'Pintu atau pagar' }[z.type] || 'Diabaikan'}`), LINE(z.type) && h('button', { onclick: () => { z.points.reverse(); draw(); } }, 'Balik arah'), z.type === 'pintu' && h('input', { value: z.name || '', placeholder: 'Nama, contoh: Pagar depan', maxLength: 40, 'aria-label': 'Nama pintu', oninput: e => { z.name = e.target.value; } }), h('button.bad', { onclick: () => { zs.splice(i, 1); draw(); } }, 'Hapus')))); };
  svg.addEventListener('click', e => { const b = svg.getBoundingClientRect(); draft.push([(e.clientX - b.left) / b.width, (e.clientY - b.top) / b.height]); if (LINE(type) && draft.length === 2) { zs.push({ type, points: draft }); draft = []; } draw(); });
  const sel = h('select', { onchange: () => { type = sel.value; draft = []; draw(); } }, h('option', { value: 'bahaya' }, 'Zona bahaya: siapa pun yang masuk langsung dilaporkan'), h('option', { value: 'abaikan' }, 'Abaikan: gerakan di sini tidak dilihat'), h('option', { value: 'garis' }, 'Garis hitung: orang masuk dan keluar'), h('option', { value: 'searah' }, 'Garis satu arah: lapor yang melawan arah'), h('option', { value: 'parkir' }, 'Dilarang parkir: lapor kendaraan yang berhenti lama'), h('option', { value: 'pintu' }, 'Pintu atau pagar: lapor bila lama terbuka'), h('option', { value: 'samar' }, 'Tutup demi privasi, misalnya jendela tetangga'));
  const gates = h('div.list'), gate = async () => { try { const r = await api('doors'); gates.replaceChildren(...(r.items.length ? [h('h3', null, 'Keadaan pintu'), h('small', null, `Simpan dulu keadaan tertutupnya. Diingatkan bila terbuka lebih dari ${r.minutes} menit.`), ...r.items.map(x => h('div.row.sp', null, h('span.grow', null, h('b', null, x.name), h('small', { style: 'display:block' }, !x.shut ? 'Belum disimpan' : x.open == null ? 'Sedang diperiksa' : x.open ? 'Terbuka' : 'Tertutup')), ...[['tutup', 'Sekarang tertutup'], ['buka', 'Sekarang terbuka']].map(([k, t]) => h('button', { onclick: run(async () => { const m = (await api('doors/' + x.n, 'POST', { state: k })).message; gate(); return m; }) }, t))))] : [])); } catch { } }; gate();
  box.append(h('p', null, 'Ketuk gambar di beberapa titik untuk mengelilingi area, lalu tekan Tutup area. Untuk garis cukup dua titik; tanda bulat menunjukkan arah yang benar. Area privasi ditutup di siaran aplikasi, foto, dan klip; rekaman 24 jam di laptop tetap utuh.'), sel, h('div.zone', null, img, svg), h('div.row', null, h('button', { onclick: () => { if (LINE(type)) return toast('Ketuk dua titik di gambar'); if (draft.length < 3) return toast('Minimal tiga titik'); zs.push({ type, points: draft }); draft = []; draw(); } }, 'Tutup area'), h('button', { onclick: () => { draft.pop(); draw(); } }, 'Mundur satu titik')), names, h('button.main', { onclick: run(async () => { await api('settings', 'POST', { zones: zs }); gate(); return 'Zona tersimpan'; }) }, 'Simpan zona'), gates); draw();
}
async function tall(box) {
  const cm = h('input', { type: 'number', inputMode: 'numeric', min: 100, max: 220, placeholder: '170' }), note = h('p', { 'aria-live': 'polite' }), when = h('p.dim');
  const known = async () => { try { const r = await api('measure'); when.textContent = r.when ? `Terakhir diukur ${jam(r.when, 1)}, kamera setinggi sekitar ${(r.cam / 100).toFixed(1).replace('.', ',')} meter.` : 'Belum pernah diukur, jadi tinggi orang belum ditampilkan.'; } catch { } }; known();
  box.append(when, h('ol', null, h('li', null, 'Arahkan kamera ke posisi utama.'), h('li', null, 'Minta satu orang berdiri tegak di tempat pertama. Kepala sampai kaki harus terlihat.'), h('li', null, 'Isi tingginya, lalu tekan Ambil.'), h('li', null, 'Ia pindah beberapa langkah lebih dekat atau lebih jauh, lalu tekan Ambil lagi.')), h('label.f', null, h('span', null, 'Tinggi orang itu (cm)'), cm), h('button.main', { onclick: run(async () => { if (!cm.value) throw new Error('Isi tingginya dulu'); note.textContent = 'Mengukur, jangan bergerak...'; try { const r = await api('measure', 'POST', { cm: cm.value }); note.textContent = r.message; known(); } catch (e) { note.textContent = ''; throw e; } }) }, 'Ambil'), note, h('small', null, 'Perlu diulang kalau kamera dipindah. Hasilnya perkiraan, biasanya meleset beberapa sentimeter.'));
}
async function people(box) {
  const draw = async () => {
    const r = await api('people'), name = h('input', { placeholder: 'Nama', maxLength: 40 }), file = h('input', { type: 'file', accept: 'image/*' });
    box.replaceChildren(h('p', null, 'Orang yang dikenal tidak memicu sirine saat siaga.'), h('div.list', null, r.faces.map(f => h('div.row.sp', null, h('img', { src: `/api/faces/${f.id}.jpg`, alt: '', width: 48, height: 48, style: 'object-fit:cover;border-radius:10px' }), h('span.grow', null, f.name), h('button.bad', { onclick: run(async () => { if (await confirm(`Hapus wajah ${f.name}?`, 'Hapus', true)) { await api('faces/' + f.id, 'DELETE'); draw(); } }) }, 'Hapus')))),
      h('label.f', null, h('span', null, 'Nama'), name), h('label.f', null, h('span', null, 'Foto wajah dari depan'), file, h('small', null, 'Kosongkan untuk memakai gambar kamera saat ini.')), h('button.main', { onclick: run(async () => { if (!name.value.trim()) throw new Error('Isi nama dulu'); const blob = file.files[0] ? await shrink(file.files[0]) : null; const x = await api('faces?name=' + encodeURIComponent(name.value), 'POST', blob, true); draw(); return x.message; }) }, 'Tambah wajah'),
      h('h3', null, 'Plat yang pernah terlihat'), r.plates.length ? h('div.list', null, r.plates.map(p => { const o = h('input', { value: p.owner, placeholder: 'Milik siapa', 'aria-label': 'Pemilik ' + p.plate }); return h('div.row', null, h('b', null, p.plate), h('small', null, `${p.seen} kali, terakhir ${jam(p.last, 1)}`), h('span.grow', null, o), h('button', { onclick: run(async () => { await api('plates/' + encodeURIComponent(p.plate), 'POST', { owner: o.value }); return 'Tersimpan'; }) }, 'Simpan')); })) : h('p.dim', null, 'Belum ada.'));
  }; try { await draw(); } catch (e) { box.append(e.message); }
}
async function shrink(f) { try { const b = await createImageBitmap(f), k = Math.min(1, 1600 / Math.max(b.width, b.height)), c = h('canvas', { width: b.width * k, height: b.height * k }); c.getContext('2d').drawImage(b, 0, 0, c.width, c.height); return await new Promise(r => c.toBlob(r, 'image/jpeg', .9)); } catch { return f; } }
async function users(box) {
  const draw = async () => {
    const r = await api('users'), n = h('input', { autocapitalize: 'none' }), p = h('input', { type: 'password', autocomplete: 'new-password' }), role = h('select', null, h('option', { value: 'penonton' }, 'Penonton: hanya melihat'), h('option', { value: 'petugas' }, 'Petugas: memeriksa dan menangani kejadian'), h('option', { value: 'admin' }, 'Admin: bisa mengatur semua')), qr = h('div.qr'), irole = role.cloneNode(true);
    box.replaceChildren(h('h3', null, 'Hubungkan HP lain'), irole, h('button.main', { onclick: run(async () => { const x = await api('invite', 'POST', { role: irole.value }); qr.replaceChildren(...x.links.flatMap(l => { const s = h('div'); s.innerHTML = l.qr; return [h('h3', null, l.label), s, h('a', { href: l.url, onclick: e => { e.preventDefault(); navigator.clipboard?.writeText(l.url).then(() => toast('Tautan disalin')); } }, 'Salin tautan')]; }), h('small', null, 'Berlaku 10 menit untuk satu HP.')); }) }, 'Buat kode QR'), qr,
      h('h3', null, 'Perangkat yang masuk'), h('div.list', null, r.devices.map(d => h('div.row.sp', null, h('span.grow', null, h('b', null, d.name, d.me ? ' (HP ini)' : ''), h('small', { style: 'display:block' }, `${d.role}, ${(d.device.match(/Android[^;)]*|iPhone|iPad|Windows|Mac OS X|Linux/) || ['perangkat'])[0]}, aktif ${jam(d.seen, 1)}`)), !d.me && h('button.bad', { onclick: run(async () => { await api('devices/' + d.id, 'DELETE'); draw(); return 'Perangkat dicabut'; }) }, 'Cabut')))),
      h('h3', null, 'Akun dengan password'), h('div.list', null, r.users.map(u => h('div.row.sp', null, h('span.grow', null, `${u.name} (${u.role})`, h('small', { style: 'display:block' }, u.two ? 'Verifikasi dua langkah aktif' : 'Hanya password')), h('button', { onclick: run(() => twoStep(u, draw)) }, u.two ? 'Matikan 2 langkah' : '2 langkah'), h('button.bad', { onclick: run(async () => { if (await confirm(`Hapus akun ${u.name}?`, 'Hapus', true)) { await api('users/' + encodeURIComponent(u.name), 'DELETE'); draw(); } }) }, 'Hapus')))), h('label.f', null, h('span', null, 'Nama pengguna'), n), h('label.f', null, h('span', null, 'Password, minimal 8 huruf'), p), role, h('button', { onclick: run(async () => { await api('users', 'POST', { name: n.value, password: p.value, role: role.value }); draw(); return 'Akun tersimpan'; }) }, 'Tambah akun atau ganti password'),
      h('details', null, h('summary', null, 'Riwayat tindakan'), h('div.list', null, r.audit.map(a => h('div', null, h('small', null, `${jam(a.at, 1)} ${a.who}: ${a.action} ${a.detail}`))))));
  }; try { await draw(); } catch (e) { box.append(e.message); }
}
async function twoStep(u, done) {
  const path = `users/${encodeURIComponent(u.name)}/2fa`;
  if (u.two) { if (!await confirm(`Matikan verifikasi dua langkah untuk ${u.name}?`, 'Matikan', true)) return; await api(path, 'POST', { off: true }); done(); return 'Dimatikan'; }
  const r = await api(path, 'POST', {}), q = h('div.qr'), c = h('input', { inputMode: 'numeric', autocomplete: 'one-time-code', maxLength: 7 }); q.innerHTML = r.qr;
  const d = sheet(h('h2', null, 'Verifikasi dua langkah'), h('p', null, 'Pindai dengan Google Authenticator atau aplikasi sejenis, lalu ketik kode 6 angkanya.'), q, h('small', { style: 'overflow-wrap:anywhere' }, 'Tanpa kamera, ketik kunci ini: ' + r.secret), h('label.f', null, h('span', null, 'Kode 6 angka'), c), h('button.main', { onclick: run(async () => { await api(path, 'POST', { code: c.value }); d.close(); done(); return 'Verifikasi dua langkah aktif'; }) }, 'Aktifkan'), h('small', null, 'Berlaku untuk masuk dengan password. HP yang sudah masuk, kode QR laptop, dan tautan Telegram tetap bisa dipakai bila HP autentikator hilang.'));
}
function checkBox() {
  const list = h('div.list'), head = h('p.dim'), fixed = h('div.list');
  const show = r => { if (!r) return head.textContent = 'Belum pernah diperiksa. Dijalankan sendiri tiap hari, atau tekan tombol di bawah.'; head.textContent = `Terakhir ${jam(r.at, 1)}: ` + (r.bad ? `${r.bad} bagian bermasalah` : 'semua sehat'); list.replaceChildren(...r.rows.map(x => h('div.row.sp', null, h('span', { style: 'display:flex;gap:8px;align-items:center' }, h('span.dot' + (x.ok ? '.ok' : ''), { 'aria-hidden': 'true', style: x.ok === null ? 'opacity:.35' : '' }), x.name), h('span.dim', { style: 'text-align:right;overflow-wrap:anywhere' }, (x.ok === false ? 'Bermasalah: ' : '') + x.text)))); };
  api('check').then(d => { show(d.last); if (d.repair.last.length) fixed.replaceChildren(h('h3', null, 'Dipulihkan sendiri'), ...d.repair.last.map(x => h('div', null, `${x.part}, ${x.minutes} menit`, h('small', { style: 'display:block' }, `${jam(x.at, 1)}. ${x.why}`)))); }).catch(() => { });
  return h('div', { style: 'display:grid;gap:10px' }, h('h3', null, 'Periksa diri'), head, list, fixed, h('button', { onclick: run(async () => { toast('Semua bagian sedang dicoba, sampai satu menit'); const r = await api('check', 'POST'); show(r); return r.bad ? `${r.bad} bagian bermasalah` : 'Semua sehat'; }) }, 'Periksa sekarang'));
}
function system(box) {
  let boot = null; const info = h('div.list'), auto = h('div.box', { hidden: true }, h('p', null, 'CCTV menyala saat Windows login. Supaya menyala juga sebelum login, misalnya sesudah mati listrik, Windows butuh satu klik Ya dengan mouse di laptop server.'), h('button', { onclick: run(async () => (await api('autostart', 'POST', {})).message) }, 'Tampilkan tombol Ya di laptop server')); watch(s => { boot = s.autostart ?? null; auto.hidden = boot !== false; if (s.off || !s.backup) return; const b = (n, x) => `${n}: ${!x.on ? 'belum diatur' : x.error ? 'bermasalah, ' + x.error : x.last ? 'terakhir ' + jam(x.last, 1) : 'siap'}`;
    info.replaceChildren(...[`Versi ${s.version} ${s.release}`, `Model deteksi: ${s.detector.model || 'sedang disiapkan'}`, `Menyala ${Math.floor(s.uptime / 3600)} jam ${Math.floor(s.uptime % 3600 / 60)} menit`, `Sisa disk ${koma(s.disk.free)} dari ${koma(s.disk.total)} GB`, gudang(s.backup.gdrive), b('Cloudflare R2', s.backup.r2), s.tunnel.url ? 'Link luar rumah: ' + s.tunnel.url : 'Link luar rumah: ' + (s.tunnel.error || 'mati'), s.update.error && 'Pembaruan: ' + s.update.error].filter(Boolean).map(t => h('div', { style: 'overflow-wrap:anywhere' }, t))); });
  const more = h('div.list'); api('accuracy').then(a => more.replaceChildren(h('h3', null, 'Ketelitian'), h('div', null, a.rated ? `${a.pct}% benar dari ${a.rated} kejadian yang dinilai dalam 7 hari` + (a.before.rated ? `, minggu sebelumnya ${a.before.pct}%` : '') : 'Belum ada yang dinilai. Tekan Benar atau Salah di tiap kejadian.'), ...Object.entries(a.extras).map(([k, v]) => h('div.row.sp', null, h('span', null, k), h('span.dim', null, v[0].toUpperCase() + v.slice(1)))))).catch(() => { });
  box.append(info, checkBox(), more, auto, h('button', { onclick: run(async () => { const b = await api('report', 'POST'); save(b, 'laporan-cctv.pdf'); }) }, 'Unduh laporan hari ini'), h('button', { onclick: run(async () => (await api('update', 'POST')).message) }, 'Periksa pembaruan'),
    h('button', { onclick: run(async () => { if (await confirm('Mulai ulang aplikasi CCTV? Rekaman berhenti sekitar 30 detik.', 'Mulai ulang')) return (await api('restart', 'POST', {})).message; }) }, 'Mulai ulang aplikasi'), h('button.bad', { onclick: run(async () => { if (await confirm('Mulai ulang laptop? CCTV berhenti sekitar 3 menit.' + (boot === false ? ' Perhatian: kalau Windows di laptop itu meminta password, CCTV baru menyala setelah ada yang login.' : ''), 'Mulai ulang', true)) return (await api('restart', 'POST', { what: 'laptop' })).message; }) }, 'Mulai ulang laptop'));
}

// ---------------------------------------------------------------- mulai
/** Sesudah masuk. Di aplikasi yang baru dipasang, tiga langkah singkat ditawarkan sekali. */
async function enter() {
  shell(); if (!inApp) return; if (ready) parcels(); phone = await hp('info').catch(() => null); theme();
  if (phone && !store('kenalan')) { store('kenalan', '1'); tour(); }
}
function tour() {
  let n = 0; const box = h('div.stack.tour'), d = sheet(box), p = phone, steps = [
    ['bell', 'Izinkan pemberitahuan', 'Supaya HP berbunyi saat ada bahaya, walau aplikasinya ditutup.', 'Izinkan', () => hp('izin', { apa: 'notif' }), p.izin.notif], ['clock', 'Biarkan aplikasi berjaga', 'Tanpa izin ini, penghemat baterai bisa menghentikan alarm.', 'Izinkan jalan terus', () => hp('izin', { apa: 'baterai' }), p.izin.baterai],
    ['cam', 'Siapkan bila laptop mati', 'HP ini bisa membuka kamera langsung lewat Wi-Fi rumah tanpa laptop.', 'Siapkan', async () => { d.close(); camKit(); }, p.kamera]].filter(s => !s[5]);
  const draw = () => { const s = steps[n]; if (!s) return d.close(); box.replaceChildren(h('span.face', null, icon(s[0])), h('h2', null, s[1]), h('p.dim', null, s[2]), h('button.big.main', { onclick: run(async () => { await s[4](); n++; if (d.open) draw(); }) }, s[3]), h('button.plain', { onclick: () => { n++; draw(); } }, 'Nanti saja')); }; draw();
}
/** Yang dititipkan Android: tautan dari bot, kejadian dari pemberitahuan, atau tombol pintas. */
let ready = false, held = {};      // titipan yang datang sebelum masuk disimpan dulu
async function parcels() {
  if (!inApp || !ready) return; const d = { ...held, ...await hp('titipan').catch(() => ({})) }; held = {};
  if (d.sambung) { connect(); const r = await hp('sambung', { teks: d.sambung }).catch(e => { toast(e.message); }); if (!r) { if (phone?.masuk) await begin(); return; } if (r.langsung && !r.kode) return begin(); const u = r.alamat[0]; if (r.langsung || await confirm(`Sambungkan ke ${u.replace(/^https?:\/\//, '')}? Lanjutkan hanya bila tautan ini dari bot Telegram milikmu sendiri.`, 'Sambungkan')) { try { await hp('pakai', { url: u, lain: r.alamat }); await begin(r.kode); } catch (e) { toast(e.message); } } return; }
  if (!me) { held = d; return; } if (d.buka === 'sirine') honk().catch(e => toast(e.message)); else if (d.buka) shell.go(d.buka === 'atur' ? 'phone' : 'live'); if (d.lihat) show(d.lihat);
}
async function show(id) { try { const e = (await api('events?limit=100')).items.find(x => x.id === id); if (e) detail(e); } catch { } }
async function begin(code) {
  let err = ''; if (inApp) phone = await hp('info').catch(() => null);
  if (code) try { me = await api('pair', 'POST', { code }); } catch (e) { err = e.message; }
  if (!me || code) try { me = await api('me'); } catch (e) { if (e.status === 503 && inApp) return connect(phone?.kenal ? 'Laptop yang biasa dipakai tidak menjawab.' : ''); }
  if (me) return enter(); login(err);
}
(async () => {
  if (window.isSecureContext && !inApp) navigator.serviceWorker?.register('/sw.js').catch(() => { });
  const m = location.hash.match(/^#kode=([\w-]+)$/), tg = new URLSearchParams(location.hash.slice(1)).get('tgWebAppData'), want = new URLSearchParams(location.search).get('lihat');
  if (m || tg || location.search) history.replaceState(null, '', '/');
  if (inApp) { phone = await hp('info').catch(() => null); addEventListener('hp', () => { refresh(); parcels(); }); if (phone && !phone.kenal) { connect(); ready = true; return parcels(); } }
  if (m && onAndroid()) await choose(m[1]);
  if (tg) { try { me = await api('me'); } catch { } if (!me) try { me = await api('telegram', 'POST', { data: tg }); } catch (e) { return login(e.message); } return enter(); }
  await begin(m?.[1]); if (want && me) show(want); ready = true; parcels();
})();
