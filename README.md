# ⚡ FlashDeal

Bot de bons plans Amazon France, automatisé de la recherche à la publication.

👉 **Site en ligne : [flashdeal-bot.onrender.com/deals](https://flashdeal-bot.onrender.com/deals)**

👉 **Canal Telegram : [@FlashDealFr](https://t.me/FlashDealFr)**

## En chiffres

- Environ **4 000 lignes** de Python
- **15 flux RSS** surveillés automatiquement
- **7 services connectés** : Telegram, Facebook, Instagram, Cloudinary, Groq, GitHub, Neon (base de données)
- Publication sur **3 réseaux** et un site web

## Ce que fait le projet

1. **Recherche** les promotions dans des flux RSS (Dealabs, Méga Bonnes Affaires)
2. **Filtre** les deals par thème : maison, cuisine, beauté, déco, jardin
3. **Soumet** chaque deal à une validation humaine dans un groupe Telegram
4. **Publie** sur Telegram, Facebook, Instagram et un mini-site
5. **Affiche** les liens affiliés en toute transparence

Un assistant IA intégré au bot peut proposer des modifications du code, appliquées seulement après validation.

## Points techniques

- Réception des messages Telegram par webhook, protégé par un jeton secret
- Validation humaine avant chaque publication
- Assistant IA : il propose une modification, affiche les différences, et attend la validation
- Quota quotidien, créneaux horaires de publication et statistiques de recherche

## Ce que ce projet démontre

- Mener un projet de l'idée à la mise en ligne
- Connecter plusieurs services entre eux et automatiser des tâches répétitives
- Héberger une application, gérer ses clés et maîtriser ses coûts
- Trouver l'origine d'une panne et la faire corriger
- Utiliser l'intelligence artificielle comme outil de travail, en gardant la décision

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

Projet personnel d'un autodidacte : conçu et piloté par moi, développé avec l'aide de l'intelligence artificielle.
