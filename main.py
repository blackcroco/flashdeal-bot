import os
import re
import html
import asyncio
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import feedparser
import requests
import psycopg2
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
SCAN_INTERVAL = int(os.getenv("SCAN_INTERVAL", "1800"))
DATABASE_URL  = os.getenv("DATABASE_URL")

PENDING: dict[str, dict] = {}


# ---------- NEON (PostgreSQL) ----------
def db_connect():
    if not DATABASE_URL:
        print("⚠️ DATABASE_URL manquant — persistance désactivée", flush=True)
        return None
    try:
        return psycopg2.connect(DATABASE_URL, sslmode="require")
    except Exception as e:
        print(f"⚠️ Erreur connexion Neon : {e}", flush=True)
        return None


def db_init():
    conn = db_connect()
    if not conn:
        return
    try:
        with conn.cursor() as cur:
            cur.execute("""
                CREATE TABLE IF NOT EXISTS seen_deals (
                    deal_id TEXT PRIMARY KEY,
                    created_at TIMESTAMP DEFAULT NOW()
                )
            """)
        conn.commit()
        print("✅ Table seen_deals prête (Neon)", flush=True)
    except Exception as e:
        print(f"⚠️ Erreur init Neon : {e}", flush=True)
    finally:
        conn.close()


def db_is_seen(deal_id: str) -> bool:
    conn = db_connect()
    if not conn:
        return False
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT 1 FROM seen_deals WHERE deal_id = %s", (deal_id,))
            return cur.fetchone() is not None
    except Exception as e:
        print(f"⚠️ Erreur db_is_seen : {e}", flush=True)
        return False
    finally:
        conn.close()


def db_mark_seen(deal_id: str):
    conn = db_connect()
    if not conn:
        return
    try:
        with conn.cursor() as cur:
            cur.execute(
                "INSERT INTO seen_deals (deal_id) VALUES (%s) ON CONFLICT DO NOTHING",
                (deal_id,),
            )
        conn.commit()
    except Exception as e:
        print(f"⚠️ Erreur db_mark_seen : {e}", flush=True)
    finally:
        conn.close()


# ---------- SERVEUR HTTP ----------
class HealthHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/plain")
        self.end_headers()
        self.wfile.write(b"FlashDeal bot is alive")

    def do_HEAD(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/plain")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, *args):
        pass


def run_health_server():
    server = HTTPServer(("0.0.0.0", PORT), HealthHandler)
    server.serve_forever()


# ---------- HELPERS ----------
def add_affiliate_tag(url: str) -> str:
    if "amazon." not in url:
        return url
    url = re.sub(r"([?&])tag=[^&]*", r"\1", url).rstrip("?&")
    sep = "&" if "?" in url else "?"
    return f"{url}{sep}tag={AFFILIATE_TAG}"


def extract_amazon_link(entry) -> str | None:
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


def extract_prices_from_text(text: str) -> tuple[str | None, str | None]:
    prices = re.findall(r"(\d+[.,]\d{2})\s*€", text)
    if len(prices) >= 2:
        return prices[0].replace(".", ","), prices[1].replace(".", ",")
    if len(prices) == 1:
        return None, prices[0].replace(".", ",")
    return None, None


def scrape_dealabs_prices(url: str) -> tuple[str | None, str | None]:
    if "dealabs.com" not in url:
        return None, None
    try:
        r = requests.get(url, timeout=10, headers={"User-Agent": "Mozilla/5.0"})
        if r.status_code != 200:
            return None, None
        soup = BeautifulSoup(r.text, "lxml")
        og = soup.find("meta", attrs={"property": "og:description"})
        if og and og.get("content"):
            old_p, new_p = extract_prices_from_text(og["content"])
            if new_p:
                return old_p, new_p
        text = soup.get_text(" ", strip=True)
        return extract_prices_from_text(text)
    except Exception as e:
        print(f"⚠️ Erreur scraping Dealabs: {e}", flush=True)
        return None, None


def extract_asin(url: str) -> str:
    m = re.search(r"/(?:dp|gp/product)/([A-Z0-9]{10})", url)
    return m.group(1) if m else ""


def get_amazon_og_image(amazon_url: str) -> str | None:
    try:
        r = requests.get(amazon_url, timeout=10, headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"
        })
        if r.status_code != 200:
            return None
        soup = BeautifulSoup(r.text, "lxml")
        og = soup.find("meta", attrs={"property": "og:image"})
        if og and og.get("content"):
            return og["content"]
    except Exception as e:
        print(f"⚠️ Erreur og:image Amazon: {e}", flush=True)
    return None


def build_caption(deal: dict) -> str:
    title = html.escape(deal["title"][:200])
    lines = [f"🔥 <b>{title}</b>", ""]
    if deal.get("old_price"):
        lines.append(f"<s>{deal['old_price']} €</s>")
    if deal.get("price"):
        lines.append(f"💰 <b>{deal['price']} €</b>")
    if deal.get("discount"):
        lines.append(f"📉 <b>-{deal['discount']}%</b>")
    if deal.get("price") or deal.get("old_price"):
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
        if db_is_seen(deal_id):
            continue

        old_p, new_p = extract_prices_from_text(
            f"{entry.get('title','')} {entry.get('summary','')}"
        )
        if not new_p:
            old_p, new_p = scrape_dealabs_prices(entry.get("link", ""))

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
            "amazon_url": amazon_url,
            "asin": extract_asin(amazon_url),
            "source_link": entry.get("link", ""),
        })
    return deals


# ---------- ENVOI DEALS ----------
async def send_deal_to_moderation(context: ContextTypes.DEFAULT_TYPE, deal: dict):
    db_mark_seen(deal["id"])

    uid = f"{len(PENDING)+1}-{deal['id'][-6:]}"
    PENDING[uid] = deal

    keyboard = InlineKeyboardMarkup([
        [
            InlineKeyboardButton("✅ Publier", callback_data=f"pub:{uid}"),
            InlineKeyboardButton("❌ Rejeter", callback_data=f"rej:{uid}"),
        ]
    ])
    caption = "🆕 <b>Deal en attente</b>\n\n" + build_caption(deal)
    image = get_amazon_og_image(deal["amazon_url"])

    try:
        if image:
            await context.bot.send_photo(
                chat_id=MOD_GROUP_ID,
                photo=image,
                caption=caption,
                parse_mode=ParseMode.HTML,
                reply_markup=keyboard,
            )
        else:
            await context.bot.send_message(
                chat_id=MOD_GROUP_ID,
                text=caption,
                parse_mode=ParseMode.HTML,
                reply_markup=keyboard,
            )
    except Exception as e:
        print(f"⚠️ Erreur envoi deal modération: {e}", flush=True)


# ---------- COMMANDES ----------
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "✅ <b>FlashDeal</b> opérationnel !\n\n"
        "/scan — scanner le flux RSS maintenant\n"
        "/test — deal factice sur le canal\n"
        "/cancel — vider la file d'attente\n"
        "/help — aide",
        parse_mode=ParseMode.HTML,
    )


async def help_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "📖 <b>Commandes</b>\n\n"
        "/scan — scanne le flux RSS et envoie les deals dans le groupe de modération\n"
        "/test — envoie un deal factice sur le canal\n"
        "/cancel — vide la file d'attente\n\n"
        "🤖 <b>Auto-scan</b> : toutes les 30 minutes automatiquement.\n"
        "Chaque deal arrive dans le groupe avec ✅ / ❌.",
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
        await update.message.reply_text("Aucun nouveau deal Amazon trouvé.")
        return

    sent = 0
    for deal in deals[:10]:
        await send_deal_to_moderation(context, deal)
        sent += 1

    await update.message.reply_text(f"✅ {sent} deal(s) envoyé(s) dans le groupe.")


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
        "amazon_url": "https://www.amazon.fr/dp/B000TEST00",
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


# ---------- CALLBACKS ----------
async def on_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    data = query.data
    if ":" not in data:
        return
    action, uid = data.split(":", 1)
    deal = PENDING.get(uid)
    if not deal:
        if query.message.photo:
            await query.edit_message_caption("⚠️ Deal introuvable (déjà traité ?).")
        else:
            await query.edit_message_text("⚠️ Deal introuvable (déjà traité ?).")
        return

    if action == "pub":
        caption = build_caption(deal)
        image = get_amazon_og_image(deal["amazon_url"])
        try:
            if image:
                await context.bot.send_photo(
                    chat_id=CHANNEL_ID,
                    photo=image,
                    caption=caption,
                    parse_mode=ParseMode.HTML,
                    reply_markup=build_keyboard(deal),
                )
            else:
                await context.bot.send_message(
                    chat_id=CHANNEL_ID,
                    text=caption,
                    parse_mode=ParseMode.HTML,
                    reply_markup=build_keyboard(deal),
                )
            if query.message.photo:
                await query.edit_message_caption("✅ Publié sur le canal.", parse_mode=ParseMode.HTML)
            else:
                await query.edit_message_text("✅ Publié sur le canal.", parse_mode=ParseMode.HTML)
        except Exception as e:
            if query.message.photo:
                await query.edit_message_caption(f"❌ Erreur publication : {e}")
            else:
                await query.edit_message_text(f"❌ Erreur publication : {e}")
        finally:
            PENDING.pop(uid, None)

    elif action == "rej":
        PENDING.pop(uid, None)
        if query.message.photo:
            await query.edit_message_caption("❌ Deal rejeté.")
        else:
            await query.edit_message_text("❌ Deal rejeté.")


# ---------- AUTO-SCAN ----------
async def auto_scan_job(context: ContextTypes.DEFAULT_TYPE):
    print("⏰ AUTO-SCAN démarré", flush=True)
    try:
        deals = parse_feed(RSS_URL)
        print(f"→ {len(deals)} nouveau(x) deal(s) trouvé(s)", flush=True)
        for deal in deals[:5]:
            await send_deal_to_moderation(context, deal)
    except Exception as e:
        print(f"❌ Erreur auto-scan : {e}", flush=True)


# ---------- MAIN ----------
def main():
    threading.Thread(target=run_health_server, daemon=True).start()
    print("🤖 FlashDeal bot en écoute...", flush=True)

    # ✅ Initialisation Neon au démarrage
    db_init()

    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)

    app = ApplicationBuilder().token(TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("help", help_cmd))
    app.add_handler(CommandHandler("scan", scan_cmd))
    app.add_handler(CommandHandler("test", test_cmd))
    app.add_handler(CommandHandler("cancel", cancel_cmd))
    app.add_handler(CallbackQueryHandler(on_callback))

    # ⏰ Auto-scan : premier dans 10 sec, puis toutes les 30 min
    if app.job_queue:
        app.job_queue.run_repeating(
            auto_scan_job,
            interval=SCAN_INTERVAL,
            first=10,
        )
        print(f"⏰ Auto-scan programmé : 1er dans 10 sec, puis toutes les {SCAN_INTERVAL//60} min", flush=True)
    else:
        print("⚠️ job_queue indisponible — auto-scan désactivé", flush=True)

    app.run_polling()


if __name__ == "__main__":
    main()
