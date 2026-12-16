# CCTV Satpam v10 (Arsitektur Baru dari Nol)

## Apa yang Berubah dari Sistem Lama
- **1 Koneksi RTSP saja ke EZVIZ (`v10/backend/video/hub.py`):** `go2rtc` menjadi satu-satunya yang terhubung ke kamera. Perekam 24 jam (`recorder.py`), Detektor YOLO (`detector.py`), dan Live WebRTC semua mengambil video dari `go2rtc` lokal (`127.0.0.1:8554`).
- **Live View WebRTC < 1 Detik:** Web & APK menyambung lewat `POST /api/webrtc/offer` (dengan snapshot cadangan).
- **Penjaga Kamera Berlapis + Wi-Fi Hunter + DeepSeek (`watchdog.py`):** Jika kamera tidak merespons, sistem memindai ARP & LAN Wi-Fi lalu meminta analisis DeepSeek (2 API Key × 5 model) sampai kamera pulih.
- **Pool DeepSeek Tahan Banting (`ai/deepseek_pool.py` & `ai/worker.py`):** Tanpa Gemini. Antrean SQLite non-blocking + batas waktu pendek + cadangan lokal sehingga deteksi & notifikasi tidak pernah tertahan.
- **Satu SQLite Terpadu (`db.py`):** `events`, `plates` (OCR lokal), `audit_logs`, `camera_health`, `ai_queue`.
- **Frontend Modern (`v10/frontend/`):** Svelte 5 + Vite + TypeScript + Tailwind CSS (bukan HTML di dalam string Python).

## Cara Pindah Aman di PC Server (`192.168.1.11`)
1. `git fetch origin && git checkout v10 && git pull origin v10`
2. Klik ganda **`v10\scripts\switch_to_v10.bat`** (target jeda < 30 detik; jika gagal dalam 2 menit, otomatis kembali menyalakan sistem lama).
