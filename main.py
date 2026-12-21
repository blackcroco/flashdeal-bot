import os
import io
import base64
import re
import json
import html
import random
import warnings
import asyncio
import threading
import time
import logging
from datetime import datetime, timedelta, date, time as dtime
from zoneinfo import ZoneInfo
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import quote, unquote, urlparse, parse_qs

import feedparser
import requests
import psycopg2
import cloudinary
import cloudinary.uploader
from bs4 import BeautifulSoup, MarkupResemblesLocatorWarning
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
ChatMemberHandler,
ContextTypes,
)
from telegram.request import HTTPXRequest

try:
from curl_cffi import requests as cffi_requests
HAS_CURL_CFFI = True
except Exception:
HAS_CURL_CFFI = False

warnings.filterwarnings("ignore", category=UserWarning, module="bs4")
warnings.filterwarnings("ignore", category=MarkupResemblesLocatorWarning)
logger = logging.getLogger(name)

PARIS_TZ = ZoneInfo("Europe/Paris")

---------- CONFIG ----------
TOKEN = os.getenv("BOT_TOKEN")
OWNER_ID = int(os.getenv("OWNER_ID", "0"))
CHANNEL_ID = os.getenv("CHANNEL_ID", "")
MOD_GROUP_ID = int(os.getenv("MOD_GROUP_ID", "0"))
AFFILIATE_TAG = os.getenv("AFFILIATE_TAG", "flashdealfr-21")
PORT = int(os.getenv("PORT", "10000"))
SCAN_INTERVAL = int(os.getenv("SCAN_INTERVAL", "1800"))
DATABASE_URL = os.getenv("DATABASE_URL")
IG_USER_ID = os.getenv("IG_USER_ID", "")
IG_ACCESS_TOKEN = os.getenv("IG_ACCESS_TOKEN", "")
IG_GRAPH_URL = "https://graph.facebook.com/v21.0"
FB_PAGE_ID = os.getenv("FB_PAGE_ID", "")
FB_PAGE_TOKEN = os.getenv("FB_PAGE_TOKEN", "")
FB_GRAPH_URL = "https://graph.facebook.com/v21.0"

WEBHOOK_BASE_URL = (os.getenv("WEBHOOK_BASE_URL") or "https://flashdeal-bot.onrender.com").rstrip("/")
WEBHOOK_SECRET = (os.getenv("WEBHOOK_SECRET") or "").strip()
WEBHOOK_PATH = f"/webhook/{WEBHOOK_SECRET}" if WEBHOOK_SECRET else "/webhook/flashdeal"
WEBHOOK_URL = f"{WEBHOOK_BASE_URL}{WEBHOOK_PATH}"

CLOUDINARY_CLOUD_NAME = (os.getenv("CLOUDINARY_CLOUD_NAME") or "").strip()
CLOUDINARY_API_KEY = (os.getenv("CLOUDINARY_API_KEY") or "").strip()
CLOUDINARY_API_SECRET = (os.getenv("CLOUDINARY_API_SECRET") or "").strip()

SITE_URL = f"{WEBHOOK_BASE_URL}/deals"
TELEGRAM_URL = "https://t.me/FlashDealFr"
FACEBOOK_URL = "https://www.facebook.com/share/1CYYxkb98K/"
INSTAGRAM_URL = "https://www.instagram.com/flashdeal.officiel"

LOGO_URL = "https://raw.githubusercontent.com/blackcroco/flashdeal-bot/main/IMG_20261214_113559_632.jpg"
BANNER_URL = "https://raw.githubusercontent.com/blackcroco/flashdeal-bot/main/Banner.jpg"

DEAL_IMAGES_DIR = "/tmp/deal_images"

---------- OPTIMISATIONS v1.4.17-webhook ----------
MAX_ITEMS_PER_FEED = 40
MAX_ITEMS_CAMELCAMEL = 20
FETCH_TIMEOUT = 6
SCAN_LOCK_TIMEOUT_SEC = 600
SCAN_CONCURRENCY = 4
MIN_DISCOUNT_PCT = 9
OLD_PRICE_RATIO_MAX = 10.0
MAX_DISCOUNT_PCT = 90
MIN_PRICE_EUR = 5.0
MAX_PRICE_EUR = 5000.0
_scan_running = False
_scan_started_at = 0.0
_cloudinary_ready = False
_ptb_app = None
_ptb_loop = None

def init_cloudinary() -> bool:
global _cloudinary_ready
if not (CLOUDINARY_CLOUD_NAME and CLOUDINARY_API_KEY and CLOUDINARY_API_SECRET):
_cloudinary_ready = False
return False
cloudinary.config(
cloud_name=CLOUDINARY_CLOUD_NAME,
api_key=CLOUDINARY_API_KEY,
api_secret=CLOUDINARY_API_SECRET,
secure=True,
)
_cloudinary_ready = True
return True

RSS_URLS = [
os.getenv("RSS_URL", "https://www.dealabs.com/rss/nouveaux"),
"https://www.dealabs.com/rss/tendance",
"https://www.dealabs.com/rss/groupe/maison-habitat",
"https://www.dealabs.com/rss/groupe/electromenager",
"https://www.dealabs.com/rss/groupe/decoration",
"https://www.dealabs.com/rss/groupe/beaute",
"https://www.dealabs.com/rss/groupe/jardin-bricolage",
"https://www.dealabs.com/rss/groupe/soin-des-cheveux",
"https://www.dealabs.com/rss/groupe/maquillage",
"https://www.dealabs.com/rss/groupe/hygiene-soins",
"https://www.dealabs.com/rss/groupe/articles-de-cuisine",
"https://www.dealabs.com/rss/groupe/arts-culinaires",
"https://www.dealabs.com/rss/groupe/mobilier",
"https://fr.camelcamelcamel.com/top_drops/feed",
"https://fr.camelcamelcamel.com/top_drops/feed?bn=luminaires-eclairage&d=1&i=7&s=relative&t=recent",
"https://fr.camelcamelcamel.com/top_drops/feed?bn=cuisine-maison&d=1&i=7&s=relative&t=recent",
"https://fr.camelcamelcamel.com/top_drops/feed?bn=parfum-beaute&d=1&i=7&s=relative&t=recent",
"https://fr.camelcamelcamel.com/top_drops/feed?bn=gros-electromenager&d=1&i=7&s=relative&t=recent",
"https://fr.camelcamelcamel.com/top_drops/feed?bn=bricolage&d=1&i=7&s=relative&t=recent",
"https://fr.camelcamelcamel.com/top_drops/feed?bn=meubles&d=1&i=7&s=relative&t=recent",
"https://fr.camelcamelcamel.com/top_drops/feed?bn=linge-de-maison&d=1&i=7&s=relative&t=recent",
"https://fr.camelcamelcamel.com/top_drops/feed?bn=cuisine&d=1&i=7&s=relative&t=recent",
]

NICHE_KEYWORDS = [
"maison", "déco", "deco", "décoration", "decoration", "intérieur", "interieur",
"meuble", "canapé", "canape", "fauteuil", "chaise", "table", "commode",
"armoire", "étagère", "etagere", "bibliothèque", "bibliotheque", "buffet",
"vaisselier", "vitrine", "meuble tv", "meuble télé", "meuble tele",
"tabouret", "banc", "pouf", "banquette", "méridienne", "meridienne",
"table basse", "table à manger", "table a manger", "console", "secrétaire", "secretaire",
"bureau", "chaise de bureau", "fauteuil de bureau", "mobilier",
"rangement", "organiseur", "panier", "corbeille", "boîte de rangement", "boite de rangement",
"casier", "tiroir", "penderie", "dressing", "patère", "patere", "porte-manteau", "porte manteau",
"cintre", "coffre", "valise",
"literie", "matelas", "oreiller", "traversin", "couette", "drap", "housse", "parure de lit",
"protège-matelas", "protege matelas", "sommier", "tête de lit", "tete de lit",
"coussin", "plaid", "couverture", "jeté", "jete",
"rideau", "rideau occultant", "voilage", "store", "store enrouleur", "store vénitien",
"tapis", "tapis salon", "tapis chambre", "tapis cuisine", "tapis bain", "paillasson",
"lampe", "luminaire", "suspension", "applique", "plafonnier", "abat-jour", "abat jour",
"ampoule", "ampoule led", "guirlande", "guirlande lumineuse", "spot", "projecteur",
"miroir", "miroir mural", "cadre", "cadre photo", "tableau", "toile", "poster", "affiche",
"horloge", "réveil", "reveil", "vase", "bougie", "photophore", "diffuseur",
"parfum d'intérieur", "encens", "plante artificielle", "fleurs artificielles", "cache-pot",
"papier peint", "stickers muraux", "décor mural", "decor mural", "lambris",
"linge de maison", "serviette", "serviette de bain", "nappe", "set de table",
"cuisine", "ustensile", "vaisselle", "casserole", "poêle", "poele", "sauteuse",
"faitout", "marmite", "cocotte", "wok", "plancha", "crêpière", "crepiere",
"raclette", "fondue", "pierrade", "couteau", "couteaux", "planche à découper",
"planche a decouper", "éplucheur", "eplucheur", "râpe", "rape", "presse-ail",
"mortier", "balance de cuisine", "minuteur", "cafetière", "cafetiere", "machine à café",
"machine a cafe", "expresso", "bouilloire", "théière", "theiere", "grille-pain",
"grille pain", "four", "micro-onde", "micro onde", "friteuse", "airfryer", "air fryer",
"robot cuiseur", "multicuiseur", "robot pâtissier", "robot patissier",
"batteur", "mixeur", "blender", "hachoir", "presse-agrumes", "centrifugeuse",
"sorbetière", "sorbetiere", "yaourtière", "yaourtiere", "déshydrateur", "deshydrateur",
"gaufrier", "appareil à raclette", "lave-vaisselle", "lave-linge", "aspirateur",
"réfrigérateur", "refrigerateur", "frigo", "congélateur", "congelateur", "cave à vin",
"hotte", "plaque de cuisson", "plaque induction", "évier", "evier", "robinet", "mitigeur",
"filtre à eau", "carafe filtrante", "assiette", "bol", "tasse", "mug", "verre", "couverts",
"fourchette", "cuillère", "cuillere", "service de table", "carafe", "pichet", "plateau",
"boîte hermétique", "boite hermetique", "bocal", "pot à épices", "égouttoir", "egouttoir",
"poubelle", "composteur", "torchon", "éponge", "essuie-tout", "tablier",
"électroménager", "electromenager", "petit électroménager", "petit electromenager",
"beauté", "beaute", "parfum", "eau de toilette", "eau de parfum",
"crème", "creme", "crème visage", "crème corps", "soin", "cosmétique", "cosmetique",
"lotion", "gel douche", "savon", "shampoing", "shampooing", "après-shampoing",
"masque cheveux", "huile capillaire", "sérum", "serum", "acide hyaluronique",
"rétinol", "retinol", "vitamine c", "hydratant", "anti-âge", "anti-age",
"contour des yeux", "démaquillant", "demaquillant", "eau micellaire", "tonique",
"gommage", "exfoliant", "masque visage", "patch yeux",
"maquillage", "fond de teint", "poudre", "blush", "mascara", "rouge à lèvres",
"rouge a levres", "gloss", "eye-liner", "eyeliner", "palette maquillage",
"pinceau maquillage", "vernis", "dissolvant", "déodorant", "deodorant",
"rasoir", "rasoir électrique", "tondeuse barbe", "tondeuse cheveux",
"épilateur", "epilateur", "lisseur", "fer à lisser", "boucleur", "sèche-cheveux",
"seche-cheveux", "brosse à dents", "brosse a dents", "brosse à dents électrique",
"dentifrice", "fil dentaire", "bain de bouche", "brosse cheveux", "peigne",
"brosse nettoyante", "masseur visage", "rouleau de jade", "gua sha",
"crème solaire", "creme solaire", "autobronzant", "après-soleil", "apres-soleil",
"crème mains", "creme mains", "baume à lèvres", "baume a levres", "skincare",
"hygiène", "hygiene", "coupe menstruelle", "serviette hygiénique", "lingettes",
"coffret beauté", "coffret parfum", "soin visage", "soin corps", "cosmétique bio",
"jardin", "jardinage", "potager", "arrosage", "arroseur", "arrosoir", "tuyau d'arrosage",
"serre", "salon de jardin", "table de jardin", "chaise de jardin", "bain de soleil",
"hamac", "parasol", "tonnelle", "pergola", "barbecue", "fumoir",
"piscine", "piscine hors-sol", "pompe piscine", "robot piscine",
"trampoline", "balançoire", "balancoire", "cabane",
"tondeuse", "tondeuse gazon", "taille-haie", "taille haie", "coupe-bordure",
"souffleur", "tronçonneuse", "tronconneuse", "sécateur", "secateur", "débroussailleuse",
"engrais", "terreau", "graines", "pot de fleur", "pot de fleurs", "jardinière", "jardiniere",
"clôture", "cloture", "brise-vue", "chauffage", "radiateur", "poêle à bois", "poele a bois",
"ventilateur", "climatiseur", "purificateur d'air", "déshumidificateur", "deshumidificateur",
"bricolage", "outil", "outillage", "boîte à outils", "boite a outils",
"perceuse", "perceuse visseuse", "visseuse", "boulonneuse", "meuleuse", "ponceuse",
"scie", "scie circulaire", "scie sauteuse", "marteau", "tournevis", "clé plate",
"cle plate", "clé à molette", "niveau", "mètre ruban", "metre ruban", "équerre", "equerre",
"pince", "pinceau", "rouleau", "pistolet à colle", "pistolet a colle", "colle",
"silicone", "ruban adhésif", "ruban adhesif", "échelle", "echelle", "escabeau",
"brouette", "pelle", "établi", "etabli", "servante", "rangement atelier",
"vis", "cheville", "boulon", "écrou", "ecrou", "cadenas", "serrure", "poignée", "poignee",
"charnière", "charniere", "peinture", "enduit", "plâtre", "platre", "papier de verre",
"abrasif", "disque diamant", "foret", "mèche", "meche", "multimètre", "multimetre",
]

BLACKLIST_KEYWORDS = [
"blu-ray", "blu ray", "bluray", "dvd", "cd audio", "vinyle", "vinyl", "album",
"livre", "roman", "manga", "comic", "bd ",
"jeu vidéo", "jeu video", "console", "manette", "ps5", "ps4", "ps3",
"xbox", "nintendo", "switch", "gta", "call of duty", "fifa", "jeu pc",
"jeu switch", "jeu xbox", "jeu playstation",
"film", "série tv", "coffret collector",
"alienware", "pc portable", "ordinateur portable", "laptop", "chromebook",
"pc gamer", "pc gaming", "gaming", "gamer",
"souris gamer", "souris gaming", "clavier gamer", "clavier gaming",
"cooler master", "ck720",
"casque gamer", "casque gaming", "casque audio", "écran gamer", "ecran gamer",
"écouteurs", "ecouteurs", "earbuds", "airpods", "intra-auriculaire", "wf-1000xm", "sony wf-",
"carte graphique", "processeur", "nvidia", "geforce", "rtx ", "gtx ",
"radeon", "core i7", "core i9", "ryzen", "macbook", "tablette graphique",
"disque dur interne", "ssd interne", "barrette mémoire", "barrette memoire",
"unité centrale", "unite centrale", "pc bureau", "pc fixe", "msi ", "rog ",
"razer blade", "framework laptop", "barrette ram", "ram ddr",
"smartphone", "téléphone portable", "telephone portable", "iphone", "android",
"écran pc", "ecran pc", "moniteur", "webcam", "imprimante", "scanner",
"tapis de souris", "tapis souris", "mousepad", "mouse pad", "corsair mm",
"casio", "digitale", "chronographe", "g-shock", "smartwatch",
]

URGENT_KEYWORDS = [
"flash", "erreur de prix", "erreur prix", "stock limité", "stock limite",
"jusqu'à épuisement", "vente flash", "prix cassé", "prix casse",
]

PRODUCT_HASHTAGS = [
(["friteuse", "airfryer", "air fryer"], "#friteusesanshuile"),
(["cafetière", "cafetiere", "machine à café"], "#cafetiere"),
(["robot cuiseur", "multicuiseur"], "#robotcuiseur"),
(["robot pâtissier", "robot patissier"], "#robotpatissier"),
(["mixeur", "blender"], "#blender"),
(["casserole", "poêle", "poele", "sauteuse"], "#cuisson"),
(["couteau"], "#couteaux"),
(["aspirateur"], "#aspirateur"),
(["lave-vaisselle"], "#lavevaisselle"),
(["lave-linge"], "#lavelinge"),
(["frigo", "réfrigérateur", "refrigerateur"], "#refrigerateur"),
(["micro-onde", "micro onde"], "#microonde"),
(["four"], "#four"),
(["bouilloire"], "#bouilloire"),
(["grille-pain", "grille pain"], "#grillepain"),
(["crème", "creme"], "#creme"),
(["parfum"], "#parfum"),
(["shampoing", "shampooing"], "#shampoing"),
(["maquillage", "rouge à lèvres", "mascara"], "#maquillage"),
(["sérum", "serum"], "#serum"),
(["lampe", "luminaire"], "#lampe"),
(["tapis"], "#tapis"),
(["canapé", "canape"], "#canape"),
(["matelas"], "#matelas"),
(["oreiller"], "#oreiller"),
(["rideau"], "#rideau"),
(["cadre"], "#cadre"),
(["miroir"], "#miroir"),
(["perceuse"], "#perceuse"),
(["visseuse"], "#visseuse"),
(["scie"], "#scie"),
(["ponceuse"], "#ponceuse"),
(["échelle", "echelle"], "#echelle"),
(["tondeuse"], "#tondeuse"),
(["barbecue"], "#barbecue"),
(["piscine"], "#piscine"),
(["arrosage"], "#arrosage"),
(["radiateur"], "#radiateur"),
(["ventilateur"], "#ventilateur"),
(["batterie externe", "powerbank"], "#batterieexterne"),
(["enceinte", "haut-parleur"], "#enceinte"),
(["casque"], "#casque"),
(["montre connectée", "smartwatch"], "#montreconnectee"),
]

KNOWN_BRANDS = [
"severin", "moulinex", "tefal", "rowenta", "philips", "bosch", "siemens",
"whirlpool", "lg", "samsung", "dell", "hp", "lenovo", "asus", "acer",
"sony", "jbl", "bose", "logitech", "razer", "corsair", "benfei", "anker",
"ugreen", "baseus", "xiaomi", "dyson", "irobot", "airwick", "lenor",
"ariel", "persil", "nivea", "loreal", "l'oréal", "garnier", "avène",
"avene", "bioderma", "la roche-posay", "vichy", "maybelline",
"le petit marseillais", "yves rocher", "rituals", "the body shop",
"sephora", "dior", "chanel", "hermes", "gucci", "pampers", "huggies",
"tassimo", "nescafe", "senseo", "delonghi", "de'longhi", "krups",
"magimix", "kitchenaid", "smeg", "electrolux", "aeg",
"braun", "oral-b", "oralb", "gillette", "babyliss", "remington",
"calor", "vital", "beko", "candy", "haier", "hisense", "tcl", "huawei",
"oppo", "oneplus", "google", "ring", "eufy", "roborock", "alienware",
"wellent", "mova", "ninja", "dreo", "cecotec", "comfee", "nyx", "nyescasa", "dercos",
]

def new_scan_stats() -> dict:
return {
"total": 0,
"no_amazon": 0,
"resolved_redirects": 0,
"already_seen": 0,
"not_niche": 0,
"flux_ok": 0,
"flux_empty": [],
"flux_error": [],
"prefiltered": 0,
"old_price_from_desc": 0,
"reject_reasons": {
"blacklisted": 0,
"no_niche_kw": 0,
"no_price": 0,
"missing_old_price": 0,
"price_too_low": 0,
"price_too_high": 0,
"discount_lt_9": 0,
"discount_gt_90": 0,
"absurd_old_price": 0,
"old_lt_new": 0,
},
}

def get_hashtags(title: str, category: str = "") -> str:
title_lower = (title or "").lower()
tags = []
seen = set()
def add_tag(t: str):
t_clean = (t or "").strip()
if t_clean and t_clean not in seen:
seen.add(t_clean)
tags.append(t_clean)
add_tag("#bonplanfrance")
cat_tag_map = {
"Cuisine": "#cuisinefr",
"Beauté": "#beauteFr",
"Électroménager": "#electromenager",
"Jardin": "#jardinfr",
"Bricolage": "#bricolagefr",
"Déco": "#decofr",
"Maison": "#maisonfr",
}
if category and category in cat_tag_map:
add_tag(cat_tag_map[category])
for keywords, tag in PRODUCT_HASHTAGS:
if any(kw in title_lower for kw in keywords):
add_tag(tag)
break
for brand in KNOWN_BRANDS:
if brand in title_lower:
add_tag("#" + re.sub(r"[^a-z0-9]", "", brand))
break
fillers = ["#dealdujour", "#amazonfrance", "#bonnesaffaires", "#bonplan"]
for filler in fillers:
if len(tags) >= 5:
break
add_tag(filler)
return " ".join(tags[:5])

QUOTA_MAX_STANDARD = 5
QUOTA_MIN_STANDARD = 3
VALIDITY_HOURS = 4
NIGHT_START = 23
NIGHT_END = 7
SLOT_MORNING = (8, 10)
SLOT_NOON = (12, 14)
SLOT_EVENING = (18, 20)
REMINDER_HOUR = 16
SITE_DEAL_TTL_HOURS = 24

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

def deal_score(deal: dict) -> tuple[str, str]:
d = deal.get("discount")
if d and d >= 50: return ("🚨", "VENTE FLASH")
if d and d >= 30: return ("💥", "TOP DEAL")
if d and d >= 15: return ("🔥", "GROSSE PROMO")
if d and d >= 5: return ("⚡", "BON PLAN")
return ("⚠️", "PRIX CASSÉ")

def deal_category(deal: dict) -> str:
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

def extract_brand(title: str) -> str:
title_lower = (title or "").lower()
for brand in KNOWN_BRANDS:
if brand in title_lower:
return brand.upper()
return ""

def safe_deal_filename(deal_id: str) -> str:
h = base64.urlsafe_b64encode(deal_id.encode("utf-8")).decode("ascii").rstrip("=")
return h[:64].replace("/", "").replace("+", "-")

def _cleanup_old_images():
try:
if not os.path.isdir(DEAL_IMAGES_DIR):
return
cutoff = time.time() - SITE_DEAL_TTL_HOURS * 3600
for fname in os.listdir(DEAL_IMAGES_DIR):
fpath = os.path.join(DEAL_IMAGES_DIR, fname)
try:
if os.path.isfile(fpath) and os.path.getmtime(fpath) < cutoff:
os.remove(fpath)
except Exception:
pass
except Exception:
pass

def deal_image_public_url(deal_id: str) -> str:
return f"{WEBHOOK_BASE_URL}/img/{_safe_deal_filename(deal_id)}.png"

---------- NEON ----------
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
cur.execute("""CREATE TABLE IF NOT EXISTS click_stats (id SERIAL PRIMARY KEY, deal_id TEXT NOT NULL, button_type TEXT NOT NULL, clicked_at TIMESTAMP DEFAULT NOW())""")
cur.execute("""CREATE INDEX IF NOT EXISTS idx_click_deal ON click_stats(deal_id)""")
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
cur.execute(
"INSERT INTO daily_stats (date, standard_count, urgent_count) VALUES (%s, %s, %s) "
"ON CONFLICT (date) DO UPDATE SET "
"standard_count = daily_stats.standard_count + EXCLUDED.standard_count, "
"urgent_count = daily_stats.urgent_count + EXCLUDED.urgent_count",
(paris_today(), 0 if is_urgent else 1, 1 if is_urgent else 0)
)
conn.commit()
except Exception as e: print(f"⚠️ db_inc_stat : {e}", flush=True)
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
cutoff = paris_now().replace(tzinfo=None) - timedelta(hours=SITE_DEAL_TTL_HOURS)
cur.execute("SELECT deal_id, title, price, old_price, discount, affiliate_url, amazon_url, asin, image_url, published_at FROM published_deals WHERE published_at > %s ORDER BY published_at DESC LIMIT %s", (cutoff, limit))
rows = cur.fetchall()
return [{"deal_id": r[0], "title": r[1], "price": r[2], "old_price": r[3], "discount": r[4], "affiliate_url": r[5], "amazon_url": r[6], "asin": r[7], "image_url": r[8], "published_at": r[9]} for r in rows]
except Exception as e:
print(f"⚠️ db_get_published : {e}", flush=True); return []
finally: conn.close()

def db_record_click(deal_id: str, button_type: str):
conn = db_connect()
if not conn: return
try:
with conn.cursor() as cur:
cur.execute("INSERT INTO click_stats (deal_id, button_type) VALUES (%s, %s)", (deal_id, button_type))
conn.commit()
except Exception as e: print(f"⚠️ db_record_click : {e}", flush=True)
finally: conn.close()

def db_get_click_stats() -> list[dict]:
conn = db_connect()
if not conn: return []
try:
with conn.cursor() as cur:
cur.execute("""
SELECT p.deal_id, p.title,
COALESCE(SUM(CASE WHEN c.button_type='voir' THEN 1 ELSE 0 END), 0),
COALESCE(SUM(CASE WHEN c.button_type='achat' THEN 1 ELSE 0 END), 0),
COALESCE(SUM(CASE WHEN c.button_type='panier' THEN 1 ELSE 0 END), 0),
COALESCE(SUM(CASE WHEN c.button_type='historique' THEN 1 ELSE 0 END), 0)
FROM published_deals p
LEFT JOIN click_stats c ON c.deal_id = p.deal_id
GROUP BY p.deal_id, p.title, p.published_at
ORDER BY p.published_at DESC
LIMIT 20
""")
rows = cur.fetchall()
return [{"deal_id": r[0], "title": r[1], "voir": r[2], "achat": r[3], "panier": r[4], "historique": r[5]} for r in rows]
except Exception as e: print(f"⚠️ db_get_click_stats : {e}", flush=True); return []
finally: conn.close()

def db_get_url_for_click(deal_id: str, button_type: str) -> str | None:
conn = db_connect()
if not conn: return None
try:
with conn.cursor() as cur:
cur.execute("SELECT affiliate_url, amazon_url, asin FROM published_deals WHERE deal_id = %s", (deal_id,))
row = cur.fetchone()
if not row: return None
affiliate_url, amazon_url, asin = row
if button_type == "voir": return affiliate_url
if button_type == "achat": return build_cart_url(asin or "", amazon_url or "", ref="flashdeal_direct")
if button_type == "panier": return build_cart_url(asin or "", amazon_url or "", ref="flashdeal_cart")
if button_type == "historique": return build_keepa_url(asin or "", amazon_url or "")
return affiliate_url
except Exception: return None
finally: conn.close()

---------- HELPERS PANIER & KEEPA ----------
def build_cart_url(asin: str, amazon_url: str = "", ref: str = "") -> str:
if not asin: return ""
m = re.search(r"amazon.([a-z.]+)", amazon_url or "")
domain = f"amazon.{m.group(1)}" if m else "amazon.fr"
ref_param = f"&ref_={ref}" if ref else ""
return f"https://www.{domain}/gp/aws/cart/add.html?ASIN.1={asin}&Quantity.1=1&tag={AFFILIATE_TAG}{ref_param}"

def build_keepa_url(asin: str, amazon_url: str = "") -> str:
if not asin: return ""
domain = "fr"
m = re.search(r"amazon.([a-z.]+)", amazon_url or "")
if m: domain = m.group(1)
mapping = {"fr": "1", "com": "1", "be": "1", "co.uk": "2", "uk": "2", "de": "3", "it": "4", "es": "5", "ca": "6"}
keepa_code = mapping.get(domain, "1")
return f"https://keepa.com/#!product/{keepa_code}-{asin}"

---------- IMAGE COMPOSITE v5.6 ----------
def _get_font(size: int, bold: bool = True):
try:
path = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
return ImageFont.truetype(path, size)
except Exception:
try:
return ImageFont.truetype("DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf", size)
except Exception:
return ImageFont.load_default()

def _wrap_text(draw, text, font, max_width, max_lines=2):
words = (text or "").split()
lines = []
current = ""
for w in words:
test = (current + " " + w).strip()
if draw.textlength(test, font=font) <= max_width:
current = test
else:
if current:
lines.append(current)
current = w
if len(lines) >= max_lines - 1:
break
if current and len(lines) < max_lines:
lines.append(current)
result = lines[:max_lines]
if len(result) == max_lines and len(" ".join(words)) > len(" ".join(result)):
while draw.textlength(result[-1] + "…", font=font) > max_width and len(result[-1]) > 3:
result[-1] = result[-1][:-1]
result[-1] = result[-1] + "…"
return result

def create_deal_image(amazon_image_url: str, deal: dict, remaining_str: str = "", is_deal_of_day: bool = False) -> bytes | None:
if not amazon_image_url:
return None
try:
r = requests.get(amazon_image_url, timeout=10, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"})
if r.status_code != 200:
return None
product = Image.open(io.BytesIO(r.content)).convert("RGBA")
product.thumbnail((600, 600), Image.LANCZOS)

W, H = 1080, 1350
canvas = Image.new("RGB", (W, H), (255, 255, 255))
draw = ImageDraw.Draw(canvas)

for y in range(H):
ratio = y / H
gray = int(255 - (ratio * 12))
draw.line([(0, y), (W, y)], fill=(gray, gray, gray))

draw.rectangle([0, 0, W, 10], fill=(255, 107, 53))
draw.rectangle([0, H - 10, W, H], fill=(255, 107, 53))

try:
lr = requests.get(LOGO_URL, timeout=8, headers={"User-Agent": "Mozilla/5.0"})
if lr.status_code == 200:
logo = Image.open(io.BytesIO(lr.content)).convert("RGBA")
logo.thumbnail((90, 90), Image.LANCZOS)
canvas.paste(logo, (24, 24), logo)
except Exception:
pass

f_badge = _get_font(26, bold=True)
badge_text = "✓ Vérifié FlashDeal"
bw_badge = draw.textlength(badge_text, font=f_badge) + 44
draw.rounded_rectangle([150, 48, 150 + bw_badge, 108], radius=30, fill=(17, 17, 17))
draw.text((172, 62), badge_text, font=f_badge, fill=(255, 255, 255))

bandeau_y = 130
bandeau_h = 96
draw.rectangle([0, bandeau_y, W, bandeau_y + bandeau_h], fill=(220, 38, 38))
draw.rectangle([0, bandeau_y + bandeau_h, W, bandeau_y + bandeau_h + 4], fill=(180, 30, 30))
bandeau_text = "★ DEAL DU JOUR ★"
f_bandeau = _get_font(64, bold=True)
bt_w = draw.textlength(bandeau_text, font=f_bandeau)
draw.text(((W - bt_w) // 2, bandeau_y + 12), bandeau_text, font=f_bandeau, fill=(255, 255, 255))

cx, cy = 540, 600
circle_r = 360
draw.ellipse([cx - circle_r - 4, cy - circle_r - 4, cx + circle_r + 4, cy + circle_r + 4], fill=(240, 240, 242))
draw.ellipse([cx - circle_r, cy - circle_r, cx + circle_r, cy + circle_r], fill=(255, 255, 255))

px = cx - product.width // 2
py = cy - product.height // 2
canvas.paste(product, (px, py), product)

category = deal_category(deal)
brand = extract_brand(deal.get("title", ""))
f_small = _get_font(28, bold=True)
badges = [category]
if brand:
badges.append(brand)
total_w = 0
for b in badges:
total_w += draw.textlength(b, font=f_small) + 56
total_w += 20 * (len(badges) - 1)
bx = (W - total_w) // 2
by = 990
for b in badges:
bw2 = draw.textlength(b, font=f_small) + 56
draw.rounded_rectangle([bx, by, bx + bw2, by + 62], radius=31, fill=(230, 230, 235))
draw.text((bx + 28, by + 14), b, font=f_small, fill=(40, 40, 40))
bx += bw2 + 20

title_text = deal.get("title", "Deal Amazon")
f_title = _get_font(42, bold=True)
title_lines = _wrap_text(draw, title_text, f_title, 600, max_lines=2)
title_y = 1090
for i, line in enumerate(title_lines):
draw.text((40, title_y + i * 54), line, font=f_title, fill=(29, 29, 31))

price = deal.get("price") or ""
old_price = deal.get("old_price") or ""
discount = deal.get("discount")

price_zone_left = 680
price_right_edge = W - 40
price_zone_width = price_right_edge - price_zone_left

if old_price:
old_text = f"{old_price} €"
size_old = 40
f_old = _get_font(size_old, bold=True)
while draw.textlength(old_text, font=f_old) > price_zone_width and size_old > 24:
size_old -= 2
f_old = _get_font(size_old, bold=True)
ow = draw.textlength(old_text, font=f_old)
ox = price_right_edge - ow
oy = 1085
draw.text((ox, oy), old_text, font=f_old, fill=(120, 120, 120))
bbox = draw.textbbox((ox, oy), old_text, font=f_old)
draw.line([(bbox[0], (bbox[1] + bbox[3]) // 2), (bbox[2], (bbox[1] + bbox[3]) // 2)], fill=(120, 120, 120), width=3)

if price:
price_text = f"{price} €"
size_price = 88
f_price = _get_font(size_price, bold=True)
while draw.textlength(price_text, font=f_price) > price_zone_width and size_price > 44:
size_price -= 4
f_price = _get_font(size_price, bold=True)
pw = draw.textlength(price_text, font=f_price)
px_price = price_right_edge - pw
py_price = 1125
draw.text((px_price + 3, py_price + 4), price_text, font=f_price, fill=(200, 180, 180))
draw.text((px_price, py_price), price_text, font=f_price, fill=(220, 38, 38))

if discount:
disc_text = f"-{discount}%"
size_disc = 42
f_disc = _get_font(size_disc, bold=True)
dw = draw.textlength(disc_text, font=f_disc) + 44
if dw > price_zone_width:
dw = price_zone_width
dx = price_right_edge - dw
dy = 1225
draw.rounded_rectangle([dx, dy, dx + dw, dy + 62], radius=31, fill=(220, 38, 38))
tw = draw.textlength(disc_text, font=f_disc)
draw.text((dx + (dw - tw) // 2, dy + 8), disc_text, font=f_disc, fill=(255, 255, 255))

if old_price and price:
try:
econ = float(old_price.replace(",", ".")) - float(price.replace(",", "."))
if econ > 0:
econ_num = f"{econ:.2f}".replace(".", ",") + " €"
f_econ = _get_font(24, bold=True)
econ_text = f"Économisez {econ_num}"
ew = draw.textlength(econ_text, font=f_econ) + 40
if ew > price_zone_width:
ew = price_zone_width
ex = price_right_edge - ew
ey = 1295
if ey + 40 > H - 15:
ey = H - 15 - 40
draw.rounded_rectangle([ex, ey, ex + ew, ey + 40], radius=20, fill=(46, 125, 50))
draw.text((ex + 20, ey + 6), econ_text, font=f_econ, fill=(255, 255, 255))
except ValueError:
pass

buf = io.BytesIO()
canvas.save(buf, format="PNG", optimize=True)
return buf.getvalue()
except Exception as e:
print(f"⚠️ create_deal_image : {e}", flush=True)
return None

def save_deal_image_to_disk(deal_id: str, img_bytes: bytes) -> str | None:
if init_cloudinary():
try:
public_id = _safe_deal_filename(deal_id)
res = cloudinary.uploader.upload(
io.BytesIO(img_bytes),
folder="flashdeal/deals",
public_id=public_id,
overwrite=True,
resource_type="image",
)
secure_url = res.get("secure_url")
if secure_url:
print(f"☁️ Cloudinary OK : {secure_url}", flush=True)
return secure_url
except Exception as e:
print(f"⚠️ Upload Cloudinary échoué ({e}) → repli local", flush=True)

try:
os.makedirs(DEAL_IMAGES_DIR, exist_ok=True)
fname = _safe_deal_filename(deal_id) + ".png"
fpath = os.path.join(DEAL_IMAGES_DIR, fname)
with open(fpath, "wb") as f:
f.write(img_bytes)
_cleanup_old_images()
return deal_image_public_url(deal_id)
except Exception as e:
print(f"⚠️ save_deal_image_to_disk : {e}", flush=True)
return None

---------- CAPTIONS & RÉSEAUX ----------
def build_social_caption(deal: dict, platform: str = "instagram") -> str:
title = deal["title"][:200]
emoji, label = deal_score(deal)
category = deal_category(deal)
lines = [f"{emoji} {title} [{label}]", ""]
if deal.get("old_price"):
lines.append(f"Prix habituel : {deal['old_price']} €")
if deal.get("price"): lines.append(f"💰 {deal['price']} €")
if deal.get("discount"): lines.append(f"📉 -{deal['discount']}%")
if deal.get("old_price") and deal.get("price"):
try:
econ = float(deal["old_price"].replace(",", ".")) - float(deal["price"].replace(",", "."))
if econ > 0: lines.append(f"💸 Économisez {econ:.2f} €".replace(".", ","))
except ValueError: pass
lines.append("")
if platform == "facebook":
lines.append(f"👉 Voir l'offre Amazon : {deal['affiliate_url']}")
lines.append("(Lien affilié Amazon)")
lines.append("")
lines.append(f"🌐 Voir tous les deals : {WEBHOOK_BASE_URL.replace('https://', '')}/deals")
lines.append("📸 Insta : instagram.com/flashdeal.officiel")
lines.append("📢 Telegram : t.me/FlashDealFr")
elif platform == "instagram":
lines.append("👉 Profitez de l'offre via le lien en bio !")
else:
lines.append(f"👉 Voir l'offre Amazon : {deal['affiliate_url']}")
lines.append("(Lien affilié Amazon)")
lines.append("")
lines.append("🔗 Lien en bio pour en profiter !")
lines.append("")
lines.append(get_hashtags(deal["title"], category))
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
for attempt in range(6):
time.sleep(2)
try:
r_st = requests.get(f"{IG_GRAPH_URL}/{container_id}", params={"fields": "status_code", "access_token": IG_ACCESS_TOKEN}, timeout=10)
st = r_st.json()
status = st.get("status_code", "")
print(f"📸 Container IG status : {status} (tentative {attempt + 1}/6)", flush=True)
if status == "FINISHED": break
if status == "ERROR":
print(f"⚠️ Container IG en erreur : {st}", flush=True); return False
except Exception as e:
print(f"⚠️ Check status IG : {e}", flush=True)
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
print(f"✅ Publié sur Facebook (texte) : {data['id']}"
