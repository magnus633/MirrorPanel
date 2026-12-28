# MirrorPanel V2.3 RC1
Kandidat rilis Windows berdasarkan MirrorPanel V2.2 RC1 yang sudah diuji pengguna (PC ↔ HP, mirroring, install APK). Paket terpisah; tidak menimpa V2.2.

## Jalankan
1. Ekstrak ZIP lengkap ke folder baru. Buka folder MirrorPanel_2.3_RC1 di VS Code.
2. Python 3.11: `py -3.11 --version`. Jalankan `test.bat` lalu `run.bat` atau `py -3.11 "new mirror.py"`.
3. Uji pakai CHECKLIST_WINDOWS.md dengan file dummy, terutama sebelum penghapusan atau Move.
4. Jika semua lulus, `build.bat`. Jika diperlukan, `py -3.11 -m pip install pyinstaller`.
5. Hasil build: dist/MirrorPanel_V2.3_RC1.exe (one-file, bundling bin/ADB/scrcpy). EXE Windows belum dibangun di lingkungan Linux ini.

## V2.3: File Transfer lebih ringkas
- Antrean/progress dipisah ke jendela non-modal yang muncul saat transfer diajukan. Tombol Proses transfer membukanya kembali. Tutup jendela proses menyembunyikan saja; file manager tetap tersedia. Queue menampilkan nama file, jenis Copy/Move, status, progress, speed dan ETA; double click untuk lokasi dan detail.
- Toolbar Copy/Paste/Refresh/New folder dan bookmark panjang dihapus. Klik kanan daftar file memuat Cut, Copy, Paste, Move/Copy ke panel lain, Rename, Delete, New folder, Refresh.
- Klik daftar file sebelum shortcut: Ctrl+C, Ctrl+X, Ctrl+V, Delete, Ctrl+Shift+N, Ctrl+A, Backspace, F5. Ctrl+C/V di kolom alamat/cari tetap operasi teks biasa.
- Paste mengarah ke panel aktif. Kalau masih di folder asal, paste diarahkan ke panel seberang (kompatibilitas alur V2.2). Untuk memindahkan dalam satu HP, Cut kemudian navigasi folder tujuan dalam panel yang sama, lalu fokus daftar dan Paste. ADB same-device copy/pull/push masih bisa melalui staging PC, bukan rename native.
- Pada jendela sempit panel ditumpuk dan tabel menyesuaikan kolom; dropdown HP yang tidak relevan disembunyikan. Ukuran folder tidak ditampilkan sebagai ukuran seluruh konten tanpa pengukuran.
- **Move memakai SHA-256**: seluruh pohon file/direktori sumber dicatat; transfer dilakukan tanpa overwrite/skip; hasil tujuan dan sumber diperiksa ulang; sumber dihapus hanya setelah seluruh item cocok. Hash tambahan membuat Move lebih lambat daripada Copy, khususnya data game besar. Symlink, junction, special file, Android yang tidak menyediakan hash/readlink yang diperlukan, konflik, file berubah atau verifikasi gagal: operasi ditolak dan sumber dipertahankan. Bila proses penghapusan setelah verifikasi gagal sebagian, beberapa sumber mungkin sudah terhapus; periksa kedua sisi dan detail job. Tidak ada transaksi atomik lintas perangkat; jangan mengubah file secara eksternal selama Move. Cancel saat hash remote bisa harus menunggu perintah hash selesai/timeout (maksimum 30 menit per root); cancel tidak menghentikan tahap penghapusan sumber yang sudah dimulai.
- Delete **permanen** (bukan Recycle Bin), dengan konfirmasi default Tidak, nama item, perangkat dan folder. Android dibatasi shared storage yang canonical path-nya lolos validasi; link/junction lokal/ancestor ditolak. Folder dapat berisi banyak file: uji data dummy terlebih dahulu. Delete/rubah nama/folder baru diblokir saat transfer sedang aktif/antre. Transfer antar jendela file manager diserialisasi untuk mengurangi konflik antar operasi.
- Copy tetap memakai jalur ADB lama dan kebijakan Stop/Skip/Rename file/Overwrite file reguler. Konflik folder tidak digabung otomatis. Tidak ada byte-level resume; retry mengulang job. Copy tidak diberi checksum tambahan.

## Instalasi APK
Tombol Dashboard / App Manager membuka pilihan satu atau banyak APK; jendela progres terpisah (indeterminate saat perintah ADB berjalan; tidak mengarang persen byte), nama APK, perangkat, status tiap file, durasi dan detail respons ADB. Timeout 30 menit per APK. Selesai/Failed/Timeout berbeda; timeout bukan bukti pasti bahwa Android membatalkan instalasi. Periksa aplikasi HP sebelum retry. Install memakai adb install -r (replacement aplikasi ber-signature cocok); tidak melakukan uninstall untuk mengatasi konflik. Tidak mendukung XAPK/APKS/split install sebagai satu paket. Jendela dapat disembunyikan saat running, aplikasi tidak bisa keluar selama install aktif. Log dan optional history menyimpan status tiap APK.

## Wireless ADB
Tombol Wi-Fi ADB di header, atau Perangkat → Pair IP + kode.
1. HP (Android 11+): Developer options → Wireless debugging → Pair device with pairing code.
2. Masukkan IP:port pairing dan 6 digit code.
3. Opsional isi IP:port koneksi dari layar utama Wireless debugging, yang biasanya berbeda dengan port pairing. Jika kosong ADB mencoba auto-discovery; Refresh atau Connect manual jika belum muncul.
4. Setelah online, pilih perangkat → Mulai mirroring.
5. HP lama: USB → Wi-Fi tetap ada (TCP 5555), hanya gunakan jaringan tepercaya.
IP PC dan HP tidak harus sama, tapi harus punya jalur jaringan yang dapat saling menjangkau. Pairing ADB bukan layanan relay internet. Untuk perangkat di jaringan berbeda diperlukan jaringan privat/VPN yang dikonfigurasi dengan aman dan perangkat yang memang mengizinkan koneksi tersebut. Tidak ada VPN bawaan, tunneling, scanning, port forwarding otomatis, atau garansi lintas internet. Jangan expose port ADB publik. Kode pairing tidak disimpan di konfigurasi/history/log; diteruskan ke proses ADB lokal seperti versi asli.

## Fitur V2.2 yang tetap
Dashboard, dark/light, alias/group, profil per HP, mirroring USB/Wi-Fi native window, per-device start/stop, rekam, screenshot, audio, video/crop/orientation, camera, app manager, export APK split jika diizinkan, local history (default off), preset. scrcpy/ADB tetap dibundel, folder selector tidak kembali. Tidak ada Electron atau dependensi GUI tambahan.

## Verifikasi dan batasan
54 unit/mock test lulus di Linux; script hash diuji memakai POSIX shell dengan data dummy. Python compile sukses. X server dummy tidak bisa dibuka, jadi GUI aktual Windows, tata letak saat resize, ADB Android sebenarnya, pairing, remote hash, Delete/Move fisik, timeout APK besar, dan build EXE masih belum diuji di sini. Tes Windows menggunakan dummy sebelum file penting. Tidak ada benchmark CPU/RAM/kecepatan startup V2.3. Format config lama tetap kompatibel; pindahkan file konfigurasi lama hanya setelah backup.
