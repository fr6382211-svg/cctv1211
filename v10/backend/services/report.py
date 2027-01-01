"""Generator Laporan Keamanan Harian Lengkap (PDF Native + HTML, CCTV Satpam v19.5).
Otomatis berjalan setiap pukul 06:00 pagi mencakup 24 jam terakhir (06:00 kemarin s/d 06:00 hari ini),
atau dapat dipanggil kapan saja lewat /laporan, /pdf, atau GET /api/report/daily.pdf."""
from __future__ import annotations

import datetime
import html
import json
import pathlib
import shutil
from .. import db
from ..ai import deepseek_pool
from ..settings import BASE_DIR, cfg
from ..video.detector import detector
from ..video.recorder import recorder
from .pdf_builder import SimplePDF


def _parse_ts(ts_str: str) -> datetime.datetime | None:
    s = (ts_str or "").strip()
    if not s:
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M"):
        try:
            return datetime.datetime.strptime(s[:19], fmt)
        except ValueError:
            continue
    return None


def _resolve_photo_path(raw_path: str) -> pathlib.Path | None:
    if not raw_path:
        return None
    p = pathlib.Path(raw_path)
    if p.is_file():
        return p
    cand = cfg.DATA_DIR / raw_path
    if cand.is_file():
        return cand
    cand2 = cfg.DATA_DIR / "events" / p.name
    if cand2.is_file():
        return cand2
    return None


def build_report_data(day: str = "", window_hours: int = 24) -> dict:
    """Kumpulkan data lengkap untuk laporan keamanan harian.
    - Jika `day` diisi (YYYY-MM-DD): filter tepat tanggal tersebut.
    - Jika `day` kosong: ambil jendela `window_hours` jam terakhir (default 24 jam, cocok untuk laporan 06:00 pagi)."""
    now = datetime.datetime.now()
    target_day = (day or "").strip()
    if target_day:
        try:
            d0 = datetime.datetime.strptime(target_day, "%Y-%m-%d")
        except ValueError:
            d0 = now.replace(hour=0, minute=0, second=0, microsecond=0)
            target_day = d0.strftime("%Y-%m-%d")
        period_label = f"Tanggal {target_day} (00:00 - 23:59)"
        day_evs = db.list_events(limit=20000, max_limit=20000, since=f"{target_day} 00:00:00", until=(d0 + datetime.timedelta(days=1)).strftime("%Y-%m-%d 00:00:00"))
    else:
        target_day = now.strftime("%Y-%m-%d")
        since = now - datetime.timedelta(hours=max(1, int(window_hours)))
        period_label = f"{since.strftime('%Y-%m-%d %H:%M')} s/d {now.strftime('%Y-%m-%d %H:%M')} ({window_hours} Jam)"
        day_evs = db.list_events(limit=20000, max_limit=20000, since=since.strftime("%Y-%m-%d %H:%M:%S"))

    sus_evs = [e for e in day_evs if e.get("suspicious")]
    person_evs = [e for e in day_evs if str(e.get("category") or "").lower() == "person" or "orang" in str(e.get("label") or "").lower()]
    vehicle_evs = [e for e in day_evs if str(e.get("category") or "").lower() in ("vehicle", "car", "motorcycle") or any(k in str(e.get("label") or "").lower() for k in ("mobil", "motor", "truk", "bus"))]
    motion_evs = [e for e in day_evs if str(e.get("category") or "").lower() == "motion"]

    # Distribusi aktivitas per jam (00..23)
    hour_tot = [0] * 24
    hour_sus = [0] * 24
    for e in day_evs:
        dt = _parse_ts(str(e.get("ts") or ""))
        if dt:
            hour_tot[dt.hour] += 1
            if e.get("suspicious"):
                hour_sus[dt.hour] += 1
    hourly = [(h, hour_tot[h], hour_sus[h]) for h in range(24)]
    peak_hour = max(range(24), key=lambda h: hour_tot[h]) if day_evs else 0

    # Profil orang detail (AI Person Profiler)
    person_profiles: list[dict] = []
    for e in person_evs[:25]:
        prof = e.get("person_profile")
        if isinstance(prof, str):
            try:
                prof = json.loads(prof) if prof.strip().startswith("{") else {}
            except Exception:
                prof = {}
        if not isinstance(prof, dict):
            prof = {}
        person_profiles.append({
            "ts": str(e.get("ts") or "")[11:19] or str(e.get("ts") or ""),
            "label": str(e.get("label") or "Orang"),
            "threat_score": int(e.get("threat_score") or prof.get("threat_score") or 0),
            "suspicious": bool(e.get("suspicious")),
            "clothing": str(prof.get("clothing") or "-"),
            "posture": str(prof.get("activity") or prof.get("posture") or "-"),
            "items": ", ".join(prof.get("items") or []) if isinstance(prof.get("items"), list) else str(prof.get("items") or "-"),
            "summary": str(e.get("ai_summary") or prof.get("danger_reason") or "-"),
        })

    # Bukti foto terbaik (prioritas: mencurigakan / skor ancaman tinggi / orang)
    scored_photos = sorted(
        [e for e in day_evs if _resolve_photo_path(str(e.get("photo_path") or ""))],
        key=lambda e: (1 if e.get("suspicious") else 0, int(e.get("threat_score") or 0), str(e.get("ts") or "")),
        reverse=True,
    )
    key_photos: list[dict] = []
    for e in scored_photos[:6]:
        p = _resolve_photo_path(str(e.get("photo_path") or ""))
        if p:
            score = int(e.get("threat_score") or 0)
            tag = "MENCURIGAKAN" if e.get("suspicious") else "Normal"
            key_photos.append({
                "path": str(p),
                "title": f"{str(e.get('ts') or '')[11:19]} | {e.get('label', 'Objek')} [{tag}{f' {score}/100' if score else ''}]",
                "caption": str(e.get("ai_summary") or ", ".join(e.get("reasons") or []) or "Terdeteksi kamera CCTV"),
                "suspicious": bool(e.get("suspicious")),
            })

    plates = db.list_plates(limit=30)
    known_faces = db.list_known_faces()
    cam_health = db.list_camera_health(limit=20)
    audits = db.list_audit(limit=25)
    analytics_7d = db.compute_analytics(days=7)

    # Ringkasan eksekutif & rekomendasi keamanan dari DeepSeek
    ok_ai, ai_summary, model_used = deepseek_pool.chat(
        [
            {
                "role": "system",
                "content": (
                    "Anda analis keamanan CCTV profesional. Buat ringkasan eksekutif 4-5 kalimat bahasa Indonesia "
                    "yang jelas, padat, dan informatif untuk laporan PDF pemilik rumah: soroti tingkat keamanan umum, "
                    "jam paling ramai, kejadian mencurigakan (jika ada), serta 1 rekomendasi praktis."
                ),
            },
            {
                "role": "user",
                "content": (
                    f"Periode: {period_label}. Total kejadian: {len(day_evs)}, Mencurigakan: {len(sus_evs)}, "
                    f"Orang: {len(person_evs)}, Kendaraan: {len(vehicle_evs)}, Gerakan pixel: {len(motion_evs)}, "
                    f"Jam puncak: {peak_hour:02d}:00 ({hour_tot[peak_hour]} kejadian), Plat terdaftar: {len(plates)}. "
                    f"Sampel kejadian: {[{k: ev.get(k) for k in ('ts', 'label', 'suspicious', 'threat_score', 'ai_summary')} for ev in day_evs[:10]]}"
                ),
            },
        ],
        max_tokens=340,
        timeout=10.0,
    )
    if not ok_ai or not ai_summary:
        status_umum = "PERLU PERHATIAN" if sus_evs else "AMAN & TERKENDALI"
        ai_summary = (
            f"Status keamanan periode {period_label}: {status_umum}. Sistem mencatat total {len(day_evs)} aktivitas "
            f"({len(sus_evs)} mencurigakan, {len(person_evs)} orang, {len(vehicle_evs)} kendaraan, {len(motion_evs)} gerakan cepat). "
            f"Aktivitas tertinggi terjadi sekitar pukul {peak_hour:02d}:00 WIB ({hour_tot[peak_hour]} kejadian) dengan "
            f"{len(plates)} plat nomor tersimpan di database lokal. "
            f"{'Disarankan meninjau bukti foto kejadian mencurigakan pada Bagian 3.' if sus_evs else 'Tidak ditemukan indikasi ancaman berarti.'}"
        )
        model_used = "Analisis Lokal Otomatis"

    du = shutil.disk_usage(str(cfg.DATA_DIR if cfg.DATA_DIR.exists() else BASE_DIR))
    disk_total_gb = round(du.total / (1024 ** 3), 1)
    disk_free_gb = round(du.free / (1024 ** 3), 1)
    disk_used_pct = round(((du.total - du.free) / max(1, du.total)) * 100, 1)

    return {
        "day": target_day,
        "period_label": period_label,
        "generated_at": now.strftime("%Y-%m-%d %H:%M:%S WIB"),
        "camera_id": cfg.CAMERA_ID,
        "camera_online": detector.is_stream_online(),
        "recorder_running": recorder.running,
        "disk_free_gb": disk_free_gb,
        "disk_total_gb": disk_total_gb,
        "disk_used_pct": disk_used_pct,
        "total_events": len(day_evs),
        "suspicious_events": len(sus_evs),
        "person_events": len(person_evs),
        "vehicle_events": len(vehicle_evs),
        "motion_events": len(motion_evs),
        "peak_hour": peak_hour,
        "hourly": hourly,
        "person_profiles": person_profiles,
        "key_photos": key_photos,
        "plates": plates[:20],
        "known_faces": known_faces,
        "camera_health": cam_health[:15],
        "audits": audits[:20],
        "analytics_7d": analytics_7d,
        "events": day_evs[:120],
        "ai_summary": ai_summary,
        "ai_provider": model_used,
    }


def render_daily_report_pdf(day: str = "", window_hours: int = 24, save_copy: bool = True) -> tuple[bytes, dict, pathlib.Path | None]:
    """Bangun laporan PDF lengkap (multi-halaman + grafik + bukti foto JPEG + tabel detail).
    Mengembalikan (pdf_bytes, report_data, saved_path)."""
    d = build_report_data(day=day, window_hours=window_hours)
    pdf = SimplePDF(
        title="LAPORAN KEAMANAN HARIAN - CCTV SATPAM",
        subtitle=f"{d['period_label']} | Dicetak {d['generated_at']}",
    )

    # Banner Utama
    status_badge = "STATUS: WASPADA" if d["suspicious_events"] > 0 else "STATUS: AMAN"
    pdf.banner(
        title="LAPORAN KEAMANAN HARIAN",
        subtitle=f"Kamera: {d['camera_id']}  |  Periode: {d['period_label']}",
        meta_right=f"{status_badge} | {d['day']}",
        alert=bool(d["suspicious_events"] > 0),
    )

    # Bagian 1: Ringkasan Eksekutif & KPI
    pdf.section_title("1", "RINGKASAN EKSEKUTIF & STATISTIK UTAMA")
    pdf.kpi_row([
        ("TOTAL KEJADIAN", str(d["total_events"]), (14, 165, 233)),
        ("MENCURIGAKAN", str(d["suspicious_events"]), (220, 38, 38) if d["suspicious_events"] else (16, 185, 129)),
        ("ORANG / KENDARAAN", f"{d['person_events']} / {d['vehicle_events']}", (79, 70, 229)),
        ("GERAKAN CEPAT", str(d["motion_events"]), (217, 119, 6)),
    ])
    pdf.kpi_row([
        ("KAMERA LIVE", "ONLINE" if d["camera_online"] else "OFFLINE", (16, 185, 129) if d["camera_online"] else (220, 38, 38)),
        ("PEREKAM 24 JAM", "AKTIF" if d["recorder_running"] else "STANDBY", (16, 185, 129) if d["recorder_running"] else (217, 119, 6)),
        ("DISK BEBAS", f"{d['disk_free_gb']} / {d['disk_total_gb']} GB", (14, 165, 233)),
        ("WAJAH KELUARGA", f"{len(d['known_faces'])} terdaftar", (16, 185, 129)),
    ])
    pdf.paragraph_box(
        f"Ringkasan Analis AI ({d['ai_provider']})",
        d["ai_summary"],
        bg=(240, 253, 250) if d["suspicious_events"] == 0 else (254, 242, 242),
        border=(16, 185, 129) if d["suspicious_events"] == 0 else (220, 38, 38),
    )

    # Bagian 2: Grafik Aktivitas Per Jam
    pdf.section_title("2", "GRAFIK DISTRIBUSI AKTIVITAS PER JAM (00:00 - 23:00 WIB)")
    pdf.hourly_chart(d["hourly"])

    # Bagian 3: Bukti Foto Kejadian Penting (Embedded JPEG)
    pdf.section_title("3", f"BUKTI FOTO KEJADIAN PENTING ({len(d['key_photos'])} SNAPSHOT TERPILIH)")
    pdf.photo_grid(d["key_photos"])

    # Bagian 4: Analisis Profil Orang & Tingkat Ancaman
    pdf.section_title("4", f"ANALISIS PROFIL ORANG & GERAK-GERIK ({len(d['person_profiles'])} TERDETEKSI)")
    prof_rows = []
    for p in d["person_profiles"][:20]:
        st = f"MENCURIGAKAN ({p['threat_score']}/100)" if p["suspicious"] else f"Normal ({p['threat_score']}/100)"
        prof_rows.append([p["ts"], p["label"], st, p["clothing"], p["posture"], p["summary"]])
    pdf.table(
        ["Waktu", "Subjek", "Ancaman", "Ciri Pakaian", "Aktivitas", "Catatan AI"],
        [52, 65, 78, 95, 70, 163],
        prof_rows,
        font_size=7.4,
    )

    # Bagian 5: Database Plat Nomor & Kendaraan
    pdf.section_title("5", f"DATABASE PLAT NOMOR & KENDARAAN ({len(d['plates'])} PLAT)")
    plate_rows = [
        [
            str(p.get("plate") or "-"),
            str(p.get("vehicle_type") or "Kendaraan"),
            str(p.get("owner_label") or ("Dikenal" if p.get("is_known") else "Tamu/Asing")),
            f"{p.get('seen_count', 1)}x",
            str(p.get("last_seen") or "-"),
        ]
        for p in d["plates"]
    ]
    pdf.table(
        ["Plat Nomor", "Jenis Kendaraan", "Status / Pemilik", "Frekuensi", "Terakhir Terlihat"],
        [85, 95, 110, 55, 120],
        plate_rows,
        font_size=7.6,
    )

    # Bagian 6: Log Lengkap Kejadian Detail
    pdf.section_title("6", f"LOG KEJADIAN TERBARU ({len(d['events'])} DARI {d['total_events']} RECORD)")
    ev_rows = []
    for ev in d["events"]:
        badge = "MENCURIGAKAN" if ev.get("suspicious") else "Normal"
        if ev.get("threat_score"):
            badge += f" ({ev['threat_score']})"
        reasons = ", ".join(ev.get("reasons") or []) or "-"
        ev_rows.append([
            str(ev.get("ts") or "")[5:19],
            str(ev.get("label") or "-"),
            badge,
            reasons,
            str(ev.get("ai_summary") or "-"),
        ])
    pdf.table(
        ["Waktu", "Objek / Kategori", "Status", "Alasan Deteksi", "Ringkasan AI"],
        [72, 85, 72, 115, 179],
        ev_rows,
        font_size=7.2,
    )

    # Bagian 7: Kesehatan Kamera & Jejak Audit Sistem
    pdf.section_title("7", "KESEHATAN KAMERA & JEJAK AUDIT SISTEM")
    health_rows = [
        [
            str(h.get("ts") or "")[5:19],
            str(h.get("state") or "-").upper(),
            str(h.get("camera_ip") or "-"),
            f"{float(h.get('fps') or 0):.1f} fps",
            str(h.get("message") or "-"),
        ]
        for h in d["camera_health"][:10]
    ]
    pdf.table(
        ["Waktu", "Status", "IP Kamera", "FPS", "Keterangan"],
        [78, 68, 82, 52, 243],
        health_rows,
        font_size=7.4,
    )

    audit_rows = [
        [
            str(a.get("ts") or "")[5:19],
            f"{a.get('actor', '-')}/{a.get('role', '-')}",
            str(a.get("action") or "-"),
            str(a.get("detail") or "-"),
        ]
        for a in d["audits"][:15]
    ]
    pdf.table(
        ["Waktu", "Aktor", "Aksi", "Detail"],
        [78, 88, 105, 252],
        audit_rows,
        font_size=7.4,
    )

    pdf_bytes = pdf.build()
    saved_path: pathlib.Path | None = None
    if save_copy:
        try:
            rep_dir = cfg.DATA_DIR / "reports"
            rep_dir.mkdir(parents=True, exist_ok=True)
            saved_path = rep_dir / f"laporan_keamanan_{d['day']}.pdf"
            saved_path.write_bytes(pdf_bytes)
        except OSError:
            saved_path = None
    return pdf_bytes, d, saved_path


def render_daily_report_html(day: str = "") -> str:
    d = build_report_data(day)
    rows_html = []
    for ev in d["events"]:
        badge = '<span class="bad">MENCURIGAKAN</span>' if ev.get("suspicious") else '<span class="ok">Normal</span>'
        reasons = ", ".join(ev.get("reasons") or []) or "-"
        rows_html.append(
            f"<tr><td>{html.escape(str(ev.get('ts','')))}</td>"
            f"<td><b>{html.escape(str(ev.get('label','')))}</b></td>"
            f"<td>{badge}</td>"
            f"<td>{html.escape(reasons)}</td>"
            f"<td>{html.escape(str(ev.get('ai_summary') or '-'))}</td></tr>"
        )
    table_body = "\n".join(rows_html) if rows_html else '<tr><td colspan="5" style="text-align:center;color:#64748b">Belum ada kejadian tercatat pada periode ini.</td></tr>'
    plate_rows = ", ".join(f"{html.escape(p['plate'])} ({p['seen_count']}x)" for p in d["plates"]) or "Belum ada plat terbaca"

    return f"""<!doctype html>
<html lang="id">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width,initial-scale=1" />
<title>Laporan Keamanan CCTV Satpam — {html.escape(d['day'])}</title>
<style>
  body{{font-family:system-ui,-apple-system,sans-serif;max-width:920px;margin:24px auto;padding:0 16px;color:#0f172a;background:#f8fafc}}
  .top{{display:flex;justify-content:space-between;align-items:center;border-bottom:2px solid #0f172a;padding-bottom:12px;margin-bottom:16px}}
  .btn{{background:#059669;color:#fff;border:0;padding:8px 14px;border-radius:8px;font-weight:700;cursor:pointer;text-decoration:none;font-size:13px}}
  .grid{{display:grid;grid-template-columns:repeat(4,1fr);gap:10px;margin-bottom:16px}}
  .card{{background:#fff;border:1px solid #cbd5e1;border-radius:10px;padding:10px 12px}}
  .card small{{color:#64748b;display:block;font-size:12px}}
  .card b{{font-size:18px}}
  .box{{background:#fff;border:1px solid #cbd5e1;border-radius:10px;padding:14px;margin-bottom:16px}}
  table{{width:100%;border-collapse:collapse;background:#fff;font-size:13px}}
  th,td{{border:1px solid #cbd5e1;padding:7px 9px;text-align:left;vertical-align:top}}
  th{{background:#e2e8f0}}
  .bad{{color:#b91c1c;font-weight:700}} .ok{{color:#047857;font-weight:700}}
  @media print{{.no-print{{display:none}} body{{background:#fff;margin:0}}}}
</style>
</head>
<body>
  <div class="top">
    <div>
      <h1 style="margin:0;font-size:20px">Laporan Keamanan Harian — CCTV Satpam</h1>
      <div style="color:#475569;font-size:13px">Periode: <b>{html.escape(d['period_label'])}</b> · Dicetak: {html.escape(d['generated_at'])}</div>
    </div>
    <div style="display:flex;gap:8px" class="no-print">
      <a class="btn" href="/api/report/daily.pdf?day={html.escape(day)}">Unduh PDF Resmi</a>
      <button class="btn" style="background:#0f172a" onclick="window.print()">Cetak</button>
    </div>
  </div>
  <div class="grid">
    <div class="card"><small>Total Kejadian</small><b>{d['total_events']}</b></div>
    <div class="card"><small>Mencurigakan</small><b style="color:#b91c1c">{d['suspicious_events']}</b></div>
    <div class="card"><small>Kamera / Perekam</small><b>{'Online' if d['camera_online'] else 'Offline'} / {'Aktif' if d['recorder_running'] else 'Standby'}</b></div>
    <div class="card"><small>Disk Bebas</small><b>{d['disk_free_gb']} GB</b></div>
  </div>
  <div class="box">
    <b>Ringkasan Eksekutif ({html.escape(d['ai_provider'])})</b>
    <p style="margin:6px 0 0">{html.escape(d['ai_summary'])}</p>
    <p style="margin:8px 0 0;font-size:12px;color:#475569"><b>Plat Terbaca:</b> {plate_rows}</p>
  </div>
  <table>
    <thead><tr><th>Waktu</th><th>Objek</th><th>Status</th><th>Alasan</th><th>Ringkasan AI</th></tr></thead>
    <tbody>{table_body}</tbody>
  </table>
</body>
</html>"""
