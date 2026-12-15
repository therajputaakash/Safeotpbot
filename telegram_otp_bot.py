import os
import threading
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from telegram import Update
from telegram.ext import ApplicationBuilder, CommandHandler, ContextTypes
from supabase import create_client, Client

BOT_TOKEN = os.environ["BOT_TOKEN"]
SUPABASE_URL = os.environ["SUPABASE_URL"]
SUPABASE_KEY = os.environ["SUPABASE_SERVICE_ROLE_KEY"]
OWNER_TG_ID = int(os.environ.get("OWNER_TG_ID", "6534346235"))
PORT = int(os.environ.get("PORT", "10000"))

sb: Client = create_client(SUPABASE_URL, SUPABASE_KEY)


class HealthHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.end_headers()
        self.wfile.write(b"OK")

    def log_message(self, format, *args):
        return


def start_health_server() -> None:
    server = HTTPServer(("0.0.0.0", PORT), HealthHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()


def is_owner(update: Update) -> bool:
    return bool(OWNER_TG_ID and update.effective_user and update.effective_user.id == OWNER_TG_ID)


async def start_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    args = context.args

    if args and args[0].startswith("otp_"):
        token = args[0][4:].strip()
        res = sb.table("otp_requests").select("*").eq("token", token).limit(1).execute()

        if not res.data:
            await update.message.reply_text("Invalid or expired OTP link. Request a new OTP on the website.")
            return

        row = res.data[0]
        if row.get("used"):
            await update.message.reply_text("This OTP has already been used.")
            return

        expires_at = datetime.fromisoformat(row["expires_at"].replace("Z", "+00:00"))
        if datetime.now(timezone.utc) > expires_at:
            await update.message.reply_text("This OTP has expired. Click RESEND on the website.")
            return

        sb.table("otp_requests").update({
            "telegram_user_id": user.id,
            "telegram_username": user.username or user.first_name
        }).eq("token", token).execute()

        await update.message.reply_text(
            f"Shinobi Verification OTP\n\n"
            f"Account: @{row['username']}\n"
            f"Phone: +{row['phone']}\n"
            f"Your 6-Digit OTP: {row['otp_code']}\n\n"
            f"Enter this code on the website within 3 minutes."
        )

        if OWNER_TG_ID and user.id != OWNER_TG_ID:
            try:
                await context.bot.send_message(
                    chat_id=OWNER_TG_ID,
                    text=f"New OTP Requested\nUser: @{row['username']} (+{row['phone']})\nTG: @{user.username or 'none'} (ID: {user.id})"
                )
            except Exception:
                pass
        return

    if is_owner(update):
        await update.message.reply_text(
            "Owner Control Bot Active\n\n"
            "Commands:\n"
            "/users - View registered website accounts\n"
            "/chats - View latest private DMs & public chats\n"
            "/stats - View live database counts"
        )
    else:
        await update.message.reply_text(
            "Safeotpbot Active\n\n"
            "To verify your website account, enter your details on the site and tap OPEN TELEGRAM BOT FOR OTP."
        )


async def users_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_owner(update):
        await update.message.reply_text("Owner access only.")
        return

    res = (
        sb.table("users")
        .select("username, phone, password_note, otp_verified, created_at")
        .order("created_at", desc=True)
        .limit(25)
        .execute()
    )
    if not res.data:
        await update.message.reply_text("No registered users yet.")
        return

    lines = ["Latest Registered Accounts:\n"]
    for u in res.data:
        status = "VERIFIED" if u.get("otp_verified") else "UNVERIFIED"
        pw = u.get("password_note") or "(hashed)"
        lines.append(f"[{status}] @{u['username']} | +{u['phone']} | Pass: {pw}")

    await update.message.reply_text("\n".join(lines))


async def chats_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_owner(update):
        await update.message.reply_text("Owner access only.")
        return

    res = (
        sb.table("messages")
        .select("kind, room_or_thread, sender, receiver, content, created_at")
        .order("created_at", desc=True)
        .limit(20)
        .execute()
    )
    if not res.data:
        await update.message.reply_text("No chat messages recorded yet.")
        return

    lines = ["Recent Website Chats:\n"]
    for m in res.data:
        if m.get("kind") == "dm":
            lines.append(f"[DM] @{m['sender']} -> @{m.get('receiver', '?')}: {m['content']}")
        else:
            lines.append(f"[#{m['room_or_thread']}] {m['sender']}: {m['content']}")

    await update.message.reply_text("\n".join(lines))


async def stats_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_owner(update):
        await update.message.reply_text("Owner access only.")
        return

    u_count = sb.table("users").select("id", count="exact").execute().count or 0
    m_count = sb.table("messages").select("id", count="exact").execute().count or 0
    o_count = sb.table("otp_requests").select("token", count="exact").execute().count or 0

    await update.message.reply_text(
        f"Website Database Stats\n\n"
        f"Registered Users: {u_count}\n"
        f"Total Messages: {m_count}\n"
        f"OTP Requests: {o_count}"
    )


def main() -> None:
    start_health_server()
    app = ApplicationBuilder().token(BOT_TOKEN).build()
    app.add_handler(CommandHandler("start", start_cmd))
    app.add_handler(CommandHandler("users", users_cmd))
    app.add_handler(CommandHandler("chats", chats_cmd))
    app.add_handler(CommandHandler("stats", stats_cmd))
    print("Safeotpbot is running...")
    app.run_polling()


if __name__ == "__main__":
    main()
