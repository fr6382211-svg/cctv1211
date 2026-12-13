# CCTV Satpam (EZVIZ H8C + AI + Supabase + Tailscale)

Rekam 24 jam, deteksi AI (Orang, Hewan, Kendaraan, Warna, Aturan Mencurigakan, Gemini Vision), sinkronisasi database/storage **Supabase**, akses luar rumah via **Tailscale**, dan dashboard **PWA** (bisa dipasang seperti aplikasi di HP).

## Langkah Instalasi & Pemakaian
1. Klik dua kali **`install.bat`** di laptop server — otomatis memasang Python, FFmpeg, seluruh library, dan menjalankan aplikasi.
2. Buka alamat yang tampil di layar (`http://192.168.x.x:8000`) dari browser HP.
3. **Jika memakai Supabase:**
   - Jalankan isi file **`supabase_schema.sql`** 1 kali di **Supabase Dashboard → SQL Editor** (tombol *Salin SQL* juga tersedia di dashboard setelah login).
   - Saat pertama membuka web, buat **Akun Admin Pertama** (Email & Password).
4. **Akses dari luar rumah (Tailscale) + Aplikasi HP (PWA):**
   - Pasang **Tailscale** di laptop server dan HP dengan akun yang sama.
   - Buka `http://IP_TAILSCALE:8000` di Chrome HP (berfungsi dari luar rumah pakai kuota seluler) → pilih menu Chrome **Add to Home screen / Install app**.
5. Klik dua kali **`autostart.bat`** sekali agar CCTV menyala otomatis setiap laptop dihidupkan.

## File Utama
- `install.bat` / `run_all.bat` / `autostart.bat` / `hapus_autostart.bat` — skrip 1-klik Windows
- `main.py` — pengawas proses & port
- `config.py` — konfigurasi `.env`, FFmpeg auto-detect, IP LAN & Tailscale
- `supa.py` — database lokal SQLite + sinkronisasi PostgreSQL, Storage, & Auth Supabase
- `ai_vision.py` — deteksi warna HSV/IR, aturan mencurigakan, estimasi tinggi, & Gemini Vision (`google-genai`)
- `detector.py` — deteksi multi-objek, foto, klip H.264, Telegram, & heartbeat
- `recorder.py` — perekam 24 jam (`-c:v copy` fragmented MP4) + pembersihan disk
- `server.py` & `web_ui.py` — dashboard web PWA, login, kejadian AI, gambar zona ROI/kalibrasi tinggi visual
- `supabase_schema.sql` — skrip tabel database & RLS Supabase
