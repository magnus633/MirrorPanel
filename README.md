# MirrorPanel V3.2 — QR Pairing / Single-file Windows EXE
Versi preview Windows berbasis MirrorPanel V2.3 RC1. Fokus: Explorer ringan secara visual, Quick Menu radial, discovery WiFi, dan transfer melalui ADB. Tidak ada fitur chat.

## Mulai
1. Ekstrak seluruh ZIP ke folder baru. Jangan timpa instalasi RC1.
2. Dibutuhkan Windows 10/11, Python 3.11 64-bit (dengan Tkinter standar karena mesin RC1 masih diimpor), dan internet saat pertama memasang PySide6.
3. Klik `run.bat`. Script memasang PySide6 bila belum tersedia. Alternatif untuk VS Code:
   ```bat
   py -3.11 -m pip install -r requirements.txt
   py -3.11 v3_explorer.py
   ```
4. Gunakan checklist `CHECKLIST_V3_WINDOWS.md`. Uji dahulu menggunakan file dummy; jangan langsung gunakan data penting.
5. Setelah lulus, klik `BUILD_EXE.bat` (atau `build.bat`). Hasil: `Release\MirrorPanel_3.2.0_<waktu>\MirrorPanel.exe`. Hanya file EXE ini yang perlu dipindahkan. Pengaturan EXE disimpan di `%LOCALAPPDATA%\MirrorPanel\settings`; engine ADB/scrcpy di folder `engines` dalam lokasi data yang sama.

## Explorer + Quick Actions
- File Explorer satu panel sebagai default; klik Dual pane untuk membelah tampilan, atau double click HP di daftar Devices untuk membuka HP di panel kanan. Panel bisa di-resize; layout adaptif pada jendela sempit.
- Quick Menu sekarang floating wheel non-modal, bukan kotak popup: 6 sektor, background transparan di luar lingkaran, dapat digeser dengan drag bagian tengah. Klik hub tengah untuk pin/unpin (pin membuat wheel muncul lagi setelah aksi). Klik kanan/Esc/F6 untuk sembunyikan. Posisi terakhir yang digeser dan status pin disimpan saat menutup MirrorPanel.
- F6 membuka/menutup wheel ketika MirrorPanel aktif. Saat wheel fokus: 1 Mirror, 2 Files, 3 Install, 4 Disconnect, 5 Info, 6 Screenshot; panah kiri/kanan atau A/D memilih sektor; atas/W dan bawah/S memilih sektor atas/bawah; Enter/Space menjalankan sektor terpilih. Klik sektor dengan mouse juga bisa.
- Settings → Quick Menu global: Ctrl+Alt+Space (Windows). Registrasi menggunakan hotkey Windows, bukan keyboard hook. Default aktif jika kombinasi tersedia; bisa dinonaktifkan. Jika konflik atau registrasi gagal, gunakan F6. Perlu uji langsung di Windows terutama saat scrcpy fokus/fullscreen.
- Transfer queue berupa dock window; bisa disembunyikan dengan bubble di status bar atau dipisah. Tampilan Light/Dark dan posisi/ukuran jendela tersimpan di `mirror_v3_settings.json` (baru, tidak menimpa setting RC1).
- Ctrl+C/X/V dan Delete, Ctrl+Shift+N, F5, Backspace pada daftar file; shortcut teks pada kolom alamat/cari tetap teks.
- File Manager: folder PC/HP, Copy, Cut/Move, Paste, Rename, Delete permanen, New folder. Transfer PC↔HP, HP↔HP via staging di PC, dan PC↔PC. Antrean serial, Cancel aktif, Pause queue antar-job, Retry mengulang job, progress indikatif. Konflik berhenti (tanpa overwrite otomatis); tidak ada byte-level resume.
- App Manager preview: list package, Launch, Install APK, Export APK (split hasil export disimpan dalam folder unik). Pengaturan dasar mirroring/audio/video/recording/kamera menggunakan pembangun perintah RC1.
- Scrcpy tetap membuka jendela native terpisah, tidak ditanam ke Qt. Tidak perlu aplikasi Android tambahan yang terinstal permanen.

## Pair QR (rekomendasi untuk HP baru / pairing kembali)
1. Klik **Devices → Pair QR**. Pada Android, buka Developer Options → Wireless Debugging → Pair device with QR code; scan QR yang ditampilkan MirrorPanel. Bukan kamera umum.
2. Kode menggunakan format Android resmi (ADB QR enrollment) dan berbeda setiap sesi. Berlaku 120 detik saat menunggu scan, menggunakan service ID acak untuk mendeteksi hanya iklan pairing dari QR itu. Password tidak disimpan/logged; ADB menerima secret lewat stdin. Encoder QR MIT disertakan, jadi tidak perlu dependency QR tambahan.
3. Status membedakan QR ditemukan, pairing berhasil, dan perangkat online (ADB devices -l). Setelah pairing, GUID dari respons autentikasi digunakan untuk menemukan koneksi TLS yang tepat; port pairing tidak digunakan sebagai port koneksi. ADB native auto-connect tetap berlaku.
4. Jika QR expired/gagal, gunakan QR baru. Jika paired tetapi belum online, pilih Connect manual dan masukkan IP:port koneksi dari halaman utama Wireless Debugging HP. Jika discovery mDNS gagal, QR juga bisa gagal: cek jaringan lokal/firewall yang sesuai. Pair Code tetap tersedia.
5. Gunakan QR hanya dengan perangkat sendiri/yang diotorisasi. Jangan bagikan QR atau membuka ADB ke internet. Menutup sesi saat handshake sedang berjalan tidak menjamin otorisasi yang sudah berhasil dibatalkan; periksa Paired devices di HP bila perlu.

## WiFi
1. HP Android 11+: Developer Options → Wireless Debugging ON. PC dan HP pada jaringan lokal tepercaya yang dapat saling menjangkau.
2. Klik WiFi Discover. ADB mDNS menampilkan iklan koneksi yang aktif. Daftar diperbarui tiap 5 detik. USB yang terotorisasi tampil lewat adb devices. Tidak ada scan port/IP massal.
3. HP baru: pada layar Wireless Debugging buka Pair device with pairing code. Klik WiFi Discover lagi, lalu Pair Code. Jika iklan pairing terdeteksi, pilih IP:port pairing dari daftar; masukkan kode enam digit. Jika mDNS tidak tersedia, isi port pairing secara manual.
4. Pairing tetap hanya sekali selama otorisasi PC dipercaya. Auto Connect / Reconnect (default ON) mengingat ID layanan TLS setelah HP online atau pairing berhasil pada host dengan satu layanan koneksi. ADB sendiri tetap mengelola kunci/otorisasi.
5. Perangkat yang diingat dicoba kembali dari iklan mDNS yang terbarui (port tidak disimpan). Jika 10061/refused dan port iklan baru berubah, dicoba ulang satu kali langsung; jika belum berhasil, retry bertahap 5–120 detik tanpa popup otomatis. Refresh setiap 5 detik. Klik Connect pada baris WiFi untuk resolve ulang otomatis; hanya gunakan input IP:port manual jika iklan tidak tersedia. Setelah update dari V3.0, bila perangkat tidak auto-online dan belum diingat, pilih Connect sekali (pair ulang hanya bila diperlukan).
6. Auto reconnect MirrorPanel dapat dimatikan. Disconnect manual menjeda retry MirrorPanel untuk perangkat tersebut; Connect kembali melanjutkan. ADB sendiri masih dapat melakukan discovery/auto-connect. Tidak ada scan IP/port massal, reset ADB server, pairing tanpa izin atau bypass otorisasi. Tidak melakukan auto-connect tambahan selama operasi transfer/mutasi aktif. Jika Android mematikan Wireless Debugging, jaringan memblokir mDNS atau layanan belum terjangkau, aktifkan/check di HP dan gunakan port koneksi yang tampil. Jangan membuka ADB ke internet.
7. Setelah koneksi kembali dengan serial ADB yang sama, panel folder HP diperbarui; bila identitas serial transport berubah, pilih target HP yang online lagi. Job aktif/antre tidak dipindah otomatis ke serial lain dan transfer gagal tidak auto-retry, untuk menghindari salah perangkat.
8. Setelah online, pilih HP → Mirror atau File Explorer. Transfer memakai serial eksplisit: USB atau WiFi, termasuk serial mDNS (_adb-tls-connect._tcp).
9. Bila PC terpisah subnet/VLAN, guest WiFi, AP isolation aktif, atau firewall memblokir discovery, gunakan jaringan lokal tepercaya yang sesuai / port koneksi manual yang memang dapat dijangkau. Jangan membuka ADB ke internet publik.
10. Settings → Mode transfer WiFi: Balanced (default, bersamaan), Transfer Priority (hentikan mirroring WiFi yang terkait sebelum job dan jalankan kembali setelah antrean tuntas), Manual (kontrol sendiri). Mirror yang merekam tidak dihentikan otomatis. Jika mirror gagal berhenti, transfer tidak dimulai. Jika HP offline saat akhir, mirror tidak dapat dijalankan kembali. Tidak ada garansi bandwidth.

## Perlindungan file
Mesin Copy/Move RC1 tidak ditulis ulang; adapter Qt memanggil metode transfer RC1 dengan PaneContext yang disnapshot saat antre. Move memverifikasi SHA-256 seluruh sumber dan hasil sebelum menghapus sumber. Konflik atau verifikasi gagal mempertahankan sumber. File sumber jangan diubah saat Move. Delete permanen meminta konfirmasi dan dibatasi ke path lokal tervalidasi/penyimpanan Android bersama; penghapusan bukan transaksi atomik. Jika operasi gagal di tengah, periksa kedua lokasi, terutama sebelum Retry. Pengujian perangkat nyata tetap diperlukan. Gunakan Copy dahulu pada HP baru.

## Cadangan fitur RC1
Tutup V3, lalu klik `run_legacy.bat` untuk membuka RC1 yang ada dalam paket. Source RC1, tests dan bin asli tetap dipertahankan. Fitur legacy seperti alias/group, profil perangkat/preset/history lebih lengkap, USB→WiFi untuk Android lama, kebijakan konflik alternatif, fitur App Manager seperti force-stop/clear-data/uninstall, belum dipindah ke Qt. Lihat README_RC1.md. Jangan menjalankan kedua UI bersamaan agar operasi transfer/mirror tidak tumpang tindih. V3 masih preview migrasi, bukan pengganti penuh RC1.

## Status pengujian dan build
Lihat TEST_RESULTS_CLEAN.txt untuk hasil tes paket bersih ini. Paket ZIP ini berisi source lengkap V3.2 dan builder single-file yang sudah mencakup perbaikan path resource. Tidak ada EXE MirrorPanel yang dikompilasi di ZIP. Builder menjalankan self-test Windows setelah kompilasi. Uji fisik USB/WiFi, QR, transfer, dan mirroring pada perangkat sendiri tetap diperlukan.

PySide6 (Qt for Python) memiliki ketentuan LGPL/GPL/komersial. Sebelum mendistribusikan aplikasi kepada pihak lain, periksa lisensi seluruh dependensi, termasuk engine dan library. Jalankan versi onefile sebagai user biasa, bukan administrator.

## Git
.gitignore menyaring build cache, virtual environment, output release, log, cache Python, dan file pengaturan/kunci ADB. File engine di bin dipertahankan. Jangan commit data pribadi atau kunci; periksa git status sebelum commit.
