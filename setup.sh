#!/bin/bash
set -e

echo "📦 Installing dependencies..."

# Nginx
apt update
apt install -y nginx

# ttyd
wget -qO /usr/local/bin/ttyd "https://github.com/tsl0922/ttyd/releases/download/1.7.7/ttyd.x86_64"
chmod +x /usr/local/bin/ttyd

# ngrok
if ! command -v ngrok &>/dev/null; then
    curl -sSL https://bin.equinox.io/c/bNyj1mQVY4c/ngrok-v3-stable-linux-amd64.tgz | tar xz -C /usr/local/bin
fi

# Python deps
pip install --break-system-packages -r requirements.txt

# Start nginx
systemctl enable nginx
systemctl start nginx

echo ""
echo "✅ Done!"
echo ""
echo "Setup ngrok auth (sekali aja):"
echo "  ngrok config add-authtoken YOUR_NGROK_TOKEN"
echo ""
echo "Lalu jalankan:"
echo "  export BOT_TOKEN='token_botfather'"
echo "  export ADMIN_ID='telegram_id_kamu'"
echo "  python bot.py"
