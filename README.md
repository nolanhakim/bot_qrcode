# Telegram QR Bot

Bot Telegram untuk membuat QR dari link, dengan atau tanpa foto di tengah QR.

## Penyiapan

1. Buat bot di Telegram lewat @BotFather dan salin tokennya.
2. Isi `TELEGRAM_BOT_TOKEN` pada file `.env` di folder ini.
3. Dari folder ini, jalankan PowerShell:

```powershell
python -m venv --system-site-packages .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe bot.py
```

Bot berjalan dengan polling, tidak perlu server atau webhook.

## Jalankan dengan Docker

Hentikan bot lokal dulu agar tidak ada dua polling memakai token yang sama.

```powershell
docker build -t telegram-qr-bot .
docker run -d --name telegram-qr-bot --restart unless-stopped --env-file .env telegram-qr-bot
docker logs -f telegram-qr-bot
```

`.env` tidak ikut masuk image; token diberikan lewat `--env-file`. Log dan data rate limit berada di dalam container, jadi hilang saat container dihapus.

Atau jalankan lewat Compose (hentikan container lama dengan nama `telegram-qr-bot` dulu agar tidak bentrok):

```powershell
docker compose up -d --build
docker compose logs -f
```

## Pemakaian

- `/start` atau `/help` — sapaan awal dan tombol “Buat QR” / “Bantuan” / “Hapus QR”. “Hapus QR” menghapus pesan QR lama yang dikirim bot di chat ini (pesan Anda tidak dihapus). Pesan menu bot selalu diedit atau dihapus; pesan Anda dan QR tidak dihapus tanpa menekan tombol itu.
- “Buat QR” menampilkan prompt kirim link dengan tombol “Bantuan” dan “Kembali”; “Bantuan” menampilkan cara pakai.
- `/qr https://contoh.com` atau cukup kirim teks yang berisi link — QR PNG dikirim balik dengan tombol “Unduh” (mengirim file `qr.png`, lalu tombol berganti jadi “Kembali” agar tidak menumpuk dokumen) dan “Kembali” (ke sapaan awal).
- Kirim foto dengan caption berisi link — QR dengan foto tersebut di tengah.

Batas sementara: 5 permintaan per 10 detik per chat; setelah restart, batas dihitung ulang. Saat kena batas, bot menyebut sisa detik tunggu. Link lebih dari ~1200 byte ditolak karena kapasitas QR. `.env` sudah masuk `.gitignore`. Logo dibatasi ~20% lebar QR agar tetap bisa dipindai.
