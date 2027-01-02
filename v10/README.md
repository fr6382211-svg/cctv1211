# CCTV Satpam

Satu kamera EZVIZ, satu laptop Windows, satu Google Drive. Semua kode yang berjalan ada di `v10/pusat`.

## Alur
kamera → go2rtc (satu koneksi) → perekam 24 jam, pendeteksi, dan siaran langsung → catatan SQLite → antrean pesan (Telegram, Discord, WhatsApp) dan Google Drive.

| Bagian | File |
|---|---|
| Pengawas yang menyalakan server dan memilih versi | `supervisor.py`, `updater.py` |
| Server web, bot Telegram, aplikasi Android | `server.py`, `bot.py`, `hp.py` |
| Kamera, gerak kamera, rekaman | `camera.py`, `record.py` |
| Deteksi orang, kendaraan, paket, pintu, suara | `detect.py`, `benda.py`, `pintu.py`, `suara.py` |
| Simpanan di Google Drive, cadangan R2 | `drive.py`, `vault.py`, `backup.py` |
| Pemulihan sendiri bila satu bagian macet | `pulih.py` |
| Tampilan web dan aplikasi | `web/` |
| Aplikasi Android | `v10/android` |

`v10/satpam` hanya berisi pintu masuk tipis dan skrip Windows. Jangan dihapus: laptop yang sudah terpasang memanggil nama-nama itu.
`v10/backend` dan `v10/frontend` adalah sistem lama, disimpan sebagai cadangan.

## Di laptop server
Klik ganda `UPDATE_KE_V10_KLIK_GANDA.bat`. Sesudah itu laptop memeriksa cabang `v10` tiap lima menit dan memperbarui dirinya sendiri. Versi yang gagal menyala dikembalikan ke versi sebelumnya.
Perubahan pada `supervisor.py` baru berlaku sesudah laptop dimulai ulang.

## Menguji
```
python -m v10.tests.test_pusat
```
Modul lain: `test_ai`, `test_hidup`, `test_tahap2` sampai `test_tahap5`, dan `test_tahan` (disk penuh, file terkunci, jam meleset, internet buruk, data setahun).
`test_v10` dan `test_perbaikan_v20` milik sistem lama dan menulis ke folder data sungguhan, jadi jangan dijalankan.

## Aturan perubahan
- Tabel database hanya boleh ditambah, karena laptop bisa kembali ke versi sebelumnya.
- Repo ini publik: kunci, token, dan password tidak boleh masuk.
- Aplikasi Android dirakit dengan `v10/android/bangun.py` dan file APK-nya disimpan di cabang `aplikasi-android`.
