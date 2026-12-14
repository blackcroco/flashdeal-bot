import os
import asyncio
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

from telegram import Update
from telegram.ext import ApplicationBuilder, CommandHandler, ContextTypes

TOKEN        = os.getenv("BOT_TOKEN")
OWNER_ID     = int(os.getenv("OWNER_ID", "0"))
CHANNEL_ID   = os.getenv("CHANNEL_ID", "")
MOD_GROUP_ID = int(os.getenv("MOD_GROUP_ID", "0"))
PORT         = int(os.getenv("PORT", "10000"))


# ---------- Serveur HTTP minimal pour Render ----------
class HealthHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/plain")
        self.end_headers()
        self.wfile.write(b"FlashDeal bot is alive")

    def log_message(self, *args):
        pass


def run_health_server():
    server = HTTPServer(("0.0.0.0", PORT), HealthHandler)
    server.serve_forever()


# ---------- Handlers Telegram ----------
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    chat = update.effective_chat
    await update.message.reply_text(
        f"✅ <b>FlashDeal</b> en ligne !\n\n"
        f"👤 Ton ID : <code>{user.id}</code>\n"
        f"💬 Chat : <code>{chat.id}</code> ({chat.type})",
        parse_mode="HTML",
    )


async def ping(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("🏓 Pong !")


async def whoami(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat = update.effective_chat
    await update.message.reply_text(
        f"💬 <b>Infos de ce chat</b>\n\n"
        f"ID : <code>{chat.id}</code>\n"
        f"Type : <code>{chat.type}</code>\n"
        f"Titre : <b>{chat.title or chat.first_name or '—'}</b>",
        parse_mode="HTML",
    )


async def test_canal(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != OWNER_ID:
        await update.message.reply_text("⛔ Commande réservée au propriétaire.")
        return
    try:
        await context.bot.send_message(
            chat_id=CHANNEL_ID,
            text="🧪 <b>Test FlashDeal</b>\n\nSi tu vois ce message, le bot peut publier sur le canal ✅",
            parse_mode="HTML",
        )
        await update.message.reply_text("✅ Message de test envoyé sur le canal.")
    except Exception as e:
        await update.message.reply_text(f"❌ Erreur : {e}")


async def test_groupe(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != OWNER_ID:
        await update.message.reply_text("⛔ Commande réservée au propriétaire.")
        return
    try:
        await context.bot.send_message(
            chat_id=MOD_GROUP_ID,
            text="🧪 <b>Test modération FlashDeal</b>\n\nSi tu vois ce message, le bot peut écrire dans le groupe ✅",
            parse_mode="HTML",
        )
        await update.message.reply_text("✅ Message de test envoyé dans le groupe.")
    except Exception as e:
        await update.message.reply_text(f"❌ Erreur : {e}")


# ---------- Main ----------
def main():
    # 1) Serveur HTTP pour Render (thread daemon, non bloquant)
    threading.Thread(target=run_health_server, daemon=True).start()

    # 2) Bot Telegram dans le thread principal
    print("🤖 FlashDeal bot en écoute...")
    try:
        # On force une boucle d'événements pour Python 3.14+
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)

        app = ApplicationBuilder().token(TOKEN).build()
        app.add_handler(CommandHandler("start", start))
        app.add_handler(CommandHandler("ping", ping))
        app.add_handler(CommandHandler("whoami", whoami))
        app.add_handler(CommandHandler("test_canal", test_canal))
        app.add_handler(CommandHandler("test_groupe", test_groupe))

        app.run_polling()
    except Exception as e:
        import traceback
        print(f"❌ BOT CRASH: {e}")
        traceback.print_exc()


if __name__ == "__main__":
    main()
