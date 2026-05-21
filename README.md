# 🖥️ Telegram Terminal Bot (Multi-User)

Bot Telegram = terminal Linux beneran. Multi-user, ga bentrok, setiap user punya session sendiri.

## Setup

```bash
cd /root/terminalbot
chmod +x setup.sh
./setup.sh
```

### Environment Variables
```bash
export BOT_TOKEN="token_dari_botfather"
export SERVER_IP="ip_atau_domain_vps"
export ADMIN_ID="telegram_user_id_admin"
```

### Jalankan
```bash
python bot.py
```

## Sistem User

Setiap pengguna harus didaftarkan oleh admin. Ini mencegah orang random akses terminal.

### Admin Commands:
```
/adduser 123456789 nama    → tambah user
/deluser 123456789         → hapus user
/users                     → list semua user
```

### User Commands:
```
/start     → info
/myid      → lihat user ID
/terminal  → buka web terminal
/close     → tutup web terminal
/reset     → reset shell session
```

## Cara Pakai

### Command biasa (langsung di chat):
```
ls -la
apt install htop
cd /var/log && cat syslog
```

### Interactive (otomatis dapat URL):
```
vim file.txt   → dapat link, buka di browser
ssh user@host  → dapat link, ssh beneran
top            → dapat link, monitoring realtime
```

## Multi-User & Ga Bentrok

- Setiap user punya **shell session sendiri**
- Setiap web terminal punya **port & password unik**
- User A ga bisa akses terminal user B
- Admin manage siapa yang boleh pakai

## Fitur
- ✅ Multi-user dengan sistem registrasi
- ✅ Session terpisah per user (ga bentrok)
- ✅ Auth per web terminal (port + password unik)
- ✅ Command biasa langsung di chat
- ✅ Interactive apps via web terminal (vim, ssh, top, dll)
- ✅ Admin panel (add/remove/list users)
# terminalbot
