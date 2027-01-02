"""Satpam: sistem CCTV rumah yang ditulis ulang dari awal.

Alur: kamera -> go2rtc (satu koneksi) -> perekam, pendeteksi, dan siaran langsung.
Semua kejadian disimpan di SQLite, lalu dikirim lewat antrean yang tahan internet putus.
"""
VERSION = "33.0"
