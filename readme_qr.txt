MIRRORPANEL 3.2 — PAIR QR (ITEL RS4)
====================================
1. Tutup MirrorPanel versi sebelumnya. Ekstrak ZIP ke folder baru, buka run.bat.
2. Pastikan PC dan HP berada di jaringan lokal tepercaya yang sama.
3. Di MirrorPanel pilih Devices > Pair QR.
4. Di Itel RS4 pilih Developer Options > Wireless Debugging > Pair device with QR code.
5. Scan QR di jendela MirrorPanel dengan pemindai bawaan Wireless Debugging (bukan aplikasi kamera biasa).
6. Tunggu "QR ditemukan", "Pairing berhasil", lalu "Tersambung / perangkat online".
7. Jika online: tutup dialog, pilih Mirror atau Files. Pairing biasanya cukup sekali.

Jika "Pairing berhasil, tetapi ADB belum online":
- Ini berbeda dari pairing gagal. Jangan langsung hapus semua pairing.
- Klik Connect manual... pada hasil, lalu baca IP address & port pada layar utama Wireless Debugging HP.
- Masukkan alamat koneksi terbaru, BUKAN port pairing sementara.
- Jika mDNS timeout: periksa jaringan lokal yang sama, VPN/guest WiFi/AP isolation, dan izin ADB di firewall jaringan Private tepercaya. Jangan matikan firewall secara umum atau buka ADB ke internet.

QR kedaluwarsa setelah 120 detik menunggu scan. Klik QR baru untuk sesi baru.
Pair Code tetap tersedia. Secret acak hanya digunakan dalam sesi, tidak disimpan ke setting atau log.
ADB sendiri mengelola otorisasi; QR bukan bypass dan tidak menyalakan Wireless Debugging otomatis.

GUI/Itel RS4/Windows masih perlu uji langsung. Backend/QR encoding telah diuji di Linux.
Dual pane, floating wheel, shortcut, dan mesin transfer V3.1 tetap dipertahankan.
