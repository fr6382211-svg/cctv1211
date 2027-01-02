# CCTV Satpam (EZVIZ H8C + AI + Supabase + Vercel Cloud Tunnel + Flutter App)

## Sistem baru (versi 30, folder `v10/pusat/`)

Ditulis dari awal untuk laptop server yang keyboardnya rusak. Semua yang perlu diketik dilakukan di HP.

1. Di laptop, klik dua kali **`PASANG_CCTV.bat`**, lalu klik **Ya** saat Windows meminta izin. Sesudah itu CCTV menyala sendiri setiap laptop hidup, sebelum login Windows. Tombol **Nyalakan CCTV tanpa login Windows** di layar laptop melakukan hal yang sama.
2. Layar laptop terbuka di `http://127.0.0.1:8010` (hanya bisa dibuka dari laptop itu). Klik **Tampilkan kode untuk HP**, lalu arahkan kamera HP ke kodenya.
3. Atur kamera, zona, Telegram, dan akun keluarga dari HP di menu **Atur**.

Pengaturan dari `.env` dan riwayat lama dipindahkan otomatis.

**Penyimpanan di Google Drive:** rekaman, foto, klip, dan laporan dikirim ke folder Drive yang sudah diatur, ukuran dan MD5-nya dicocokkan, lalu file di laptop dihapus, termasuk file peninggalan sistem lama. Aplikasi dan Telegram memutarnya langsung dari Drive. Yang tetap di laptop: program, pengaturan, catatan kejadian (SQLite), sekitar 10 menit terakhir, dan antrean kirim. Salinan catatan yang terkunci dikirim ke Drive tiap hari; `/pulihkan` di Telegram mengambilnya lagi. Kalau Drive hampir penuh, rekaman biasa yang paling lama dihapus; kejadian tidak.

**Aplikasi Android 2.0 (folder `v10/android/`, butuh server 35 atau lebih baru):** tampilannya ada di dalam aplikasi, jadi tetap terbuka walau laptop mati. Isinya lalu diambil dari salinan di HP (kejadian, foto, klip penting), dan di Wi-Fi rumah kamera bisa dibuka langsung tanpa laptop. Selain itu ada alarm layar penuh, jam tenang, kunci sidik jari, siaran mengambang, widget, dan HP sebagai penjaga. Bot mengirim file pemasangnya sendiri, atau ketik `/aplikasi`. Filenya (sekitar 43 MB, karena membawa pemutar LibVLC berlisensi LGPL 2.1) ada di cabang `aplikasi-android`; laptop mengambilnya menurut catatan `v10/pusat/web/aplikasi.json` dan mencocokkan SHA-256-nya. Cara merakit: `v10/android/bangun.py`.

**Laporan aktivitas:** semua yang dilakukan pengguna di aplikasi, browser, dan layar laptop dikirim ke Telegram beserta hasilnya (`v10/pusat/aktivitas.py`). Password, kode, dan token tidak ikut.

Kalau sistem baru gagal menyala tiga kali, sistem lama dijalankan sebagai cadangan. Untuk sengaja memakai sistem lama: `python -m v10.backend.main --lama`.

Deteksi: gerakan, orang, kendaraan, hewan, wajah, plat, orang sedang apa, warna baju, barang bawaan, benda berbahaya, skor ancaman 0-100, orang jatuh, berlari, mondar-mandir, ramai, garis hitung, barang tertinggal, orang lama di dekat kendaraan parkir, kendaraan parkir berpindah, dan kamera ditutup. Modelnya YOLO26 lewat OpenVINO, atau YOLOv8 bila paket baru belum terpasang.

Uji otomatis: `python -m v10.tests.test_pusat`

---

Bagian di bawah ini menjelaskan sistem lama.

Sistem NVR & Keamanan AI lengkap: rekam 24 jam, deteksi multi-objek (Orang, Hewan, Kendaraan, Warna Pakaian/Kendaraan, Estimasi Tinggi, Aturan Mencurigakan, & **Gemini Vision**), sinkronisasi **Supabase**, jembatan **Cloudflare Tunnel** otomatis agar **Live Cepat & Rekaman 24 Jam** bisa diputar langsung di **Vercel**, **Bot Telegram 2 Arah**, **Analitik & Ekspor CSV**, **Sirene Web/PWA**, serta **Aplikasi Android Flutter (`mobile_app/`)**.

## Langkah Instalasi & Pemakaian (Tanpa Keyboard di Laptop Server)
1. Klik dua kali **`install.bat`** di laptop server — otomatis memasang Python, FFmpeg, Cloudflared, seluruh library AI, dan langsung menyalakan semua layanan.
2. Buka alamat lokal (`http://192.168.x.x:8000`) atau domain **Vercel** Anda dari browser HP.
3. **Database Supabase:**
   - Jalankan isi **`supabase_schema.sql`** 1 kali di **Supabase Dashboard → SQL Editor** (tombol *Salin SQL* tersedia di dashboard).
   - Buat **Akun Admin Pertama** (Email & Password) saat pertama kali membuka web.
4. **Bot Telegram Interaktif 2 Arah (Opsional):**
   - Isi `TELEGRAM_TOKEN` & `TELEGRAM_CHAT_ID` di tab **Pengaturan**.
   - Kirim perintah ke bot kapan saja: `/foto`, `/live`, `/status`, `/terakhir`, `/alarm on`, `/alarm off`.
5. **Menyala Otomatis Saat Laptop Hidup:**
   - Klik dua kali **`autostart.bat`** satu kali.

## Arsitektur & File Utama
- `install.bat` / `run_all.bat` / `autostart.bat` / `hapus_autostart.bat` — skrip 1-klik Windows (ramah mouse, tanpa perlu mengetik)
- `main.py` — pengawas proses (`recorder`, `detector`, `website`, `tunnel`) dengan Windows Job Object
- `tunnel.py` — jembatan otomatis Cloudflare Tunnel dari laptop rumah ke Vercel (HMAC-signed media & API bridge)
- `tg_bot.py` — bot Telegram 2 arah (`/foto`, `/live`, `/status`, `/terakhir`, `/alarm on|off`)
- `ai_vision.py` & `detector.py` — deteksi YOLOv8n, warna HSV/IR malam, aturan mencurigakan, estimasi tinggi, & Gemini Vision (`google-genai`)
- `recorder.py` — perekam 24 jam (`-c:v copy` fragmented MP4) + rotasi disk otomatis
- `supa.py` — database lokal SQLite + Supabase PostgreSQL/Storage/Auth (`ES256` JWKS) + Analitik + Pencarian Pintar + CSV
- `server.py` & `web_ui.py` — FastAPI + PWA Service Worker (`/sw.js`), Sirene Audio Web, Grafik Analitik, & Editor Zona Visual
- `api/index.py` & `vercel.json` — entrypoint ringan untuk Vercel Serverless (`< 500 MB`)
- `mobile_app/` — aplikasi Android & Tablet berbasis **Flutter** (arsitektur MVVM)
