# CCTV Satpam Mobile (Flutter Android)

Aplikasi mobile Android & Tablet (arsitektur MVVM berlapis: `ui/`, `domain/`, `data/`) untuk memantau **CCTV Satpam** melalui **Vercel Cloud**, **Tailscale**, atau **Wi-Fi Lokal**.

## Fitur Utama
- **Siaran Langsung (Live Tunnel & Cloud):** Menampilkan kamera secara real-time + sakelar **Mode Siaga Penuh**.
- **Kejadian AI & Pencarian Pintar:** Cari berdasarkan warna pakaian/kendaraan (`"merah"`, `"motor"`), filter Mencurigakan/Orang/Kendaraan/Hewan, ringkasan Gemini Vision, estimasi tinggi & usia, serta putar klip video.
- **Analitik Keamanan:** Grafik aktivitas 24 jam, ringkasan 7/14/30 hari, dan warna/alasan terbanyak.
- **Tata Letak Responsif:** Otomatis memakai *Bottom Navigation* di layar HP dan *Navigation Rail* di layar Tablet/Lanskap (`> 600px`).

## Cara Membuat File APK Android
Pastikan [Flutter SDK](https://docs.flutter.dev/get-started/install) sudah terpasang di komputer Anda, lalu jalankan perintah berikut di dalam folder `mobile_app`:

```powershell
cd mobile_app
flutter create . --platforms=android
flutter pub get
flutter build apk --release
```

File APK siap pakai akan tersimpan di:
`mobile_app/build/app/outputs/flutter-apk/app-release.apk`
