const $ = s => document.querySelector(s), key = $('meta[name=kunci]').content;
const el = (t, cls, text) => Object.assign(document.createElement(t), { className: cls || '', textContent: text || '' });
let timer;
const toast = m => { const t = $('#toast'); t.textContent = m; t.className = 'on'; clearTimeout(timer); timer = setTimeout(() => t.className = '', 6000); };
async function api(path, post) {
  const r = await fetch('/api/' + path, { method: post ? 'POST' : 'GET', headers: { 'x-kunci': key } });
  if (r.status === 403) { location.reload(); throw new Error('Memuat ulang'); }
  const d = await r.json(); if (!r.ok) throw new Error(d.detail || 'Gagal'); return d;
}
const ask = text => new Promise(done => { const d = $('#ask'); d.querySelector('p').textContent = text; const [y, n] = d.querySelectorAll('button');
  y.onclick = () => { d.close(); done(true); }; n.onclick = () => { d.close(); done(false); }; d.oncancel = () => done(false); d.showModal(); });
const act = async what => { try { toast((await api('do/' + what, true)).message); } catch (e) { toast(e.message); } };
$('#restart').onclick = async () => await ask('Mulai ulang aplikasi CCTV? Rekaman berhenti sekitar 30 detik.') && act('restart');
$('#reboot').onclick = async () => await ask('Mulai ulang laptop? CCTV berhenti sekitar 3 menit.') && act('reboot');
$('#siren').onclick = () => act('siren-off'); $('#auto').onclick = () => act('autostart');
let gone;
$('#qr').onclick = async () => {
  try {
    const box = $('#codes'), { links } = await api('qr', true); box.replaceChildren();
    if (!links.length) return box.append(el('p', '', 'Laptop belum tersambung ke Wi-Fi.'));
    for (const l of links.slice(0, 1)) { const s = el('div'); s.innerHTML = l.qr; box.append(s, el('p', 'dim', `${l.label}. HP harus memakai Wi-Fi yang sama. Kode berlaku 5 menit dan hanya sekali pakai.`)); }
    clearTimeout(gone); gone = setTimeout(() => box.replaceChildren(), 290000);
  } catch (e) { toast(e.message); }
};
async function tick() {
  try {
    const s = await api('state'), line = (ok, t) => { const d = el('div', 'stat'); d.append(el('span', 'dot' + (ok ? ' ok' : '')), el('span', '', t)); return d; };
    $('#stat').replaceChildren(line(s.camera.online, s.camera.online ? 'Kamera tersambung' : 'Kamera ' + s.camera.state), line(s.recorder.running, s.recorder.running ? 'Sedang merekam' : 'Tidak merekam'),
      line(s.detector.ready, s.detector.ready ? 'Deteksi orang siap' : 'Deteksi orang belum siap'), line(s.paired > 0, s.paired ? `${s.paired} HP terhubung` : 'Belum ada HP terhubung'), el('p', 'dim', `Sisa disk ${s.disk.free} GB. Versi ${s.version}.`));
    $('#siren').hidden = !s.siren.active; $('#auto').hidden = s.autostart !== false;
    const w = $('#warn'); w.className = s.problems.length ? 'warn' : ''; w.replaceChildren(...s.problems.map(p => el('div', '', p)));
  } catch { $('#stat').replaceChildren(el('p', '', 'Aplikasi CCTV sedang dimulai ulang...')); }
}
tick(); setInterval(tick, 4000);
