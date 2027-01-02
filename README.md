# ⚡ FlashDeal

Bot de bons plans Amazon France, automatisé de la recherche à la publication.

👉 Canal Telegram : [@FlashDealFr](https://t.me/FlashDealFr)

## Ce que fait le projet

1. **Recherche** les promotions dans des flux RSS (Dealabs, Méga Bonnes Affaires)
2. **Filtre** les deals par thème : maison, cuisine, beauté, déco, jardin
3. **Soumet** chaque deal à une validation humaine dans un groupe Telegram
4. **Publie** sur Telegram, Facebook, Instagram et un mini-site
5. **Affiche** les liens affiliés en toute transparence

Un assistant IA intégré au bot peut proposer des modifications du code, appliquées seulement après validation.

## Technologies

| Besoin | Outil |
|---|---|
| Langage | Python (python-telegram-bot, feedparser) |
| Hébergement | Render |
| Base de données | PostgreSQL (Neon) |
| Images | Cloudinary |
| IA | Groq |
| Surveillance | UptimeRobot |

## Configuration

Les clés ne sont **jamais** écrites dans le code : elles se règlent dans les variables d'environnement de Render.

| Variable | Rôle |
|---|---|
| `BOT_TOKEN` | Bot Telegram |
| `CHANNEL_ID`, `MOD_GROUP_ID`, `OWNER_ID` | Canal, groupe de modération, propriétaire |
| `DATABASE_URL` | Base de données |
| `AFFILIATE_TAG` | Identifiant Amazon Partenaires |
| `WEBHOOK_BASE_URL`, `WEBHOOK_SECRET` | Réception des messages Telegram |
| `CLOUDINARY_*` | Images |
| `FB_PAGE_ID`, `FB_PAGE_TOKEN` | Facebook |
| `IG_USER_ID`, `IG_ACCESS_TOKEN` | Instagram |
| `GROQ_API_KEY`, `GITHUB_TOKEN`, `GITHUB_REPO` | Assistant IA |

## Auteur

**Jeremy Corel**, autodidacte. Projet conçu et piloté par moi, développé avec l'aide de l'intelligence artificielle.
