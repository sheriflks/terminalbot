import os
import asyncio
import signal
import secrets
import subprocess
import json
import hmac
import hashlib
import time
import socket
from urllib.parse import parse_qs, unquote

from aiohttp import web
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup, WebAppInfo
from telegram.ext import Application, CommandHandler, MessageHandler, filters, ContextTypes

TOKEN = os.environ.get("BOT_TOKEN", "")
ADMIN_ID = os.environ.get("ADMIN_ID", "")
SERVER_URL = os.environ.get("SERVER_URL", "https://sherifsi.dev")
USERS_FILE = "/root/terminalbot/users.json"
DOMAIN = "sherifsi.dev"
TTYD_BASE_PORT = 7681

INTERACTIVE_CMDS = {"vim", "vi", "nano", "top", "htop", "ssh", "tmux", "screen",
                    "less", "more", "man", "watch", "nmon", "mc", "cfdisk",
                    "fdisk", "mysql", "psql", "python", "python3", "node",
                    "irb", "bash", "sh", "zsh", "fish"}

user_shells = {}
user_ttyd = {}  # uid -> {proc, port, path}
port_counter = TTYD_BASE_PORT


# === User Management ===

def load_users() -> dict:
    if os.path.exists(USERS_FILE):
        with open(USERS_FILE) as f:
            return json.load(f)
    return {}


def save_users(users: dict):
    with open(USERS_FILE, "w") as f:
        json.dump(users, f, indent=2)


def is_registered(uid: int) -> bool:
    return str(uid) in load_users()


def is_admin(uid: int) -> bool:
    return str(uid) == ADMIN_ID


def register_user(uid: int, username: str):
    users = load_users()
    sandbox_user = f"user{secrets.token_hex(3)}"
    sandbox_pass = secrets.token_urlsafe(8)
    user_dir = f"/opt/sandbox/users/{uid}"
    os.makedirs(user_dir, exist_ok=True)
    users[str(uid)] = {
        "username": username,
        "sandbox_user": sandbox_user,
        "sandbox_pass": sandbox_pass,
    }
    save_users(users)


def get_user_creds(uid: int) -> dict | None:
    users = load_users()
    return users.get(str(uid))


def remove_user(uid: int):
    users = load_users()
    users.pop(str(uid), None)
    save_users(users)


# === Telegram WebApp initData Validation ===

def validate_init_data(init_data: str) -> dict | None:
    """Validate Telegram WebApp initData. Returns user dict or None."""
    if not init_data or not TOKEN:
        return None
    parsed = parse_qs(init_data)
    check_hash = parsed.get("hash", [None])[0]
    if not check_hash:
        return None

    # Build data-check-string
    items = []
    for key, val in sorted(parse_qs(init_data, keep_blank_values=True).items()):
        if key != "hash":
            items.append(f"{key}={val[0]}")
    data_check_string = "\n".join(items)

    # Validate
    secret_key = hmac.new(b"WebAppData", TOKEN.encode(), hashlib.sha256).digest()
    computed = hmac.new(secret_key, data_check_string.encode(), hashlib.sha256).hexdigest()

    if not hmac.compare_digest(computed, check_hash):
        return None

    # Check auth_date not too old (5 min)
    auth_date = int(parsed.get("auth_date", [0])[0])
    if abs(time.time() - auth_date) > 300:
        return None

    user_data = parsed.get("user", [None])[0]
    if user_data:
        return json.loads(unquote(user_data))
    return None


# === ttyd Management ===

def spawn_ttyd(uid: int) -> dict:
    global port_counter

    # Reuse existing if alive
    if uid in user_ttyd:
        info = user_ttyd[uid]
        if info["proc"].poll() is None:
            return info

    port = port_counter
    port_counter += 1
    path = secrets.token_urlsafe(12)

    proc = subprocess.Popen([
        "ttyd", "-p", str(port), "-b", f"/{path}/",
        "--writable", "/opt/sandbox/sandbox.sh", f"/opt/sandbox/users/{uid}"
    ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    # Wait for ttyd ready
    for _ in range(30):
        try:
            s = socket.create_connection(("127.0.0.1", port), timeout=0.1)
            s.close()
            break
        except (ConnectionRefusedError, OSError):
            time.sleep(0.1)

    user_ttyd[uid] = {"proc": proc, "port": port, "path": path}
    print(f"[SPAWN] uid={uid} port={port} path={path}")
    update_nginx()
    return user_ttyd[uid]


def kill_ttyd(uid: int):
    if uid in user_ttyd:
        try:
            user_ttyd[uid]["proc"].kill()
        except:
            pass
        del user_ttyd[uid]
        # Unmount sandbox
        merged = f"/opt/sandbox/users/{uid}/merged"
        for mp in [f"{merged}/dev/pts", f"{merged}/dev", f"{merged}/proc", f"{merged}/tmp", f"{merged}/etc/resolv.conf"]:
            subprocess.run(["umount", "-l", mp], capture_output=True)
        subprocess.run(["umount", "-l", merged], capture_output=True)
        update_nginx()


def update_nginx():
    """Regenerate nginx config for ttyd proxying, preserving SSL."""
    print(f"[NGINX] updating, user_ttyd has {len(user_ttyd)} entries")
    locations = ""
    for uid, info in user_ttyd.items():
        path = info["path"]
        port = info["port"]
        locations += f"""
    location /{path}/ {{
        proxy_pass http://127.0.0.1:{port}/{path}/;
        proxy_http_version 1.1;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection "upgrade";
        proxy_set_header Host $host;
    }}
"""
    conf = f"""server {{
    server_name {DOMAIN};

    location ~ ^/terminal/?$ {{
        root /var/www/html;
        try_files /terminal/index.html =404;
    }}

    location /api/ {{
        proxy_pass http://127.0.0.1:7000/api/;
        proxy_set_header Host $host;
    }}
{locations}
    location / {{
        return 404;
    }}

    listen [::]:443 ssl ipv6only=on;
    listen 443 ssl;
    ssl_certificate /etc/letsencrypt/live/{DOMAIN}/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/{DOMAIN}/privkey.pem;
    include /etc/letsencrypt/options-ssl-nginx.conf;
    ssl_dhparam /etc/letsencrypt/ssl-dhparams.pem;
}}
server {{
    if ($host = {DOMAIN}) {{
        return 301 https://$host$request_uri;
    }}
    listen 80;
    listen [::]:80;
    server_name {DOMAIN};
    return 404;
}}
"""
    os.makedirs("/etc/nginx/conf.d", exist_ok=True)
    with open("/etc/nginx/conf.d/terminal.conf", "w") as f:
        f.write(conf)
    subprocess.run(["nginx", "-s", "reload"], capture_output=True)
    time.sleep(0.5)


# === Web API (aiohttp) ===

async def handle_terminal_api(request):
    """POST /api/terminal - validate initData, spawn ttyd, return URL."""
    try:
        body = await request.json()
    except:
        return web.json_response({"error": "bad request"}, status=400)

    init_data = body.get("initData", "")
    print(f"[API] initData received, len={len(init_data)}")
    user = validate_init_data(init_data)
    if not user:
        print(f"[API] auth failed")
        return web.json_response({"error": "auth failed"}, status=403)

    uid = user["id"]
    if not is_registered(uid):
        return web.json_response({"error": "not registered, ask admin"}, status=403)

    info = spawn_ttyd(uid)
    url = f"{SERVER_URL}/{info['path']}/"
    return web.json_response({"url": url})


async def start_web_server():
    app = web.Application()
    app.router.add_post("/api/terminal", handle_terminal_api)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 7000, reuse_address=True)
    await site.start()
    print("🌐 Web API running on :7000")


# === Shell ===

def is_interactive(cmd: str) -> bool:
    first_word = cmd.strip().split()[0] if cmd.strip() else ""
    if first_word in ("sudo", "env"):
        parts = cmd.strip().split()
        first_word = parts[1] if len(parts) > 1 else ""
    return first_word in INTERACTIVE_CMDS


async def get_shell(uid: int):
    if uid in user_shells:
        proc = user_shells[uid]
        if proc.returncode is None:
            return proc
    proc = await asyncio.create_subprocess_exec(
        "/bin/bash", "--norc", "--noprofile",
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
        env={**os.environ, "DEBIAN_FRONTEND": "noninteractive", "TERM": "dumb"},
        preexec_fn=os.setsid
    )
    user_shells[uid] = proc
    return proc


async def exec_in_shell(uid: int, cmd: str) -> str:
    shell = await get_shell(uid)
    marker = f"__END_{uid}_{secrets.token_hex(4)}__"
    full_cmd = f"{cmd}\necho \"{marker}$?\"\n"
    shell.stdin.write(full_cmd.encode())
    await shell.stdin.drain()

    output_lines = []
    try:
        while True:
            line = await asyncio.wait_for(shell.stdout.readline(), timeout=120)
            if not line:
                break
            decoded = line.decode("utf-8", errors="replace")
            if marker in decoded:
                break
            output_lines.append(decoded)
    except asyncio.TimeoutError:
        try:
            os.killpg(os.getpgid(shell.pid), signal.SIGINT)
        except:
            pass
        return "⏰ Timeout (120s)."

    return "".join(output_lines).strip() or "(no output)"


# === Bot Handlers ===

async def start_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    if not is_registered(uid) and not is_admin(uid):
        await update.message.reply_text("❌ Akses ditolak. Minta admin untuk /adduser")
        return
    if is_admin(uid) and not is_registered(uid):
        register_user(uid, update.effective_user.first_name or "admin")
    await update.message.reply_text(
        "🖥️ Terminal Bot\n\n"
        "Ketik command langsung di chat.\n"
        "/terminal — buka web terminal\n"
        "/close — tutup terminal\n"
        "/reset — reset shell\n"
        "/myid — user ID"
    )


async def open_terminal(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    if not is_registered(uid):
        await update.message.reply_text("❌ Akses ditolak.")
        return
    creds = get_user_creds(uid)
    url = f"{SERVER_URL}/terminal"
    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton("🖥️ Open Terminal", web_app=WebAppInfo(url=url))]
    ])
    text = (
        f"🖥️ Terminal Sandbox\n\n"
        f"User: <code>{creds['sandbox_user']}</code>\n"
        f"Pass: <code>{creds['sandbox_pass']}</code>\n\n"
        f"Kamu root di sandbox, tapi terisolasi dari VPS asli."
    )
    await update.message.reply_text(text, parse_mode="HTML", reply_markup=keyboard)


async def close_terminal(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    if uid in user_ttyd:
        kill_ttyd(uid)
        await update.message.reply_text("✅ Terminal ditutup.")
    else:
        await update.message.reply_text("Ga ada terminal aktif.")


async def reset(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    if uid in user_shells:
        try:
            user_shells[uid].kill()
        except:
            pass
        del user_shells[uid]
    await update.message.reply_text("🔄 Shell reset.")


async def myid(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(f"<code>{update.effective_user.id}</code>", parse_mode="HTML")


async def adduser(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        return
    if not context.args:
        return await update.message.reply_text("/adduser <id> [name]")
    register_user(int(context.args[0]), context.args[1] if len(context.args) > 1 else "user")
    await update.message.reply_text(f"✅ {context.args[0]} added")


async def deluser(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        return
    if not context.args:
        return await update.message.reply_text("/deluser <id>")
    remove_user(int(context.args[0]))
    await update.message.reply_text("✅ removed")


async def listusers(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        return
    users = load_users()
    if not users:
        return await update.message.reply_text("No users.")
    text = "👥 Users:\n" + "\n".join(f"• {uid} — {i.get('username')}" for uid, i in users.items())
    await update.message.reply_text(text)


async def run_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    if not is_registered(uid):
        return
    cmd = update.message.text

    if is_interactive(cmd):
        url = f"{SERVER_URL}/terminal"
        keyboard = InlineKeyboardMarkup([
            [InlineKeyboardButton(f"🖥️ {cmd.split()[0]}", web_app=WebAppInfo(url=url))]
        ])
        await update.message.reply_text(f"Interactive: buka terminal", reply_markup=keyboard)
        return

    output = await exec_in_shell(uid, cmd)
    text = output if len(output) <= 4000 else output[:4000] + "\n..."
    await update.message.reply_text(f"<pre>{escape_html(text)}</pre>", parse_mode="HTML")


def escape_html(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


# === Main ===

async def post_init(app):
    await start_web_server()


def main():
    subprocess.run(["pkill", "-9", "ttyd"], capture_output=True)
    app = Application.builder().token(TOKEN).post_init(post_init).build()
    app.add_handler(CommandHandler("start", start_cmd))
    app.add_handler(CommandHandler("terminal", open_terminal))
    app.add_handler(CommandHandler("close", close_terminal))
    app.add_handler(CommandHandler("reset", reset))
    app.add_handler(CommandHandler("myid", myid))
    app.add_handler(CommandHandler("adduser", adduser))
    app.add_handler(CommandHandler("deluser", deluser))
    app.add_handler(CommandHandler("users", listusers))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, run_command))
    print("🤖 Terminal bot running...")
    app.run_polling()


if __name__ == "__main__":
    main()
