import os
import re
import json
import html
import asyncio
import threading
from datetime import datetime, timedelta, date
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

# ---------- NICHE & QUOTA ----------
NICHE_KEYWORDS = [
    "maison", "cuisine", "beauté", "beaute", "électroménager", "electromenager",
    "déco", "deco", "jardin", "bricolage", "literie", "meuble", "canapé",
    "aspirateur", "robot cuiseur", "cafetière", "parfum", "crème", "soin",
    "cosmétique", "ustensile", "vaisselle", "linge", "rideau", "tapis",
    "lampe", "outil", "jardinage", "barbecue", "piscine", "chauffage",
]
URGENT_KEYWORDS = [
    "flash", "erreur de prix", "erreur prix", "stock limité", "stock limite",
    "jusqu'à épuisement", "vente flash", "prix cassé", "prix casse",
]
QUOTA_MAX_STANDARD = 5
QUOTA_MIN_STANDARD = 3
VALIDITY_HOURS = 4
NIGHT_START = 23  # heure de début stockage nocturne
NIGHT_END   = 7   # heure de fin stockage nocturne (envoi à 8h)
SLOT_MORNING = (8, 10)
SLOT_NOON    = (12, 14)
SLOT_EVENING = (18, 20)
REMINDER_HOUR = 16  # rappel si < 3 deals publiés

PENDING: dict[str, dict] = {}


# ---------- NEON ----------
def db_connect():
    if not DATABASE_URL:
        print("⚠️ DATABASE_URL manquant", flush=True)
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
            cur.execute("""
                CREATE TABLE IF NOT EXISTS daily_stats (
                    date DATE PRIMARY KEY,
                    standard_count INTEGER DEFAULT 0,
                    urgent_count INTEGER DEFAULT 0
                )
            """)
            cur.execute("""
                CREATE TABLE IF NOT EXISTS pending_deals (
                    uid TEXT PRIMARY KEY,
                    deal_data JSONB NOT NULL,
                    created_at TIMESTAMP DEFAULT NOW(),
                    is_urgent BOOLEAN DEFAULT FALSE,
                    message_id BIGINT
                )
            """)
        conn.commit()
        print("✅ Tables Neon prêtes", flush=True)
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
        print(f"⚠️ db_is_seen : {e}", flush=True)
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
        print(f"⚠️ db_mark_seen : {e}", flush=True)
    finally:
        conn.close()


def db_get_today_stats() -> tuple[int, int]:
    """Retourne (standard_count, urgent_count) pour aujourd'hui."""
    conn = db_connect()
    if not conn:
        return 0, 0
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT standard_count, urgent_count FROM daily_stats WHERE date = %s",
                (date.today(),),
            )
            row = cur.fetchone()
            return (row[0], row[1]) if row else (0, 0)
    except Exception as e:
        print(f"⚠️ db_get_today_stats : {e}", flush=True)
        return 0, 0
    finally:
        conn.close()


def db_inc_stat(is_urgent: bool):
    """Incrémente le compteur du jour."""
    conn = db_connect()
    if not conn:
        return
    try:
        with conn.cursor() as cur:
            cur.execute(
                "INSERT INTO daily_stats (date, standard_count, urgent_count) VALUES (%s, %s, %s) "
                "ON CONFLICT (date) DO UPDATE SET "
                "standard_count = daily_stats.standard_count + %s, "
                "urgent_count = daily_stats.urgent_count + %s",
                (date.today(), 0 if is_urgent else 1, 1 if is_urgent else 0,
                 0 if is_urgent else 1, 1 if is_urgent else 0),
            )
        conn.commit()
    except Exception as e:
        print(f"⚠️ db_inc_stat : {e}", flush=True)
    finally:
        conn.close()


def db_save_pending(uid: str, deal: dict, is_urgent: bool):
    conn = db_connect()
    if not conn:
        return
    try:
        with conn.cursor() as cur:
            cur.execute(
                "INSERT INTO pending_deals (uid, deal_data, is_urgent) VALUES (%s, %s, %s) "
                "ON CONFLICT (uid) DO NOTHING",
                (uid, json.dumps(deal), is_urgent),
            )
        conn.commit()
    except Exception as e:
        print(f"⚠️ db_save_pending : {e}", flush=True)
    finally:
        conn.close()


def db_update_pending_msg(uid: str, message_id: int):
    conn = db_connect()
    if not conn:
        return
    try:
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE pending_deals SET message_id = %s WHERE uid = %s",
                (message_id, uid),
            )
        conn.commit()
    except Exception as e:
        print(f"⚠️ db_update_pending_msg : {e}", flush=True)
    finally:
        conn.close()


def db_remove_pending(uid: str):
    conn = db_connect()
    if not conn:
        return
    try:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM pending_deals WHERE uid = %s", (uid,))
        conn.commit()
    except Exception as e:
        print(f"⚠️ db_remove_pending : {e}", flush=True)
    finally:
        conn.close()


def db_get_expired_pending() -> list[dict]:
    """Retourne les deals pending > 4h (à expirer)."""
    conn = db_connect()
    if not conn:
        return []
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT uid, message_id FROM pending_deals WHERE created_at < NOW() - INTERVAL '%s hours'",
                (VALIDITY_HOURS,),
            )
            return [{"uid": r[0], "message_id": r[1]} for r in cur.fetchall()]
    except Exception as e:
        print(f"⚠️ db_get_expired_pending : {e}", flush=True)
        return []
    finally:
        conn.close()


def db_get_pending_deal(uid: str) -> dict | None:
    conn = db_connect()
    if not conn:
        return None
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT deal_data, is_urgent, message_id FROM pending_deals WHERE uid = %s", (uid,))
            row = cur.fetchone()
            if not row:
                return None
            return {"deal": row[0], "is_urgent": row[1], "message_id": row[2]}
    except Exception as e:
        print(f"⚠️ db_get_pending_deal : {e}", flush=True)
        return None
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
        print(f"⚠️ scraping Dealabs : {e}", flush=True)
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
        print(f"⚠️ og:image : {e}", flush=True)
    return None


def matches_niche(deal: dict) -> bool:
    """Vérifie si le deal correspond à la niche Maison/Cuisine/Beauté/..."""
    text = (deal.get("title", "") + " " + deal.get("source_link", "")).lower()
    return any(kw in text for kw in NICHE_KEYWORDS)


def is_urgent(deal: dict) -> bool:
    """Détermine si un deal est urgent."""
    title = deal.get("title", "").lower()
    if any(kw in title for kw in URGENT_KEYWORDS):
        return True
    if deal.get("discount") and deal["discount"] >= 50:
        return True
    return False


def in_slot() -> bool:
    """Vérifie si on est dans un créneau horaire de publication."""
    h = datetime.now().hour
    return (SLOT_MORNING[0] <= h < SLOT_MORNING[1]) or \
           (SLOT_NOON[0] <= h < SLOT_NOON[1]) or \
           (SLOT_EVENING[0] <= h < SLOT_EVENING[1])


def is_night() -> bool:
    h = datetime.now().hour
    return h >= NIGHT_START or h < NIGHT_END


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

        deal = {
            "id": deal_id,
            "title": entry.get("title", "Deal Amazon"),
            "old_price": old_p,
            "price": new_p,
            "discount": discount,
            "affiliate_url": add_affiliate_tag(amazon_url),
            "amazon_url": amazon_url,
            "asin": extract_asin(amazon_url),
            "source_link": entry.get("link", ""),
        }
        if matches_niche(deal):
            deals.append(deal)
    return deals


# ---------- ENVOI DEALS ----------
async def send_deal_to_moderation(context: ContextTypes.DEFAULT_TYPE, deal: dict):
    urgent = is_urgent(deal)
    standard_count, _ = db_get_today_stats()

    # Blocage quota standard (hors urgents)
    if not urgent and standard_count >= QUOTA_MAX_STANDARD:
        print(f"⏸️ Quota standard atteint ({standard_count}/{QUOTA_MAX_STANDARD}), deal ignoré", flush=True)
        return

    # Blocage hors créneaux (sauf urgents)
    if not urgent and not in_slot():
        print(f"⏸️ Hors créneau, deal standard ignoré", flush=True)
        return

    # Stockage nocturne (urgents entre 23h-7h)
    if urgent and is_night():
        uid = f"night-{deal['id'][-8:]}"
        db_mark_seen(deal["id"])
        db_save_pending(uid, deal, True)
        print(f"🌙 Deal urgent stocké pour 8h : {deal['title'][:50]}", flush=True)
        return

    # Envoi normal
    db_mark_seen(deal["id"])
    uid = f"{'u' if urgent else 's'}-{deal['id'][-8:]}"
    db_save_pending(uid, deal, urgent)

    keyboard = InlineKeyboardMarkup([
        [
            InlineKeyboardButton("✅ Publier", callback_data=f"pub:{uid}"),
            InlineKeyboardButton("❌ Rejeter", callback_data=f"rej:{uid}"),
        ]
    ])
    prefix = "⚡ <b>DEAL URGENT</b>\n\n" if urgent else "🆕 <b>Deal en attente</b>\n\n"
    caption = prefix + build_caption(deal)
    image = get_amazon_og_image(deal["amazon_url"])

    try:
        if image:
            msg = await context.bot.send_photo(
                chat_id=MOD_GROUP_ID,
                photo=image,
                caption=caption,
                parse_mode=ParseMode.HTML,
                reply_markup=keyboard,
            )
        else:
            msg = await context.bot.send_message(
                chat_id=MOD_GROUP_ID,
                text=caption,
                parse_mode=ParseMode.HTML,
                reply_markup=keyboard,
            )
        db_update_pending_msg(uid, msg.message_id)
    except Exception as e:
        print(f"⚠️ envoi deal : {e}", flush=True)


# ---------- COMMANDES ----------
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    s, u = db_get_today_stats()
    await update.message.reply_text(
        f"✅ <b>FlashDeal</b> opérationnel !\n\n"
        f"📊 Aujourd'hui : {s} standard, {u} urgent\n"
        f"Quota standard : {s}/{QUOTA_MAX_STANDARD}\n\n"
        f"/scan — scanner maintenant\n"
        f"/test — deal factice\n"
        f"/cancel — vider la file\n"
        f"/help — aide",
        parse_mode=ParseMode.HTML,
    )


async def help_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "📖 <b>Commandes</b>\n\n"
        "/scan — scanne le flux RSS\n"
        "/test — deal factice sur le canal\n"
        "/cancel — vide la file d'attente\n\n"
        "🤖 <b>Auto</b> :\n"
        "• Urgents → immédiat (même la nuit, groupés à 8h)\n"
        "• Standards → créneaux 8-10h, 12-14h, 18-20h\n"
        "• Max 5 standards/jour\n"
        "• Validité 4h (puis ⏰ Expiré)",
        parse_mode=ParseMode.HTML,
    )


async def cancel_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != OWNER_ID:
        return
    PENDING.clear()
    await update.message.reply_text("🗑️ File d'attente vidée.")


async def scan_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != OWNER_ID:
        await update.message.reply_text("⛔ Réservé au propriétaire.")
        return

    await update.message.reply_text("🔎 Scan en cours...")
    deals = parse_feed(RSS_URL)
    if not deals:
        await update.message.reply_text("Aucun nouveau deal dans la niche.")
        return

    sent = 0
    for deal in deals[:10]:
        await send_deal_to_moderation(context, deal)
        sent += 1
    await update.message.reply_text(f"✅ {sent} deal(s) traité(s).")


async def test_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != OWNER_ID:
        return
    fake = {
        "id": "test",
        "title": "Robot cuiseur Moulinex — Test",
        "old_price": "199,99",
        "price": "89,99",
        "discount": 55,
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
    await update.message.reply_text("✅ Deal de test publié.")


# ---------- CALLBACKS ----------
async def on_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    data = query.data
    if ":" not in data:
        return
    action, uid = data.split(":", 1)

    pending = db_get_pending_deal(uid)
    if not pending:
        try:
            await query.message.delete()
        except Exception:
            pass
        return

    deal = pending["deal"]
    is_urg = pending["is_urgent"]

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

            db_inc_stat(is_urg)
            db_remove_pending(uid)
            PENDING.pop(uid, None)

            # Message de félicitations si quota max atteint
            if not is_urg:
                s, _ = db_get_today_stats()
                if s >= QUOTA_MAX_STANDARD:
                    await context.bot.send_message(
                        chat_id=MOD_GROUP_ID,
                        text=f"🎉 <b>Félicitations !</b>\n\nVous avez publié {s} deals aujourd'hui. Quota atteint, reprise demain à 8h.",
                        parse_mode=ParseMode.HTML,
                    )

            # Supprime le message de modération
            try:
                await query.message.delete()
            except Exception:
                pass
        except Exception as e:
            await query.message.reply_text(f"❌ Erreur publication : {e}")

    elif action == "rej":
        db_remove_pending(uid)
        PENDING.pop(uid, None)
        # Suppression immédiate du message rejeté
        try:
            await query.message.delete()
        except Exception:
            pass


# ---------- AUTO-SCAN ----------
async def auto_scan_job(context: ContextTypes.DEFAULT_TYPE):
    print("⏰ AUTO-SCAN démarré", flush=True)
    try:
        # À 8h → débloque les deals stockés la nuit
        if datetime.now().hour == 8:
            await flush_night_deals(context)

        deals = parse_feed(RSS_URL)
        print(f"→ {len(deals)} deal(s) niche trouvé(s)", flush=True)
        for deal in deals[:5]:
            await send_deal_to_moderation(context, deal)
    except Exception as e:
        print(f"❌ auto-scan : {e}", flush=True)


async def flush_night_deals(context: ContextTypes.DEFAULT_TYPE):
    """Envoie en rafale les deals urgents stockés la nuit."""
    conn = db_connect()
    if not conn:
        return
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT uid, deal_data FROM pending_deals WHERE uid LIKE 'night-%'"
            )
            rows = cur.fetchall()
        for uid, deal_data in rows:
            deal = deal_data if isinstance(deal_data, dict) else json.loads(deal_data)
            keyboard = InlineKeyboardMarkup([
                [
                    InlineKeyboardButton("✅ Publier", callback_data=f"pub:{uid}"),
                    InlineKeyboardButton("❌ Rejeter", callback_data=f"rej:{uid}"),
                ]
            ])
            caption = "⚡ <b>DEAL URGENT (nuit)</b>\n\n" + build_caption(deal)
            image = get_amazon_og_image(deal["amazon_url"])
            try:
                if image:
                    msg = await context.bot.send_photo(
                        chat_id=MOD_GROUP_ID,
                        photo=image,
                        caption=caption,
                        parse_mode=ParseMode.HTML,
                        reply_markup=keyboard,
                    )
                else:
                    msg = await context.bot.send_message(
                        chat_id=MOD_GROUP_ID,
                        text=caption,
                        parse_mode=ParseMode.HTML,
                        reply_markup=keyboard,
                    )
                db_update_pending_msg(uid, msg.message_id)
            except Exception as e:
                print(f"⚠️ flush night : {e}", flush=True)
    finally:
        conn.close()


async def expire_job(context: ContextTypes.DEFAULT_TYPE):
    """Expire les deals non validés > 4h."""
    expired = db_get_expired_pending()
    for item in expired:
        uid = item["uid"]
        msg_id = item["message_id"]
        if msg_id:
            try:
                await context.bot.edit_message_caption(
                    chat_id=MOD_GROUP_ID,
                    message_id=msg_id,
                    caption="⏰ <b>Deal expiré</b> (plus de 4h sans validation)",
                    parse_mode=ParseMode.HTML,
                )
            except Exception:
                pass
        db_remove_pending(uid)
        PENDING.pop(uid, None)
    if expired:
        print(f"⏰ {len(expired)} deal(s) expiré(s)", flush=True)


async def reminder_job(context: ContextTypes.DEFAULT_TYPE):
    """Rappel à 16h si < 3 deals publiés."""
    s, _ = db_get_today_stats()
    if s < QUOTA_MIN_STANDARD:
        remaining = QUOTA_MIN_STANDARD - s
        await context.bot.send_message(
            chat_id=MOD_GROUP_ID,
            text=f"⚠️ <b>Rappel</b>\n\nSeulement {s} deal(s) publié(s) aujourd'hui. Objectif : {QUOTA_MIN_STANDARD}. Il manque {remaining} deal(s).",
            parse_mode=ParseMode.HTML,
        )
        # Force un scan de secours
        deals = parse_feed(RSS_URL)
        for deal in deals[:3]:
            await send_deal_to_moderation(context, deal)


# ---------- MAIN ----------
def main():
    threading.Thread(target=run_health_server, daemon=True).start()
    print("🤖 FlashDeal bot en écoute...", flush=True)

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

    if app.job_queue:
        # Auto-scan toutes les 30 min
        app.job_queue.run_repeating(auto_scan_job, interval=SCAN_INTERVAL, first=10)
        # Vérification expiration toutes les 15 min
        app.job_queue.run_repeating(expire_job, interval=900, first=60)
        # Rappel à 16h
        app.job_queue.run_daily(reminder_job, time=datetime.now().replace(hour=REMINDER_HOUR, minute=0, second=0, microsecond=0).time())
        # Flush nocturne à 8h
        app.job_queue.run_daily(flush_night_deals, time=datetime.now().replace(hour=8, minute=0, second=0, microsecond=0).time())
        print("⏰ Jobs programmés : auto-scan 30 min, expiration 15 min, rappel 16h, flush 8h", flush=True)
    else:
        print("⚠️ job_queue indisponible", flush=True)

    app.run_polling()


if __name__ == "__main__":
    main()
