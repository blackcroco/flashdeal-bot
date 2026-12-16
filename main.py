import os
import io
import base64
import re
import json
import html
import warnings
import asyncio
import threading
from datetime import datetime, timedelta, date
from zoneinfo import ZoneInfo
from http.server import BaseHTTPRequestHandler, HTTPServer

import feedparser
import requests
import psycopg2
from bs4 import BeautifulSoup
from PIL import Image, ImageDraw, ImageFont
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

warnings.filterwarnings("ignore", category=UserWarning, module="bs4")

PARIS_TZ = ZoneInfo("Europe/Paris")

# ---------- CONFIG ----------
TOKEN         = os.getenv("BOT_TOKEN")
OWNER_ID      = int(os.getenv("OWNER_ID", "0"))
CHANNEL_ID    = os.getenv("CHANNEL_ID", "")
MOD_GROUP_ID  = int(os.getenv("MOD_GROUP_ID", "0"))
AFFILIATE_TAG = os.getenv("AFFILIATE_TAG", "blackcroco-21")
PORT          = int(os.getenv("PORT", "10000"))
SCAN_INTERVAL = int(os.getenv("SCAN_INTERVAL", "1800"))
DATABASE_URL  = os.getenv("DATABASE_URL")
IG_USER_ID    = os.getenv("IG_USER_ID", "")
IG_ACCESS_TOKEN = os.getenv("IG_ACCESS_TOKEN", "")
IG_GRAPH_URL  = "https://graph.facebook.com/v21.0"
FB_PAGE_ID    = os.getenv("FB_PAGE_ID", "")
FB_PAGE_TOKEN = os.getenv("FB_PAGE_TOKEN", "")
FB_GRAPH_URL  = "https://graph.facebook.com/v21.0"

SITE_URL      = "https://flashdeal-bot.onrender.com/deals"
TELEGRAM_URL  = "https://t.me/FlashDealFr"
FACEBOOK_URL  = "https://www.facebook.com/share/1CYYxkb98K/"
INSTAGRAM_URL = "https://www.instagram.com/flashdeal.officiel"

LOGO_URL   = "https://raw.githubusercontent.com/blackcroco/flashdeal-bot/main/IMG_20261214_113559_632.jpg"
BANNER_URL = "https://raw.githubusercontent.com/blackcroco/flashdeal-bot/main/Banner.jpg"

RSS_URLS = [
    os.getenv("RSS_URL", "https://www.dealabs.com/rss/nouveaux"),
    "https://www.dealabs.com/rss/tendance",
]

NICHE_KEYWORDS = [
    "maison", "déco", "deco", "décoration", "decoration", "intérieur", "interieur",
    "meuble", "canapé", "canape", "fauteuil", "chaise", "table", "commode",
    "armoire", "étagère", "etagere", "literie", "matelas", "oreiller", "couette",
    "rideau", "tapis", "lampe", "luminaire", "miroir", "cadre",
    "cuisine", "ustensile", "vaisselle", "casserole", "poêle", "poele",
    "cafetière", "cafetiere", "robot cuiseur", "robot pâtissier", "mixeur",
    "blender", "four", "micro-onde", "frigo", "réfrigérateur", "refrigerateur",
    "lave-vaisselle", "lave-linge", "aspirateur", "électroménager", "electromenager",
    "bouilloire", "grille-pain", "friteuse", "airfryer",
    "beauté", "beaute", "parfum", "crème", "creme", "soin", "cosmétique", "cosmetique",
    "shampoing", "cheveux", "maquillage", "skincare", "sérum", "serum",
    "jardin", "jardinage", "bricolage", "outil", "outillage", "barbecue",
    "piscine", "tondeuse", "arrosage", "potager", "chauffage", "radiateur",
    "perceuse", "visseuse", "scie", "ponceuse", "échelle", "echelle",
    "multimètre", "multimetre", "pince", "mesure", "boulonneuse",
]
BLACKLIST_KEYWORDS = [
    "blu-ray", "blu ray", "bluray", "dvd", "cd audio", "vinyle", "vinyl", "album",
    "livre", "roman", "manga", "comic", "bd ",
    "jeu vidéo", "jeu video", "console", "manette", "ps5", "ps4", "ps3",
    "xbox", "nintendo", "switch", "gta", "call of duty", "fifa", "jeu pc",
    "jeu switch", "jeu xbox", "jeu playstation",
    "film", "série tv", "coffret collector",
]
URGENT_KEYWORDS = [
    "flash", "erreur de prix", "erreur prix", "stock limité", "stock limite",
    "jusqu'à épuisement", "vente flash", "prix cassé", "prix casse",
]
QUOTA_MAX_STANDARD = 5
QUOTA_MIN_STANDARD = 3
VALIDITY_HOURS = 4
NIGHT_START = 23
NIGHT_END   = 7
SLOT_MORNING = (8, 10)
SLOT_NOON    = (12, 14)
SLOT_EVENING = (18, 20)
REMINDER_HOUR = 16
SITE_MAX_AGE_DAYS = 7

PENDING: dict[str, dict] = {}

def paris_now() -> datetime:
    return datetime.now(PARIS_TZ)

def paris_today() -> date:
    return datetime.now(PARIS_TZ).date()

def humanize_age(dt) -> str:
    if not dt: return ""
    try:
        now = paris_now().replace(tzinfo=None)
        delta = now - dt
        seconds = int(delta.total_seconds())
        if seconds < 60: return "à l'instant"
        if seconds < 3600: return f"il y a {seconds // 60} min"
        if seconds < 86400: return f"il y a {seconds // 3600}h"
        return f"il y a {seconds // 86400}j"
    except Exception: return ""

def time_remaining(published_at) -> str:
    """Retourne 'Expire dans 3h' ou 'Expire dans 2h30' selon le temps restant."""
    if not published_at: return ""
    try:
        now = paris_now().replace(tzinfo=None)
        expire_at = published_at + timedelta(hours=VALIDITY_HOURS)
        delta = expire_at - now
        seconds = int(delta.total_seconds())
        if seconds <= 0: return "Expiré"
        if seconds < 3600:
            return f"Expire dans {seconds // 60} min"
        h = seconds // 3600
        m = (seconds % 3600) // 60
        return f"Expire dans {h}h" if m == 0 else f"Expire dans {h}h{m:02d}"
    except Exception: return ""

def deal_score(deal: dict) -> tuple[str, str]:
    """Retourne (emoji, label) selon la remise : HOT / WARM / COOL."""
    d = deal.get("discount")
    if d and d >= 50: return ("🔥", "HOT")
    if d and d >= 30: return ("⚡", "WARM")
    return ("✅", "COOL")

def deal_category(deal: dict) -> str:
    """Catégorie thématique dominante du deal."""
    text = (deal.get("title", "") or "").lower()
    cats = [
        ("Cuisine", ["cuisine", "casserole", "poêle", "poele", "cafetière", "cafetiere", "robot cuiseur", "mixeur", "blender", "ustensile", "vaisselle", "four", "micro-onde", "friteuse", "airfryer", "bouilloire", "grille-pain"]),
        ("Beauté", ["beauté", "beaute", "parfum", "crème", "creme", "soin", "cosmétique", "cosmetique", "shampoing", "cheveux", "maquillage", "skincare", "sérum", "serum"]),
        ("Électroménager", ["électroménager", "electromenager", "frigo", "réfrigérateur", "refrigerateur", "lave-vaisselle", "lave-linge", "aspirateur", "robot pâtissier"]),
        ("Jardin", ["jardin", "jardinage", "arrosage", "potager", "tondeuse", "barbecue", "piscine", "chauffage", "radiateur"]),
        ("Bricolage", ["bricolage", "outil", "outillage", "perceuse", "visseuse", "scie", "ponceuse", "échelle", "echelle", "multimètre", "multimetre", "pince", "mesure", "boulonneuse"]),
        ("Déco", ["déco", "deco", "décoration", "decoration", "lampe", "luminaire", "tapis", "rideau", "cadre", "miroir"]),
    ]
    for cat, kws in cats:
        if any(kw in text for kw in kws): return cat
    return "Maison"

# ---------- NEON ----------
def db_connect():
    if not DATABASE_URL:
        print("⚠️ DATABASE_URL manquant", flush=True); return None
    try: return psycopg2.connect(DATABASE_URL, sslmode="require")
    except Exception as e:
        print(f"⚠️ Erreur connexion Neon : {e}", flush=True); return None

def db_init():
    conn = db_connect()
    if not conn: return
    try:
        with conn.cursor() as cur:
            cur.execute("""CREATE TABLE IF NOT EXISTS seen_deals (deal_id TEXT PRIMARY KEY, created_at TIMESTAMP DEFAULT NOW())""")
            cur.execute("""CREATE TABLE IF NOT EXISTS daily_stats (date DATE PRIMARY KEY, standard_count INTEGER DEFAULT 0, urgent_count INTEGER DEFAULT 0)""")
            cur.execute("""CREATE TABLE IF NOT EXISTS pending_deals (uid TEXT PRIMARY KEY, deal_data JSONB NOT NULL, created_at TIMESTAMP DEFAULT NOW(), is_urgent BOOLEAN DEFAULT FALSE, message_id BIGINT)""")
            cur.execute("""CREATE TABLE IF NOT EXISTS published_deals (id SERIAL PRIMARY KEY, deal_id TEXT UNIQUE, title TEXT NOT NULL, price TEXT, old_price TEXT, discount INTEGER, affiliate_url TEXT NOT NULL, amazon_url TEXT, asin TEXT, image_url TEXT, published_at TIMESTAMP DEFAULT NOW())""")
            cur.execute("""CREATE INDEX IF NOT EXISTS idx_published_at ON published_deals(published_at DESC)""")
        conn.commit()
        print("✅ Tables Neon prêtes", flush=True)
    except Exception as e: print(f"⚠️ Erreur init Neon : {e}", flush=True)
    finally: conn.close()

def db_is_seen(deal_id: str) -> bool:
    conn = db_connect()
    if not conn: return False
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT 1 FROM seen_deals WHERE deal_id = %s", (deal_id,))
            return cur.fetchone() is not None
    except Exception: return False
    finally: conn.close()

def db_mark_seen(deal_id: str):
    conn = db_connect()
    if not conn: return
    try:
        with conn.cursor() as cur:
            cur.execute("INSERT INTO seen_deals (deal_id) VALUES (%s) ON CONFLICT DO NOTHING", (deal_id,))
        conn.commit()
    except Exception: pass
    finally: conn.close()

def db_get_today_stats() -> tuple[int, int]:
    conn = db_connect()
    if not conn: return 0, 0
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT standard_count, urgent_count FROM daily_stats WHERE date = %s", (paris_today(),))
            row = cur.fetchone()
            return (row[0], row[1]) if row else (0, 0)
    except Exception: return 0, 0
    finally: conn.close()

def db_inc_stat(is_urgent: bool):
    conn = db_connect()
    if not conn: return
    try:
        with conn.cursor() as cur:
            cur.execute("INSERT INTO daily_stats (date, standard_count, urgent_count) VALUES (%s, %s, %s) ON CONFLICT (date) DO UPDATE SET standard_count = daily_stats.standard_count + %s, urgent_count = daily_stats.urgent_count + %s", (paris_today(), 0 if is_urgent else 1, 1 if is_urgent else 0, 0 if is_urgent else 1, 1 if is_urgent else 0))
        conn.commit()
    except Exception: pass
    finally: conn.close()

def db_save_pending(uid: str, deal: dict, is_urgent: bool):
    conn = db_connect()
    if not conn: return
    try:
        with conn.cursor() as cur:
            cur.execute("INSERT INTO pending_deals (uid, deal_data, is_urgent) VALUES (%s, %s, %s) ON CONFLICT (uid) DO NOTHING", (uid, json.dumps(deal), is_urgent))
        conn.commit()
    except Exception: pass
    finally: conn.close()

def db_update_pending_msg(uid: str, message_id: int):
    conn = db_connect()
    if not conn: return
    try:
        with conn.cursor() as cur:
            cur.execute("UPDATE pending_deals SET message_id = %s WHERE uid = %s", (message_id, uid))
        conn.commit()
    except Exception: pass
    finally: conn.close()

def db_remove_pending(uid: str):
    conn = db_connect()
    if not conn: return
    try:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM pending_deals WHERE uid = %s", (uid,))
        conn.commit()
    except Exception: pass
    finally: conn.close()

def db_get_expired_pending() -> list[dict]:
    conn = db_connect()
    if not conn: return []
    try:
        with conn.cursor() as cur:
            cutoff = paris_now().replace(tzinfo=None) - timedelta(hours=VALIDITY_HOURS)
            cur.execute("SELECT uid, message_id FROM pending_deals WHERE created_at < %s", (cutoff,))
            return [{"uid": r[0], "message_id": r[1]} for r in cur.fetchall()]
    except Exception as e:
        print(f"⚠️ db_get_expired : {e}", flush=True); return []
    finally: conn.close()

def db_get_pending_deal(uid: str) -> dict | None:
    conn = db_connect()
    if not conn: return None
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT deal_data, is_urgent, message_id FROM pending_deals WHERE uid = %s", (uid,))
            row = cur.fetchone()
            if not row: return None
            return {"deal": row[0], "is_urgent": row[1], "message_id": row[2]}
    except Exception: return None
    finally: conn.close()

def db_save_published(deal: dict, image_url: str | None):
    conn = db_connect()
    if not conn: return
    try:
        with conn.cursor() as cur:
            cur.execute("INSERT INTO published_deals (deal_id, title, price, old_price, discount, affiliate_url, amazon_url, asin, image_url) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) ON CONFLICT (deal_id) DO UPDATE SET title = EXCLUDED.title, price = EXCLUDED.price, old_price = EXCLUDED.old_price, discount = EXCLUDED.discount, image_url = EXCLUDED.image_url", (deal["id"], deal["title"], deal.get("price"), deal.get("old_price"), deal.get("discount"), deal["affiliate_url"], deal.get("amazon_url"), deal.get("asin"), image_url))
        conn.commit()
    except Exception as e: print(f"⚠️ db_save_published : {e}", flush=True)
    finally: conn.close()

def db_get_published(limit: int = 100) -> list[dict]:
    conn = db_connect()
    if not conn: return []
    try:
        with conn.cursor() as cur:
            cutoff = paris_now().replace(tzinfo=None) - timedelta(days=SITE_MAX_AGE_DAYS)
            cur.execute("SELECT deal_id, title, price, old_price, discount, affiliate_url, amazon_url, asin, image_url, published_at FROM published_deals WHERE published_at > %s ORDER BY published_at DESC LIMIT %s", (cutoff, limit))
            rows = cur.fetchall()
            return [{"deal_id": r[0], "title": r[1], "price": r[2], "old_price": r[3], "discount": r[4], "affiliate_url": r[5], "amazon_url": r[6], "asin": r[7], "image_url": r[8], "published_at": r[9]} for r in rows]
    except Exception as e:
        print(f"⚠️ db_get_published : {e}", flush=True); return []
    finally: conn.close()

# ---------- HELPERS PANIER & KEEPA ----------
def build_cart_url(asin: str, amazon_url: str = "") -> str:
    if not asin: return ""
    m = re.search(r"amazon\.([a-z.]+)", amazon_url or "")
    domain = f"amazon.{m.group(1)}" if m else "amazon.fr"
    return f"https://www.{domain}/gp/aws/cart/add.html?ASIN.1={asin}&Quantity.1=1&tag={AFFILIATE_TAG}"

def build_keepa_url(asin: str, amazon_url: str = "") -> str:
    if not asin: return ""
    domain = "fr"
    m = re.search(r"amazon\.([a-z.]+)", amazon_url or "")
    if m: domain = m.group(1)
    mapping = {"fr": "1", "com": "1", "be": "1", "co.uk": "2", "uk": "2", "de": "3", "it": "4", "es": "5", "ca": "6"}
    keepa_code = mapping.get(domain, "1")
    return f"https://keepa.com/#!product/{keepa_code}-{asin}"

# ---------- IMAGE COMPOSITE ----------
def _get_font(size: int):
    try: return ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", size)
    except Exception:
        try: return ImageFont.truetype("DejaVuSans-Bold.ttf", size)
        except Exception: return ImageFont.load_default()

def _get_font_regular(size: int):
    try: return ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", size)
    except Exception:
        try: return ImageFont.truetype("DejaVuSans.ttf", size)
        except Exception: return ImageFont.load_default()

def _truncate_text(draw, text, font, max_width):
    if draw.textlength(text, font=font) <= max_width: return text
    while len(text) > 3 and draw.textlength(text + "…", font=font) > max_width:
        text = text[:-1]
    return text + "…"

def create_deal_image(amazon_image_url: str, deal: dict, remaining_str: str = "") -> str | None:
    """
    Image composite v2:
    - Bandeau orange (110px) : prix barré rouge + prix promo blanc + économie
    - Bandeau bleu remise (encadré) : -X%
    - Badge "✓ Vérifié FlashDeal" en haut à gauche
    - Compte à rebours en bas du bandeau
    - Image Amazon au centre
    - Titre court en bas
    """
    if not amazon_image_url: return None
    try:
        r = requests.get(amazon_image_url, timeout=10, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"})
        if r.status_code != 200: return None
        img = Image.open(io.BytesIO(r.content)).convert("RGB")
        img.thumbnail((800, 700), Image.LANCZOS)
        W, H = 800, 1000
        canvas = Image.new("RGB", (W, H), (255, 255, 255))
        # Zone image : 800 x 700 à partir de y=180
        x = (W - img.width) // 2
        y = 180 + (700 - img.height) // 2
        canvas.paste(img, (x, y))
        draw = ImageDraw.Draw(canvas)
        title = deal.get("title", "Deal Amazon")
        price = deal.get("price", "")
        old_price = deal.get("old_price", "")
        discount = deal.get("discount")
        # ---------- BANDEAU TOP (180px) ----------
        draw.rectangle([0, 0, W, 180], fill=(255, 107, 53))
        # Badge Vérifié en haut à gauche
        badge_text = "✓ Vérifié FlashDeal"
        font_badge = _get_font(20)
        bw = draw.textlength(badge_text, font=font_badge) + 24
        draw.rounded_rectangle([16, 12, 16 + bw, 46], radius=8, fill=(0, 0, 0))
        draw.text((28, 17), badge_text, font=font_badge, fill=(255, 255, 255))
        # Compte à rebours en haut à droite
        if remaining_str:
            font_cd = _get_font(22)
            cd_w = draw.textlength(remaining_str, font=font_cd) + 20
            draw.rounded_rectangle([W - cd_w - 16, 12, W - 16, 46], radius=8, fill=(31, 111, 235))
            draw.text((W - cd_w - 6, 16), remaining_str, font=font_cd, fill=(255, 255, 255))
        # Prix barré (à gauche, sous le badge)
        font_old = _get_font(26)
        font_promo = _get_font(48)
        font_econ = _get_font(22)
        font_discount = _get_font(34)
        text_old_y = 60
        if old_price:
            text_old = f"{old_price} €"
            draw.text((24, text_old_y), text_old, font=font_old, fill=(255, 255, 255))
            bbox = draw.textbbox((24, text_old_y), text_old, font=font_old)
            draw.line([(bbox[0], (bbox[1] + bbox[3]) // 2), (bbox[2], (bbox[1] + bbox[3]) // 2)], fill=(255, 0, 0), width=3)
        if price:
            draw.text((24, 95), f"{price} €", font=font_promo, fill=(255, 255, 255))
        # Économie
        if old_price and price:
            try:
                o = float(old_price.replace(",", "."))
                n = float(price.replace(",", "."))
                econ = o - n
                if econ > 0:
                    econ_text = f"Économisez {econ:.2f} €".replace(".", ",")
                    draw.text((24, 148), econ_text, font=font_econ, fill=(255, 255, 255))
            except ValueError: pass
        # Encadré remise à droite
        if discount:
            box_w, box_h = 200, 80
            bx = W - box_w - 24
            by = 60
            draw.rounded_rectangle([bx, by, bx + box_w, by + box_h], radius=12, fill=(31, 111, 235))
            text = f"-{discount}%"
            tw = draw.textlength(text, font=font_discount)
            draw.text((bx + (box_w - tw) // 2, by + 16), text, font=font_discount, fill=(255, 255, 255))
        # ---------- BANDEAU BAS (titre) ----------
        draw.rectangle([0, H - 120, W, H], fill=(255, 255, 255))
        font_title = _get_font_regular(26)
        title_short = _truncate_text(draw, title, font_title, W - 40)
        tw = draw.textlength(title_short, font=font_title)
        draw.text(((W - tw) // 2, H - 60), title_short, font=font_title, fill=(29, 29, 31))
        buf = io.BytesIO()
        canvas.save(buf, format="PNG", optimize=True)
        b64 = base64.b64encode(buf.getvalue()).decode("ascii")
        return f"data:image/png;base64,{b64}"
    except Exception as e:
        print(f"⚠️ create_deal_image : {e}", flush=True); return None

# ---------- CAPTIONS & RÉSEAUX ----------
def get_hashtags(title: str) -> str:
    title_lower = title.lower()
    hashtags = ["#bonplan", "#dealdujour", "#flashdeal", "#promo", "#bonsplans"]
    if any(w in title_lower for w in ["cuisine", "casserole", "poêle", "robot", "cafetière", "ustensile", "vaisselle"]): hashtags += ["#cuisine", "#cuisson", "#ustensiles", "#cuisinemaison"]
    if any(w in title_lower for w in ["maison", "déco", "lampe", "tapis", "rideau", "meuble", "literie", "canapé"]): hashtags += ["#maison", "#deco", "#decoration", "#interieur"]
    if any(w in title_lower for w in ["beauté", "beaute", "parfum", "crème", "soin", "cosmétique", "cheveux"]): hashtags += ["#beaute", "#cosmetique", "#soin", "#skincare"]
    if any(w in title_lower for w in ["aspirateur", "électroménager", "electromenager", "frigo", "lave", "micro-onde"]): hashtags += ["#electromenager", "#electro"]
    if any(w in title_lower for w in ["jardin", "outil", "barbecue", "piscine", "tondeuse"]): hashtags += ["#jardin", "#jardinage", "#bricolage"]
    return " ".join(hashtags[:15])

def build_social_caption(deal: dict, platform: str = "instagram") -> str:
    title = deal["title"][:200]
    emoji, label = deal_score(deal)
    lines = [f"{emoji} {title} [{label}]", ""]
    if deal.get("old_price"): lines.append(f"~~{deal['old_price']} €~~")
    if deal.get("price"): lines.append(f"💰 {deal['price']} €")
    if deal.get("discount"): lines.append(f"📉 -{deal['discount']}%")
    if deal.get("old_price") and deal.get("price"):
        try:
            econ = float(deal["old_price"].replace(",", ".")) - float(deal["price"].replace(",", "."))
            if econ > 0: lines.append(f"💸 Économisez {econ:.2f} €".replace(".", ","))
        except ValueError: pass
    lines.append("")
    if platform == "facebook":
        lines.append(f"🛒 Voir tous les deals : {SITE_URL}")
        lines.append(f"📸 Insta : {INSTAGRAM_URL}")
        lines.append(f"📢 Telegram : {TELEGRAM_URL}")
    else:
        lines.append("🔗 Lien en bio pour en profiter !")
    lines.append("")
    lines.append(get_hashtags(title))
    return "\n".join(lines)

def publish_to_instagram(deal: dict, image_url: str | None) -> bool:
    if not IG_USER_ID or not IG_ACCESS_TOKEN: return False
    if not image_url: return False
    caption = build_social_caption(deal, platform="instagram")
    try:
        r1 = requests.post(f"{IG_GRAPH_URL}/{IG_USER_ID}/media", data={"image_url": image_url, "caption": caption, "access_token": IG_ACCESS_TOKEN}, timeout=20)
        data1 = r1.json()
        if "id" not in data1:
            print(f"⚠️ Erreur container IG : {data1}", flush=True); return False
        container_id = data1["id"]
        r2 = requests.post(f"{IG_GRAPH_URL}/{IG_USER_ID}/media_publish", data={"creation_id": container_id, "access_token": IG_ACCESS_TOKEN}, timeout=20)
        data2 = r2.json()
        if "id" in data2:
            print(f"✅ Publié sur Instagram : {data2['id']}", flush=True); return True
        print(f"⚠️ Erreur publish IG : {data2}", flush=True); return False
    except Exception as e:
        print(f"⚠️ Exception Instagram : {e}", flush=True); return False

def publish_to_facebook(deal: dict, image_url: str | None) -> bool:
    if not FB_PAGE_ID or not FB_PAGE_TOKEN: return False
    caption = build_social_caption(deal, platform="facebook")
    try:
        if image_url:
            r = requests.post(f"{FB_GRAPH_URL}/{FB_PAGE_ID}/photos", data={"url": image_url, "caption": caption, "access_token": FB_PAGE_TOKEN}, timeout=20)
            data = r.json()
            if "id" in data:
                print(f"✅ Publié sur Facebook (photo) : {data['id']}", flush=True); return True
            print(f"⚠️ Facebook /photos échoué : {data} — fallback /feed", flush=True)
        r = requests.post(f"{FB_GRAPH_URL}/{FB_PAGE_ID}/feed", data={"message": caption, "access_token": FB_PAGE_TOKEN}, timeout=20)
        data = r.json()
        if "id" in data:
            print(f"✅ Publié sur Facebook (texte) : {data['id']}", flush=True); return True
        print(f"⚠️ Erreur publish FB : status={r.status_code} data={data}", flush=True); return False
    except Exception as e:
        print(f"⚠️ Exception Facebook : {e}", flush=True); return False

def publish_to_instagram_banner(caption: str) -> bool:
    if not IG_USER_ID or not IG_ACCESS_TOKEN: return False
    try:
        r1 = requests.post(f"{IG_GRAPH_URL}/{IG_USER_ID}/media", data={"image_url": BANNER_URL, "caption": caption, "access_token": IG_ACCESS_TOKEN}, timeout=20)
        data1 = r1.json()
        if "id" not in data1:
            print(f"⚠️ Erreur container IG banner : {data1}", flush=True); return False
        container_id = data1["id"]
        r2 = requests.post(f"{IG_GRAPH_URL}/{IG_USER_ID}/media_publish", data={"creation_id": container_id, "access_token": IG_ACCESS_TOKEN}, timeout=20)
        data2 = r2.json()
        if "id" in data2:
            print(f"✅ Banner publié sur Instagram : {data2['id']}", flush=True); return True
        print(f"⚠️ Erreur publish IG banner : {data2}", flush=True); return False
    except Exception as e:
        print(f"⚠️ Exception IG banner : {e}", flush=True); return False

def publish_to_facebook_banner(caption: str) -> bool:
    if not FB_PAGE_ID or not FB_PAGE_TOKEN: return False
    try:
        r = requests.post(f"{FB_GRAPH_URL}/{FB_PAGE_ID}/photos", data={"url": BANNER_URL, "caption": caption, "access_token": FB_PAGE_TOKEN}, timeout=20)
        data = r.json()
        if "id" in data:
            print(f"✅ Banner publié sur Facebook : {data['id']}", flush=True); return True
        print(f"⚠️ Erreur FB banner : {data}", flush=True); return False
    except Exception as e:
        print(f"⚠️ Exception FB banner : {e}", flush=True); return False

# ---------- SERVEUR HTTP ----------
class HealthHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        ua = self.headers.get("User-Agent", "") or ""
        if "UptimeRobot" in ua:
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.end_headers()
            self.wfile.write(b"FlashDeal bot is alive")
            return
        self._serve_deals_page()

    def do_HEAD(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/plain")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, *args):
        pass

    def _serve_deals_page(self):
        deals = db_get_published(100)
        # Filtres thématiques + score
        categories_set = sorted(set(deal_category(d) for d in deals))
        deals_html = ""
        if not deals:
            deals_html = '<div class="empty"><p>🔥 Aucun deal publié pour l\'instant.</p><p>Revenez dans quelques heures !</p></div>'
        else:
            for d in deals:
                img = d.get("image_url") or ""
                title = html.escape(d.get("title", ""))
                price = d.get("price") or ""
                old_price = d.get("old_price") or ""
                discount = d.get("discount")
                url = d.get("affiliate_url", "#")
                asin = d.get("asin") or ""
                amazon_url = d.get("amazon_url") or ""
                cart_url = build_cart_url(asin, amazon_url)
                keepa_url = build_keepa_url(asin, amazon_url)
                age_str = humanize_age(d.get("published_at"))
                cat = deal_category(d)
                emoji, label = deal_score(d)
                price_block = ""
                if old_price: price_block += f'<span class="old-price">{old_price} €</span> '
                if price: price_block += f'<span class="price">{price} €</span>'
                if discount: price_block += f' <span class="discount">-{discount}%</span>'
                econ_block = ""
                if old_price and price:
                    try:
                        econ = float(old_price.replace(",", ".")) - float(price.replace(",", "."))
                        if econ > 0: econ_block = f'<span class="econ">💸 Économisez {econ:.2f} €</span>'.replace(".", ",")
                    except ValueError: pass
                cart_btn = f'<a href="{cart_url}" target="_blank" rel="noopener" class="btn-cart">🛒 Ajouter au panier</a>' if cart_url else ""
                keepa_btn = f'<a href="{keepa_url}" target="_blank" rel="noopener" class="btn-keepa">📊 Historique prix</a>' if keepa_url else ""
                buy_btn = f'<a href="{url}" target="_blank" rel="noopener" class="btn-buy">🛒 Achat direct</a>'
                deals_html += f"""
                <div class="deal" data-cat="{cat}" data-score="{label}">
                    {f'<img src="{img}" alt="produit" loading="lazy">' if img else ''}
                    <div class="deal-body">
                        <div class="deal-badges"><span class="badge-score">{emoji} {label}</span><span class="badge-cat">{cat}</span></div>
                        <h2>{title}</h2>
                        <div class="price-row">{price_block} {econ_block}</div>
                        <div class="btn-row">
                            <a href="{url}" target="_blank" rel="noopener" class="btn-amazon">👀 Voir le deal</a>
                            {buy_btn}
                            {cart_btn}
                            {keepa_btn}
                        </div>
                        <div class="date">🕐 {age_str}</div>
                    </div>
                </div>
                """
        # Filtres
        filter_btns = '<button class="filter-btn active" data-filter="all">Tous</button>'
        for cat in categories_set:
            filter_btns += f'<button class="filter-btn" data-filter="{cat}">{cat}</button>'
        page = f"""<!DOCTYPE html>
<html lang="fr">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>FlashDeal — Bons plans</title>
<meta property="og:title" content="FlashDeal — Bons plans Amazon">
<meta property="og:description" content="Maison • Cuisine • Beauté • Électroménager — Les meilleurs bons plans vérifiés chaque jour.">
<meta property="og:image" content="{BANNER_URL}">
<meta property="og:url" content="{SITE_URL}">
<meta property="og:type" content="website">
<link rel="icon" href="{LOGO_URL}">
<style>
    * {{ box-sizing: border-box; margin: 0; padding: 0; }}
    body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; background: #f5f5f7; color: #1d1d1f; line-height: 1.5; }}
    header {{ background: linear-gradient(135deg, #ff6b35, #f7931e); color: white; padding: 25px 20px 20px; text-align: center; }}
    .logo {{ height: 80px; width: auto; margin: 0 auto 10px; display: block; border-radius: 12px; background: white; padding: 5px; box-shadow: 0 4px 12px rgba(0,0,0,0.15); }}
    header h1 {{ font-size: 1.8em; margin-bottom: 5px; display: flex; align-items: center; justify-content: center; gap: 8px; }}
    header h1 .bolt {{ font-size: 1.2em; filter: drop-shadow(0 0 6px rgba(255,255,0,0.7)); }}
    header .niche {{ font-size: 0.9em; opacity: 0.95; margin-bottom: 4px; }}
    header p.tagline {{ font-size: 0.85em; opacity: 0.95; font-style: italic; }}
    .container {{ max-width: 800px; margin: 20px auto; padding: 0 15px; }}
    .filters {{ display: flex; gap: 8px; flex-wrap: wrap; margin-bottom: 16px; }}
    .filter-btn {{ padding: 6px 14px; border-radius: 20px; border: 1px solid #ddd; background: white; color: #555; font-size: 13px; cursor: pointer; }}
    .filter-btn.active {{ background: #ff6b35; color: white; border-color: #ff6b35; }}
    .deal {{ background: white; border-radius: 12px; overflow: hidden; margin-bottom: 20px; box-shadow: 0 2px 8px rgba(0,0,0,0.08); display: flex; flex-direction: column; }}
    .deal img {{ width: 100%; max-height: 500px; object-fit: contain; background: #fafafa; }}
    .deal-body {{ padding: 15px; }}
    .deal-badges {{ display: flex; gap: 8px; margin-bottom: 8px; }}
    .badge-score {{ background: #fff3e0; color: #e65100; padding: 3px 10px; border-radius: 12px; font-size: 12px; font-weight: bold; }}
    .badge-cat {{ background: #e3f2fd; color: #1565c0; padding: 3px 10px; border-radius: 12px; font-size: 12px; font-weight: bold; }}
    .deal h2 {{ font-size: 1.05em; margin-bottom: 10px; color: #1d1d1f; }}
    .price-row {{ margin-bottom: 12px; }}
    .old-price {{ text-decoration: line-through; color: #999; font-size: 1em; }}
    .price {{ color: #e63946; font-weight: bold; font-size: 1.3em; }}
    .discount {{ background: #e63946; color: white; padding: 2px 8px; border-radius: 6px; font-size: 0.85em; font-weight: bold; }}
    .econ {{ background: #e8f5e9; color: #2e7d32; padding: 2px 8px; border-radius: 6px; font-size: 0.85em; font-weight: bold; }}
    .btn-row {{ display: flex; gap: 8px; flex-wrap: wrap; }}
    .btn-amazon, .btn-cart, .btn-keepa, .btn-buy {{ display: inline-block; padding: 10px 14px; border-radius: 8px; text-decoration: none; font-weight: bold; transition: background 0.2s; font-size: 0.9em; }}
    .btn-amazon {{ background: #ff9900; color: #111; }}
    .btn-amazon:hover {{ background: #e68a00; }}
    .btn-buy {{ background: #22c55e; color: white; }}
    .btn-buy:hover {{ background: #16a34a; }}
    .btn-cart {{ background: #1d1d1f; color: white; }}
    .btn-cart:hover {{ background: #333; }}
    .btn-keepa {{ background: #2c7be5; color: white; }}
    .btn-keepa:hover {{ background: #1a5fb4; }}
    .date {{ color: #888; font-size: 0.8em; margin-top: 10px; }}
    .empty {{ text-align: center; padding: 40px 20px; background: white; border-radius: 12px; }}
    footer {{ text-align: center; padding: 30px 15px; color: #888; font-size: 0.85em; }}
    footer a {{ color: #ff6b35; text-decoration: none; }}
    footer .social-links {{ display: flex; justify-content: center; gap: 12px; flex-wrap: wrap; margin: 15px 0; }}
    footer .social-links a {{ display: inline-flex; align-items: center; gap: 6px; padding: 8px 14px; background: white; border-radius: 8px; text-decoration: none; font-weight: bold; box-shadow: 0 1px 4px rgba(0,0,0,0.08); transition: background 0.2s; }}
    footer .social-links a:hover {{ background: #ffe8d6; }}
    footer .disclaimer {{ font-size: 0.75em; color: #aaa; margin-top: 15px; line-height: 1.4; }}
</style>
</head>
<body>
    <header>
        <img src="{LOGO_URL}" alt="FlashDeal Logo" class="logo">
        <h1><span class="bolt">⚡</span><span>FlashDeal</span><span class="bolt">⚡</span></h1>
        <div class="niche">Maison • Cuisine • Beauté • Électroménager</div>
        <p class="tagline">Les meilleurs bons plans, vérifiés chaque jour.</p>
    </header>
    <div class="container">
        <div class="filters">{filter_btns}</div>
        <div id="dealsList">{deals_html}</div>
    </div>
    <footer>
        <div class="social-links">
            <a href="{TELEGRAM_URL}" target="_blank" rel="noopener">📢 Telegram</a>
            <a href="{FACEBOOK_URL}" target="_blank" rel="noopener">📘 Facebook</a>
            <a href="{INSTAGRAM_URL}" target="_blank" rel="noopener">📸 Instagram</a>
        </div>
        <p style="color:#aaa; font-size:0.8em; margin:10px 0;">Deals des 7 derniers jours uniquement</p>
        <p class="disclaimer">En tant que Partenaire Amazon, nous percevons une commission sur les achats éligibles.</p>
    </footer>
    <script>
        document.querySelectorAll('.filter-btn').forEach(btn => {{
            btn.addEventListener('click', () => {{
                document.querySelectorAll('.filter-btn').forEach(b => b.classList.remove('active'));
                btn.classList.add('active');
                const f = btn.dataset.filter;
                document.querySelectorAll('.deal').forEach(d => {{
                    d.style.display = (f === 'all' || d.dataset.cat === f) ? '' : 'none';
                }});
            }});
        }});
    </script>
</body>
</html>"""
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Cache-Control", "no-cache, no-store, must-revalidate")
        self.end_headers()
        self.wfile.write(page.encode("utf-8"))

def run_health_server():
    server = HTTPServer(("0.0.0.0", PORT), HealthHandler)
    server.serve_forever()

# ---------- HELPERS AMAZON ----------
def add_affiliate_tag(url: str) -> str:
    if "amazon." not in url and "amzn." not in url: return url
    url = re.sub(r"([?&])tag=[^&]*", r"\1", url).rstrip("?&")
    sep = "&" if "?" in url else "?"
    return f"{url}{sep}tag={AFFILIATE_TAG}"

def extract_asin(url: str) -> str:
    if not url: return ""
    patterns = [r"/(?:dp|gp/product|gp/aw/d)/([A-Z0-9]{10})", r"[?&]asin=([A-Z0-9]{10})", r"/([A-Z0-9]{10})(?:[/?&#]|$)"]
    for p in patterns:
        m = re.search(p, url)
        if m: return m.group(1)
    return ""

def build_clean_amazon_url(asin: str, domain: str = "fr") -> str:
    if not asin: return ""
    return f"https://www.amazon.{domain}/dp/{asin}?tag={AFFILIATE_TAG}"

def get_merchant_from_entry(entry) -> str:
    try:
        merchants = entry.get("pepper_merchant")
        if isinstance(merchants, list) and merchants: return (merchants[0].get("name", "") or "").lower()
        if isinstance(merchants, dict): return (merchants.get("name", "") or "").lower()
    except Exception: pass
    try:
        for tag in entry.get("tags", []):
            term = (tag.get("term", "") or "").lower()
            if "amazon" in term: return "amazon"
    except Exception: pass
    return ""

def extract_amazon_from_text(text: str) -> str | None:
    if not text: return None
    decoded = html.unescape(text)
    amazon_regex = re.compile(r'https?://(?:www\.)?(?:amazon\.[a-z]{2,3}(?:\.[a-z]{2})?|amzn\.to|amzn\.eu|a\.co)/[^\s"\'<>]+', re.IGNORECASE)
    matches = amazon_regex.findall(decoded)
    if matches:
        for url in matches:
            clean = url.split("?")[0].split("#")[0]
            if extract_asin(clean): return clean
    try:
        soup = BeautifulSoup(decoded, "html.parser")
        for a in soup.find_all("a", href=True):
            href = a["href"]
            if amazon_regex.search(href):
                clean = href.split("?")[0].split("#")[0]
                if extract_asin(clean): return clean
    except Exception: pass
    asin_matches = re.findall(r'\b([A-Z0-9]{10})\b', decoded)
    for candidate in asin_matches:
        if candidate.startswith("B") and len(candidate) == 10:
            return f"https://www.amazon.fr/dp/{candidate}"
    return None

def extract_amazon_link(entry, scrape_fallback: bool = True, stats: dict | None = None) -> str | None:
    link = entry.get("link", "") or ""
    if "amazon." in link.lower() or "amzn." in link.lower():
        clean = link.split("?")[0].split("#")[0]
        if extract_asin(clean): return clean
    candidates = []
    if hasattr(entry, "content") and entry.content:
        for c in entry.content: candidates.append(c.get("value", "") or "")
    candidates.append(entry.get("summary", "") or "")
    candidates.append(entry.get("description", "") or "")
    candidates.append(entry.get("guid", "") or "")
    for content in candidates:
        if not content: continue
        amazon_url = extract_amazon_from_text(content)
        if amazon_url: return amazon_url
    if scrape_fallback and entry.get("link"):
        try:
            r = requests.get(entry["link"], timeout=12, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"})
            if r.status_code == 200:
                if "cloudflare" in r.text.lower()[:2000] and "challenge" in r.text.lower()[:2000]:
                    print(f"⚠️ Cloudflare bloqué sur {entry.get('link','')[:50]}", flush=True); return None
                amazon_url = extract_amazon_from_text(r.text)
                if amazon_url: return amazon_url
        except Exception as e:
            print(f"⚠️ Scrape Dealabs {entry.get('link','')[:50]} : {e}", flush=True)
    return None

def extract_prices_from_text(text: str) -> tuple[str | None, str | None]:
    if not text: return None, None
    decoded = html.unescape(text)
    old_price = None
    try:
        soup = BeautifulSoup(decoded, "html.parser")
        for tag in soup.find_all(["del", "s", "strike"]):
            m = re.search(r"(\d+(?:[.,]\d{2})?)\s*€", tag.get_text(" "))
            if m: old_price = m.group(1).replace(".", ","); break
    except Exception: pass
    prices = re.findall(r"(\d+(?:[.,]\d{2})?)\s*€", decoded)
    prices = [p.replace(".", ",") for p in prices]
    if old_price and prices:
        for p in prices:
            if p != old_price: return old_price, p
        return old_price, old_price
    if len(prices) >= 2: return prices[0], prices[1]
    if len(prices) == 1: return None, prices[0]
    return None, None

def scrape_amazon_prices(amazon_url: str) -> tuple[str | None, str | None]:
    if "amazon." not in amazon_url: return None, None
    try:
        r = requests.get(amazon_url, timeout=12, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36", "Accept-Language": "fr-FR,fr;q=0.9,en;q=0.8"})
        if r.status_code != 200: return None, None
        soup = BeautifulSoup(r.text, "lxml")
        old_price = None
        for sel in ["span.a-price.a-text-price[data-a-strike='true'] span.a-offscreen", "span.a-price.a-text-price span.a-offscreen", "span.basisPrice span.a-offscreen"]:
            el = soup.select_one(sel)
            if el:
                txt = el.get_text(strip=True).replace("€", "").replace("\u00a0", "").replace(" ", "").replace(",", ".")
                try: v = float(txt); old_price = f"{v:.2f}".replace(".", ","); break
                except ValueError: pass
        new_price = None
        for sel in ["span.a-price[data-a-color='price'] span.a-offscreen", "span#price_inside_buybox", "span.priceToPay span.a-offscreen"]:
            el = soup.select_one(sel)
            if el:
                txt = el.get_text(strip=True).replace("€", "").replace("\u00a0", "").replace(" ", "").replace(",", ".")
                try: v = float(txt); new_price = f"{v:.2f}".replace(".", ","); break
                except ValueError: pass
        return old_price, new_price
    except Exception as e:
        print(f"⚠️ scrape_amazon_prices : {e}", flush=True); return None, None

def upgrade_amazon_image_url(url: str) -> str:
    if not url: return url
    for old in ["._AC_UL320_", "._AC_UL300_", "._AC_UL500_", "._AC_UL600_", "._AC_UL640_", "._AC_SL200_", "._AC_SL500_", "._AC_SL1000_", "._SS40_", "._SS100_", "._SX300_", "._SY300_", "._SX425_", "._SY425_", "._SX466_", "._SY466_", "._SL300_", "._SL500_", "._SL1000_"]:
        url = url.replace(old, "._AC_SL1500_")
    return url

def get_amazon_og_image(amazon_url: str, asin: str = "") -> str | None:
    try:
        r = requests.get(amazon_url, timeout=12, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36", "Accept-Language": "fr-FR,fr;q=0.9,en;q=0.8"})
        if r.status_code == 200:
            text = r.text
            dyn_match = re.search(r'data-a-dynamic-image="([^"]+)"', text)
            if dyn_match:
                try:
                    dyn_json = html.unescape(dyn_match.group(1))
                    data = json.loads(dyn_json)
                    if data:
                        best_url = None; best_size = 0
                        for u, dims in data.items():
                            try:
                                size = max(dims) if isinstance(dims, list) else 0
                                if size > best_size: best_size = size; best_url = u
                            except Exception: continue
                        if best_url: return upgrade_amazon_image_url(best_url)
                except Exception: pass
            soup = BeautifulSoup(text, "lxml")
            landing = soup.find("img", id="landingImage")
            if landing and landing.get("src"): return upgrade_amazon_image_url(landing["src"])
            og = soup.find("meta", attrs={"property": "og:image"})
            if og and og.get("content"): return upgrade_amazon_image_url(og["content"])
    except Exception as e: print(f"⚠️ get_amazon_og_image : {e}", flush=True)
    if asin: return f"https://images-na.ssl-images-amazon.com/images/P/{asin}.01.LZZZZZZZ.jpg"
    return None

def get_entry_image(entry) -> str | None:
    for content in [(entry.get("summary", "") or ""), (entry.get("description", "") or "")]:
        if not content: continue
        decoded = html.unescape(content)
        m = re.search(r'<img[^>]+src="([^"]+)"', decoded)
        if m: return m.group(1)
    return None

def is_blacklisted(deal: dict) -> bool:
    text = ((deal.get("title", "") or "") + " " + (deal.get("summary_text", "") or "")).lower()
    return any(kw in text for kw in BLACKLIST_KEYWORDS)

def matches_niche(deal: dict) -> bool:
    if is_blacklisted(deal): return False
    text = ((deal.get("title", "") or "") + " " + (deal.get("source_link", "") or "") + " " + (deal.get("summary_text", "") or "")).lower()
    return any(kw in text for kw in NICHE_KEYWORDS)

def is_urgent(deal: dict) -> bool:
    title = deal.get("title", "").lower()
    if any(kw in title for kw in URGENT_KEYWORDS): return True
    if deal.get("discount") and deal["discount"] >= 50: return True
    return False

def in_slot() -> bool:
    h = paris_now().hour
    return (SLOT_MORNING[0] <= h < SLOT_MORNING[1]) or (SLOT_NOON[0] <= h < SLOT_NOON[1]) or (SLOT_EVENING[0] <= h < SLOT_EVENING[1])

def is_night() -> bool:
    h = paris_now().hour
    return h >= NIGHT_START or h < NIGHT_END

def build_caption(deal: dict) -> str:
    title = html.escape(deal["title"][:200])
    emoji, label = deal_score(deal)
    lines = [f"{emoji} <b>{title}</b> [{label}]", ""]
    if deal.get("old_price"): lines.append(f"<s>{deal['old_price']} €</s>")
    if deal.get("price"): lines.append(f"💰 <b>{deal['price']} €</b>")
    if deal.get("discount"): lines.append(f"📉 <b>-{deal['discount']}%</b>")
    if deal.get("old_price") and deal.get("price"):
        try:
            econ = float(deal["old_price"].replace(",", ".")) - float(deal["price"].replace(",", "."))
            if econ > 0: lines.append(f"💸 Économisez <b>{econ:.2f} €</b>".replace(".", ","))
        except ValueError: pass
    if deal.get("price") or deal.get("old_price"): lines.append("")
    lines.append(f"🔗 <a href='{deal['affiliate_url']}'>Voir sur Amazon</a>")
    return "\n".join(lines)

def build_keyboard(deal: dict) -> InlineKeyboardMarkup:
    buttons = [[InlineKeyboardButton("👀 Voir le deal", url=deal["affiliate_url"])]]
    buttons.append([InlineKeyboardButton("🛒 Achat direct", url=deal["affiliate_url"])])
    cart_url = build_cart_url(deal.get("asin", ""), deal.get("amazon_url", ""))
    keepa_url = build_keepa_url(deal.get("asin", ""), deal.get("amazon_url", ""))
    row3 = []
    if cart_url: row3.append(InlineKeyboardButton("🛒 Ajouter au panier", url=cart_url))
    if keepa_url: row3.append(InlineKeyboardButton("📊 Historique prix", url=keepa_url))
    if row3: buttons.append(row3)
    # Bouton Partager (ouvre le partage natif Telegram)
    share_text = f"🔥 {deal['title'][:80]} — {deal.get('price','')} € {deal.get('affiliate_url','')}"
    buttons.append([InlineKeyboardButton("📤 Partager", url=f"https://t.me/share/url?url={deal.get('affiliate_url','')}&text={share_text}")])
    return InlineKeyboardMarkup(buttons)

def parse_feed(url: str, stats: dict | None = None) -> list[dict]:
    feed = feedparser.parse(url)
    deals = []
    for entry in feed.entries:
        if stats is not None: stats["total"] += 1
        merchant = get_merchant_from_entry(entry)
        if merchant and "amazon" not in merchant:
            if stats is not None: stats["no_amazon"] += 1
            continue
        amazon_url = extract_amazon_link(entry, scrape_fallback=True, stats=stats)
        if not amazon_url:
            if stats is not None: stats["no_amazon"] += 1
            continue
        asin = extract_asin(amazon_url)
        domain_match = re.search(r"amazon\.([a-z.]+)", amazon_url)
        domain = domain_match.group(1) if domain_match else "fr"
        clean_url = build_clean_amazon_url(asin, domain) if asin else add_affiliate_tag(amazon_url)
        deal_id = entry.get("id") or entry.get("link", "")
        if db_is_seen(deal_id):
            if stats is not None: stats["already_seen"] += 1
            continue
        summary = entry.get("summary", "") or ""
        summary_text = re.sub(r"<[^>]+>", " ", html.unescape(summary))
        old_p, new_p = extract_prices_from_text(f"{entry.get('title','')} {summary_text}")
        try:
            merchants = entry.get("pepper_merchant")
            m0 = merchants[0] if isinstance(merchants, list) and merchants else (merchants if isinstance(merchants, dict) else None)
            if m0 and m0.get("price"):
                p = m0["price"].replace("€", "").replace(",", ".").strip()
                if p: new_p = p.replace(".", ",")
        except Exception: pass
        if not old_p:
            old_amz, new_amz = scrape_amazon_prices(amazon_url)
            if old_amz: old_p = old_amz
            if new_amz and not new_p: new_p = new_amz
        discount = None
        if old_p and new_p:
            try:
                o = float(old_p.replace(",", "."))
                n = float(new_p.replace(",", "."))
                if o > n: discount = round((1 - n / o) * 100)
            except ValueError: pass
        image_url = get_amazon_og_image(amazon_url, asin=asin) or get_entry_image(entry)
        deal = {"id": deal_id, "title": entry.get("title", "Deal Amazon"), "old_price": old_p, "price": new_p, "discount": discount, "affiliate_url": clean_url, "amazon_url": amazon_url, "asin": asin, "source_link": entry.get("link", ""), "summary_text": summary_text[:300], "image_url": image_url or ""}
        if matches_niche(deal): deals.append(deal)
        else:
            if stats is not None: stats["not_niche"] += 1
    return deals

def parse_all_feeds(stats: dict | None = None) -> list[dict]:
    all_deals = []
    seen_ids = set()
    for url in RSS_URLS:
        try:
            print(f"🔎 Scan de {url}", flush=True)
            deals = parse_feed(url, stats)
            for d in deals:
                if d["id"] not in seen_ids: seen_ids.add(d["id"]); all_deals.append(d)
        except Exception as e: print(f"⚠️ Erreur flux {url} : {e}", flush=True)
    return all_deals

# ---------- ENVOI DEALS ----------
async def send_deal_to_moderation(context: ContextTypes.DEFAULT_TYPE, deal: dict):
    urgent = is_urgent(deal)
    standard_count, _ = db_get_today_stats()
    if not urgent and standard_count >= QUOTA_MAX_STANDARD:
        print("⏸️ Quota standard atteint", flush=True); return
    if not urgent and not in_slot():
        print("⏸️ Hors créneau", flush=True); return
    if urgent and is_night():
        uid = f"night-{deal['id'][-8:]}"
        db_mark_seen(deal["id"]); db_save_pending(uid, deal, True)
        print("🌙 Deal urgent stocké pour 8h", flush=True); return
    db_mark_seen(deal["id"])
    uid = f"{'u' if urgent else 's'}-{deal['id'][-8:]}"
    db_save_pending(uid, deal, urgent)
    keyboard = InlineKeyboardMarkup([[InlineKeyboardButton("✅ Publier", callback_data=f"pub:{uid}"), InlineKeyboardButton("❌ Rejeter", callback_data=f"rej:{uid}")]])
    prefix = "⚡ <b>DEAL URGENT</b>\n\n" if urgent else "🆕 <b>Deal en attente</b>\n\n"
    caption = prefix + build_caption(deal)
    image = deal.get("image_url") or get_amazon_og_image(deal["amazon_url"], asin=deal.get("asin", ""))
    try:
        if image:
            msg = await context.bot.send_photo(chat_id=MOD_GROUP_ID, photo=image, caption=caption, parse_mode=ParseMode.HTML, reply_markup=keyboard)
        else:
            msg = await context.bot.send_message(chat_id=MOD_GROUP_ID, text=caption, parse_mode=ParseMode.HTML, reply_markup=keyboard)
        db_update_pending_msg(uid, msg.message_id)
    except Exception as e: print(f"⚠️ envoi deal : {e}", flush=True)

# ---------- COMMANDES ----------
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    s, u = db_get_today_stats()
    ig_status = "✅" if (IG_USER_ID and IG_ACCESS_TOKEN) else "❌"
    fb_status = "✅" if (FB_PAGE_ID and FB_PAGE_TOKEN) else "❌"
    await update.message.reply_text(
        f"✅ <b>FlashDeal v1.2.0</b> opérationnel !\n\n"
        f"📊 Aujourd'hui : {s} standard, {u} urgent\n"
        f"Quota standard : {s}/{QUOTA_MAX_STANDARD}\n"
        f"📸 Instagram : {ig_status}\n"
        f"📘 Facebook : {fb_status}\n"
        f"📡 Sources : {len(RSS_URLS)} flux\n\n"
        f"/scan — scanner maintenant\n/test — test complet\n/lancement — post épinglé\n/cancel — vider la file\n/help — aide",
        parse_mode=ParseMode.HTML)

async def help_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "📖 <b>Commandes</b>\n\n"
        "/scan — scanne tous les flux RSS (+ diagnostic)\n"
        "/test — test complet sur Telegram + Facebook + Instagram\n"
        "/lancement — publie le post « Lancement officiel » + épingle\n"
        "/cancel — vide la file d'attente\n\n"
        "🤖 <b>Auto</b> : urgents immédiats, standards 8-10/12-14/18-20h, max 5/jour, validité 4h\n"
        "🎯 <b>Nouveautés v1.2.0</b> : compte à rebours, avant/après, badge vérifié, partager, filtres, score HOT/WARM/COOL",
        parse_mode=ParseMode.HTML)

async def cancel_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != OWNER_ID: return
    PENDING.clear()
    await update.message.reply_text("🗑️ File vidée.")

async def lancement_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != OWNER_ID:
        await update.message.reply_text("⛔ Réservé au propriétaire."); return
    await update.message.reply_text("🚀 Publication du post « Lancement officiel » sur les 3 canaux...")
    tg_text = "🚀 <b>FlashDeal est officiellement lancé !</b>\n\n⚡ Les meilleurs bons plans Amazon France, vérifiés chaque jour.\n🏠 Maison • Cuisine • Beauté • Électroménager • Déco • Jardin • Bricolage\n\nChaque jour, on sélectionne pour vous les meilleures promos Amazon :\n✅ Deals vérifiés à la main\n✅ Prix en temps réel\n✅ Liens directs vers Amazon\n\n📢 Canal : @FlashDealFr\n🌐 Site : flashdeal-bot.onrender.com/deals\n📸 Insta : instagram.com/flashdeal.officiel\n\nRejoignez-nous et ne ratez plus aucune bonne affaire ! 🔥"
    fb_text = "🚀 FlashDeal est officiellement lancé !\n\n⚡ Les meilleurs bons plans Amazon France, vérifiés chaque jour.\n🏠 Maison • Cuisine • Beauté • Électroménager • Déco • Jardin • Bricolage\n\nChaque jour, on sélectionne pour vous les meilleures promos Amazon :\n✅ Deals vérifiés à la main\n✅ Prix en temps réel\n✅ Liens directs vers Amazon\n\n" + f"🌐 Site : {SITE_URL}\n📸 Insta : {INSTAGRAM_URL}\n📢 Telegram : {TELEGRAM_URL}\n\nRejoignez-nous et ne ratez plus aucune bonne affaire ! 🔥\n\n#bonplan #dealdujour #flashdeal #promo #bonsplans #amazonfrance"
    ig_text = "🚀 FlashDeal est officiellement lancé !\n\n⚡ Les meilleurs bons plans Amazon France, vérifiés chaque jour.\n🏠 Maison • Cuisine • Beauté • Électroménager\n\n🔗 Lien en bio pour découvrir tous les deals !\n\n#bonplan #dealdujour #flashdeal #promo #bonsplans #amazonfrance"
    tg_ok = False
    try:
        sent = await context.bot.send_photo(chat_id=CHANNEL_ID, photo=BANNER_URL, caption=tg_text, parse_mode=ParseMode.HTML)
        await context.bot.pin_chat_message(chat_id=CHANNEL_ID, message_id=sent.message_id, disable_notification=False)
        tg_ok = True
        print(f"✅ Lancement publié + épinglé sur Telegram : {sent.message_id}", flush=True)
    except Exception as e: print(f"⚠️ Lancement TG : {e}", flush=True)
    fb_ok = publish_to_facebook_banner(fb_text)
    ig_ok = publish_to_instagram_banner(ig_text)
    report = f"🚀 <b>Post « Lancement officiel » publié</b>\n\n📢 Telegram : {'✅ (épinglé)' if tg_ok else '❌'}\n📘 Facebook : {'✅' if fb_ok else '❌'}\n📸 Instagram : {'✅' if ig_ok else '❌'}"
    await update.message.reply_text(report, parse_mode=ParseMode.HTML)

async def scan_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != OWNER_ID:
        await update.message.reply_text("⛔ Réservé au propriétaire."); return
    await update.message.reply_text("🔎 Scan des flux en cours...")
    stats = {"total": 0, "no_amazon": 0, "already_seen": 0, "not_niche": 0}
    deals = parse_all_feeds(stats)
    diagnostic = f"📊 <b>Diagnostic scan</b>\n\n📥 Entrées RSS lues : {stats['total']}\n🔗 Sans lien Amazon : {stats['no_amazon']}\n👁️ Déjà vus : {stats['already_seen']}\n🚫 Hors niche : {stats['not_niche']}\n✅ Nouveaux deals niche : {len(deals)}"
    if not deals:
        await update.message.reply_text(f"Aucun nouveau deal dans la niche.\n\n{diagnostic}", parse_mode=ParseMode.HTML); return
    sent = 0
    for deal in deals[:15]:
        await send_deal_to_moderation(context, deal); sent += 1
    await update.message.reply_text(f"✅ {sent} deal(s) envoyé(s) en modération.\n\n{diagnostic}", parse_mode=ParseMode.HTML)

async def test_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != OWNER_ID: return
    fake = {"id": f"test-{datetime.now().timestamp()}", "title": "Robot cuiseur Moulinex — Test Complet", "old_price": "199,99", "price": "89,99", "discount": 55, "affiliate_url": f"https://www.amazon.fr/dp/B000TEST00?tag={AFFILIATE_TAG}", "amazon_url": "https://www.amazon.fr/dp/B000TEST00", "asin": "B000TEST00", "source_link": "#"}
    test_image = "https://images.unsplash.com/photo-1505740420928-5e560c06d30e?w=800"
    await update.message.reply_text("🧪 Test complet lancé (Telegram + FB + Insta)...")
    tg_ok = False
    try:
        await context.bot.send_photo(chat_id=CHANNEL_ID, photo=test_image, caption=build_caption(fake), parse_mode=ParseMode.HTML, reply_markup=build_keyboard(fake)); tg_ok = True
    except Exception as e: print(f"⚠️ Test TG : {e}", flush=True)
    fb_ok = publish_to_facebook(fake, test_image) if (FB_PAGE_ID and FB_PAGE_TOKEN) else False
    ig_ok = publish_to_instagram(fake, test_image) if (IG_USER_ID and IG_ACCESS_TOKEN) else False
    report = f"📊 <b>Résultat du test complet</b>\n\n📢 Telegram : {'✅' if tg_ok else '❌'}\n📘 Facebook : {'✅' if fb_ok else '❌'}\n📸 Instagram : {'✅' if ig_ok else '❌'}"
    await update.message.reply_text(report, parse_mode=ParseMode.HTML)

# ---------- CALLBACKS ----------
async def on_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    data = query.data
    if ":" not in data: return
    action, uid = data.split(":", 1)
    pending = db_get_pending_deal(uid)
    if not pending:
        try: await query.message.delete()
        except Exception: pass
        return
    deal = pending["deal"]; is_urg = pending["is_urgent"]
    if action == "pub":
        image = deal.get("image_url") or get_amazon_og_image(deal["amazon_url"], asin=deal.get("asin", ""))
        remaining = time_remaining(datetime.now(PARIS_TZ).replace(tzinfo=None))
        composite = create_deal_image(image, deal, remaining) if image else None
        final_image = composite or image
        caption = build_caption(deal)
        try:
            if final_image:
                await context.bot.send_photo(chat_id=CHANNEL_ID, photo=final_image, caption=caption, parse_mode=ParseMode.HTML, reply_markup=build_keyboard(deal))
            else:
                await context.bot.send_message(chat_id=CHANNEL_ID, text=caption, parse_mode=ParseMode.HTML, reply_markup=build_keyboard(deal))
            ig_ok = publish_to_instagram(deal, image) if (IG_USER_ID and IG_ACCESS_TOKEN and image) else False
            fb_ok = publish_to_facebook(deal, final_image) if (FB_PAGE_ID and FB_PAGE_TOKEN) else False
            db_save_published(deal, final_image)
            db_inc_stat(is_urg)
            db_remove_pending(uid); PENDING.pop(uid, None)
            if not is_urg:
                s, _ = db_get_today_stats()
                if s >= QUOTA_MAX_STANDARD:
                    await context.bot.send_message(chat_id=MOD_GROUP_ID, text=f"🎉 <b>Félicitations !</b>\n\nVous avez publié {s} deals aujourd'hui. Quota atteint, reprise demain à 8h.", parse_mode=ParseMode.HTML)
            try: await query.message.delete()
            except Exception: pass
            msg = "✅ Publié sur Telegram + mini-site"
            if IG_USER_ID and IG_ACCESS_TOKEN: msg += " + Instagram ✅" if ig_ok else " (Instagram ❌)"
            if FB_PAGE_ID and FB_PAGE_TOKEN: msg += " + Facebook ✅" if fb_ok else " (Facebook ❌)"
            await context.bot.send_message(chat_id=MOD_GROUP_ID, text=msg)
        except Exception as e: await query.message.reply_text(f"❌ Erreur : {e}")
    elif action == "rej":
        db_remove_pending(uid); PENDING.pop(uid, None)
        try: await query.message.delete()
        except Exception: pass

# ---------- JOBS ----------
async def auto_scan_job(context: ContextTypes.DEFAULT_TYPE):
    print("⏰ AUTO-SCAN démarré", flush=True)
    try:
        if paris_now().hour == 8: await flush_night_deals(context)
        deals = parse_all_feeds()
        print(f"→ {len(deals)} deal(s) niche trouvé(s) sur {len(RSS_URLS)} flux", flush=True)
        for deal in deals[:10]: await send_deal_to_moderation(context, deal)
    except Exception as e: print(f"❌ auto-scan : {e}", flush=True)

async def flush_night_deals(context: ContextTypes.DEFAULT_TYPE):
    conn = db_connect()
    if not conn: return
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT uid, deal_data FROM pending_deals WHERE uid LIKE 'night-%'")
            rows = cur.fetchall()
        for uid, deal_data in rows:
            deal = deal_data if isinstance(deal_data, dict) else json.loads(deal_data)
            keyboard = InlineKeyboardMarkup([[InlineKeyboardButton("✅ Publier", callback_data=f"pub:{uid}"), InlineKeyboardButton("❌ Rejeter", callback_data=f"rej:{uid}")]])
            caption = "⚡ <b>DEAL URGENT (nuit)</b>\n\n" + build_caption(deal)
            image = deal.get("image_url") or get_amazon_og_image(deal["amazon_url"], asin=deal.get("asin", ""))
            try:
                if image:
                    msg = await context.bot.send_photo(chat_id=MOD_GROUP_ID, photo=image, caption=caption, parse_mode=ParseMode.HTML, reply_markup=keyboard)
                else:
                    msg = await context.bot.send_message(chat_id=MOD_GROUP_ID, text=caption, parse_mode=ParseMode.HTML, reply_markup=keyboard)
                db_update_pending_msg(uid, msg.message_id)
            except Exception as e: print(f"⚠️ flush night : {e}", flush=True)
    finally: conn.close()

async def expire_job(context: ContextTypes.DEFAULT_TYPE):
    expired = db_get_expired_pending()
    for item in expired:
        uid = item["uid"]; msg_id = item["message_id"]
        if msg_id:
            try: await context.bot.edit_message_caption(chat_id=MOD_GROUP_ID, message_id=msg_id, caption="⏰ <b>Deal expiré</b> (plus de 4h sans validation)", parse_mode=ParseMode.HTML)
            except Exception: pass
        db_remove_pending(uid); PENDING.pop(uid, None)
    if expired: print(f"⏰ {len(expired)} deal(s) expiré(s)", flush=True)

async def reminder_job(context: ContextTypes.DEFAULT_TYPE):
    s, _ = db_get_today_stats()
    if s < QUOTA_MIN_STANDARD:
        remaining = QUOTA_MIN_STANDARD - s
        await context.bot.send_message(chat_id=MOD_GROUP_ID, text=f"⚠️ <b>Rappel</b>\n\nSeulement {s} deal(s) publié(s) aujourd'hui. Objectif : {QUOTA_MIN_STANDARD}. Il manque {remaining} deal(s).", parse_mode=ParseMode.HTML)
        deals = parse_all_feeds()
        for deal in deals[:3]: await send_deal_to_moderation(context, deal)

# ---------- MAIN ----------
def main():
    threading.Thread(target=run_health_server, daemon=True).start()
    print("🤖 FlashDeal v1.2.0 en écoute...", flush=True)
    db_init()
    ig_ok = "✅" if (IG_USER_ID and IG_ACCESS_TOKEN) else "❌"
    fb_ok = "✅" if (FB_PAGE_ID and FB_PAGE_TOKEN) else "❌"
    print(f"📸 Instagram : {ig_ok}", flush=True)
    print(f"📘 Facebook : {fb_ok}", flush=True)
    print(f"📡 {len(RSS_URLS)} flux RSS configurés", flush=True)
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    app = ApplicationBuilder().token(TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("help", help_cmd))
    app.add_handler(CommandHandler("scan", scan_cmd))
    app.add_handler(CommandHandler("test", test_cmd))
    app.add_handler(CommandHandler("lancement", lancement_cmd))
    app.add_handler(CommandHandler("cancel", cancel_cmd))
    app.add_handler(CallbackQueryHandler(on_callback))
    if app.job_queue:
        app.job_queue.run_repeating(auto_scan_job, interval=SCAN_INTERVAL, first=10)
        app.job_queue.run_repeating(expire_job, interval=900, first=60)
        app.job_queue.run_daily(reminder_job, time=datetime.now().replace(hour=REMINDER_HOUR, minute=0, second=0, microsecond=0).time())
        app.job_queue.run_daily(flush_night_deals, time=datetime.now().replace(hour=8, minute=0, second=0, microsecond=0).time())
        print("⏰ Jobs programmés", flush=True)
    else: print("⚠️ job_queue indisponible", flush=True)
    app.run_polling()

if __name__ == "__main__":
    main()
