import os
import re
import html
import asyncio
import threading
from datetime import datetime
from http.server import BaseHTTPRequestHandler, HTTPServer

import feedparser
from bs4 import BeautifulSoup
from telegram import (
    Update,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
)
from telegram.constants import ParseMode
from telegram.ext import (
    ApplicationBuilder,
    CommandHandler,
    CallbackQueryHandler,
    ContextTypes,
)

# ---------- CONFIG ----------
TOKEN         = os.getenv("BOT_TOKEN")
OWNER_ID      = int(os.getenv("OWNER_ID", "0"))
CHANNEL_ID    = os.getenv("CHANNEL_ID", "")
MOD_GROUP_ID  = int(os.getenv("MOD_GROUP_ID", "0"))
AFFILIATE_TAG = os.getenv("AFFILIATE_TAG", "blackcroco-21")
RSS_URL       = os.getenv("RSS_URL", "https://www.dealabs.com/rss/nouveaux")
PORT          = int(os.getenv("PORT", "10000"))

# Cache anti-doublon (mémoire — perdu au redémarrage, à migrer vers DB plus tard)
SEEN_DEALS: set[str] = set()
# Deals en attente de validation : {uid: deal_dict}
PENDING: dict[str, dict] = {}


# ---------- SERVEUR HTTP (pour Render) ----------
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


# ---------- HELPERS DEALS ----------
def add_affiliate_tag(url: str) -> str:
    """Ajoute (ou remplace) le tag d'affiliation Amazon dans une URL."""
    if "amazon." not in url:
        return url
    url = re.sub(r"([?&])tag=[^&]*", r"\1", url).rstrip("?&")
    sep = "&" if "?" in url else "?"
    return f"{url}{sep}tag={AFFILIATE_TAG}"


def extract_amazon_link(entry) -> str | None:
    """Cherche un lien Amazon dans une entrée RSS Dealabs."""
    link = entry.get("link", "")
    if "amazon." in link:
        return link
    content = entry.get("summary", "") or ""
    soup = BeautifulSoup(content, "html.parser")
    for a in soup.find_all("a", href=True):
        if "amazon." in a["href"]:
            return a["href"]
    m = re.search(r"https?://[^\s\"']*amazon\.[^\s\"']*", content)
    return m.group(0) if m else None


def extract_prices(entry) -> tuple[str | None, str | None]:
    """Essaie d'extraire ancien/nouveau prix depuis titre ou résumé."""
    text = f"{entry.get('title','')} {entry.get('summary','')}"
    prices = re.findall(r"(\d+[.,]\d{2})\s*€", text)
    if len(prices) >= 2:
        return prices[0].replace(".", ","), prices[1].replace(".", ",")
    if len(prices) == 1:
        return None, prices[0].replace(".", ",")
    return None, None


def extract_asin(url: str) -> str:
    m = re.search(r"/(?:dp|gp/product)/([A-Z0-9]{10})", url)
    return m.group(1) if m else ""


def build_caption(deal: dict) -> str:
    title = html.escape(deal["title"][:200])
    lines = [f"🔥 <b>{title}</b>", ""]
    if deal.get("old_price"):
        lines.append(f"~~{deal['old_price']} €~~")
    if deal.get("price"):
        lines.append(f"💰 <b>{deal['price']} €</b>")
    if deal.get("discount"):
        lines.append(f"📉 <b>-{deal['discount']}%</b>")
    lines.append("")
    lines.append(f"🔗 <a href='{deal['affiliate_url']}'>Voir sur Amazon</a>")
    return "\n".join(lines)


def build_keyboard(deal: dict) -> InlineKeyboardMarkup:
    buttons = [
        [InlineKeyboardButton("🛒 Voir sur Amazon", url=deal["affiliate_url"])],
    ]
    if deal.get("asin"):
        buttons.append([
            InlineKeyboardButton(
                "📊 Historique prix",
                url=f"https://keepa.com/#!product/1-{deal['asin']}",
            )
        ])
    return InlineKeyboardMarkup(buttons)


def parse_feed(url: str) -> list[dict]:
    feed = feedparser.parse(url)
    deals = []
    for entry in feed.entries:
        amazon_url = extract_amazon_link(entry)
        if not amazon_url:
            continue
        deal_id = entry.get("id") or entry.get("link", "")
        if deal_id in SEEN_DEALS:
            continue
        old_p, new_p = extract_prices(entry)
        discount = None
        if old_p and new_p:
            try:
                o = float(old_p.replace(",", "."))
                n = float(new_p.replace(",", "."))
                if o > n:
                    discount = round((1 - n / o) * 100)
            except ValueError:
                pass
        deals.append({
            "id": deal_id,
            "title": entry.get("title", "Deal Amazon"),
            "old_price": old_p,
            "price": new_p,
            "discount": discount,
            "affiliate_url": add_affiliate_tag(amazon_url),
            "asin": extract_asin(amazon_url),
            "source_link": entry.get("link", ""),
        })
    return deals


# ---------- COMMANDES ----------
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "✅ <b>FlashDeal</b> opérationnel !\n\n"
        "/scan — scanner le flux RSS Dealabs maintenant\n"
        "/test — envoyer un deal de test sur le canal\n"
        "/cancel — vider la file d'attente\n"
        "/help — aide",
        parse_mode=ParseMode.HTML,
    )


async def help_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "📖 <b>Commandes</b>\n\n"
        "/scan — scanne le flux RSS et envoie les nouveaux deals dans le groupe de modération\n"
        "/test — envoie un deal factice sur le canal pour tester le rendu\n"
        "/cancel — vide la file d'attente\n\n"
        "Chaque deal arrive dans le groupe avec ✅ Publier / ❌ Rejeter.",
        parse_mode=ParseMode.HTML,
    )


async def cancel_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != OWNER_ID:
        return
    PENDING.clear()
    await update.message.reply_text("🗑️ File d'attente vidée.")


async def scan_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != OWNER_ID:
        await update.message.reply_text("⛔ Commande réservée au propriétaire.")
        return

    await update.message.reply_text("🔎 Scan du flux en cours...")
    deals = parse_feed(RSS_URL)

    if not deals:
        await update.message.reply_text(
            "Aucun nouveau deal Amazon trouvé dans le flux.\n"
            "(Astuce : le flux Dealabs ne contient pas toujours de lien Amazon direct — "
            "on améliorera ça plus tard.)"
        )
        return

    sent = 0
    for deal in deals[:10]:
        SEEN_DEALS.add(deal["id"])
        uid = f"{len(PENDING)+1}-{deal['id'][-6:]}"
        PENDING[uid] = deal

        keyboard = InlineKeyboardMarkup([
            [
                InlineKeyboardButton("✅ Publier", callback_data=f"pub:{uid}"),
                InlineKeyboardButton("❌ Rejeter", callback_data=f"rej:{uid}"),
            ]
        ])
        try:
            await context.bot.send_message(
                chat_id=MOD_GROUP_ID,
                text="🆕 <b>Deal en attente</b>\n\n" + build_caption(deal),
                parse_mode=ParseMode.HTML,
                reply_markup=keyboard,
            )
            sent += 1
        except Exception as e:
            await update.message.reply_text(f"❌ Erreur envoi modération : {e}")

    await update.message.reply_text(f"✅ {sent} deal(s) envoyé(s) dans le groupe de modération.")


async def test_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != OWNER_ID:
        return
    fake = {
        "id": "test",
        "title": "Casque Bluetooth XYZ — Réduction 45%",
        "old_price": "99,99",
        "price": "54,99",
        "discount": 45,
        "affiliate_url": f"https://www.amazon.fr/dp/B000TEST00?tag={AFFILIATE_TAG}",
        "asin": "B000TEST00",
        "source_link": "#",
    }
    await context.bot.send_message(
        chat_id=CHANNEL_ID,
        text=build_caption(fake),
        parse_mode=ParseMode.HTML,
        reply_markup=build_keyboard(fake),
    )
    await update.message.reply_text("✅ Deal de test publié sur le canal.")


# ---------- CALLBACKS (boutons ✅ / ❌) ----------
async def on_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    data = query.data
    if ":" not in data:
        return
    action, uid = data.split(":", 1)
    deal = PENDING.get(uid)
    if not deal:
        await query.edit_message_text("⚠️ Deal introuvable (déjà traité ?).")
        return

    if action == "pub":
        try:
            await context.bot.send_message(
                chat_id=CHANNEL_ID,
                text=build_caption(deal),
                parse_mode=ParseMode.HTML,
                reply_markup=build_keyboard(deal),
            )
            await query.edit_message_text(
                f"✅ Publié sur le canal\n\n" + build_caption(deal),
                parse_mode=ParseMode.HTML,
                reply_markup=None,
            )
        except Exception as e:
            await query.edit_message_text(f"❌ Erreur publication : {e}")
        finally:
            PENDING.pop(uid, None)

    elif action == "rej":
        PENDING.pop(uid, None)
        await query.edit_message_text("❌ Deal rejeté.")


# ---------- MAIN ----------
def main():
    threading.Thread(target=run_health_server, daemon=True).start()
    print("🤖 FlashDeal bot en écoute...")

    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)

    app = ApplicationBuilder().token(TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("help", help_cmd))
    app.add_handler(CommandHandler("scan", scan_cmd))
    app.add_handler(CommandHandler("test", test_cmd))
    app.add_handler(CommandHandler("cancel", cancel_cmd))
    app.add_handler(CallbackQueryHandler(on_callback))

    app.run_polling()


if __name__ == "__main__":
    main()
