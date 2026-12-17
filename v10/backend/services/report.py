"""Generator Laporan Keamanan Harian (Siap Cetak / Simpan PDF, CCTV Satpam v12)."""
from __future__ import annotations

import datetime
import html
import shutil
from .. import db
from ..ai import deepseek_pool
from ..settings import BASE_DIR, cfg
from ..video.detector import detector
from ..video.recorder import recorder


def build_report_data(day: str = "") -> dict:
    target_day = day or datetime.datetime.now().strftime("%Y-%m-%d")
    all_evs = db.list_events(limit=200)
    day_evs = [e for e in all_evs if str(e.get("ts") or "").startswith(target_day)]
    sus_evs = [e for e in day_evs if e.get("suspicious")]
    plates = db.list_plates(limit=15)

    ok_ai, ai_summary, model_used = deepseek_pool.chat(
        [
            {
                "role": "system",
                "content": "Anda analis keamanan CCTV. Buat ringkasan eksekutif 3-4 kalimat bahasa Indonesia untuk laporan PDF pemilik rumah berdasarkan data berikut.",
            },
            {
                "role": "user",
                "content": f"Tanggal: {target_day}, Total kejadian: {len(day_evs)}, Mencurigakan: {len(sus_evs)}, Plat unik: {len(plates)}. Sampel: {day_evs[:8]}",
            },
        ],
        max_tokens=280,
        timeout=8.0,
    )
    if not ok_ai or not ai_summary:
        ai_summary = (
            f"Pada {target_day}, sistem mencatat {len(day_evs)} aktivitas ({len(sus_evs)} ditandai mencurigakan) "
            f"dan {len(plates)} plat nomor terdaftar di database OCR lokal."
        )
        model_used = "Lokal (Otomatis)"

    du = shutil.disk_usage(str(cfg.DATA_DIR if cfg.DATA_DIR.exists() else BASE_DIR))
    return {
        "day": target_day,
        "generated_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "camera_online": detector.is_stream_online(),
        "recorder_running": recorder.running,
        "disk_free_gb": round(du.free / (1024 ** 3), 1),
        "total_events": len(day_evs),
        "suspicious_events": len(sus_evs),
        "plates": plates[:10],
        "events": day_evs[:60],
        "ai_summary": ai_summary,
        "ai_provider": model_used,
    }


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
    table_body = "\n".join(rows_html) if rows_html else '<tr><td colspan="5" style="text-align:center;color:#64748b">Belum ada kejadian tercatat pada tanggal ini.</td></tr>'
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
  .btn{{background:#059669;color:#fff;border:0;padding:8px 14px;border-radius:8px;font-weight:700;cursor:pointer}}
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
      <h1 style="margin:0;font-size:20px">Laporan Keamanan Harian — CCTV Satpam v12</h1>
      <div style="color:#475569;font-size:13px">Tanggal: <b>{html.escape(d['day'])}</b> · Dicetak: {html.escape(d['generated_at'])}</div>
    </div>
    <button class="btn no-print" onclick="window.print()">Cetak / Simpan PDF</button>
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
