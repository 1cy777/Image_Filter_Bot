# Image Filter Bot

[![CI](https://github.com/1cy777/Image_Filter_Bot/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/1cy777/Image_Filter_Bot/actions/workflows/ci.yml)

Telegram image filtering bot based on SauceNAO and booru-style tag analysis.

The bot scans images from a Telegram chat/channel (via Telethon user-session), tries to identify their source,
analyzes associated tags, and filters potentially unsafe content.
Approved images can be forwarded to Discord via webhooks.

> ⚠️ This project aims to reduce unwanted content, not to guarantee 100% SFW results.

---

## Features

- Telegram user-session crawler (Telethon)
- Image source detection via SauceNAO
- Tag analysis using:
  - Danbooru
  - Gelbooru
  - Yande.re
- Blacklist / greylist content filtering
- Discord webhook integration
- Batch delivery to avoid spam
- Local caching / persistence (SQLite)
- Built-in rate limiting and quota handling

---

## Installation

1. **Clone the repository**

```bash
git clone https://github.com/1cy777/Image_Filter_Bot.git
cd image-filter-bot
```

2. **Create virtual environment**

```bash
python -m venv .venv
```

Activate it:

```powershell
# Windows (PowerShell)
.venv\Scripts\Activate.ps1
```

```bat
:: Windows (CMD)
.venv\Scripts\activate.bat
```

```bash
# Linux/macOS
source .venv/bin/activate
```

3. **Install dependencies**

```bash
pip install -r requirements.txt
```

4. **Configuration**

Copy `.env.example` to `.env`:

```bash
# Windows (PowerShell)
Copy-Item .env.example .env

# Linux/macOS
cp .env.example .env
```

Fill in required API keys:

- Telegram API ID / Hash
- SauceNAO API key
- Discord webhooks
- Optional booru API credentials

---

## Usage

```bash
python -m src.telethon_bot
# or
python src/telethon_bot.py
```

The bot will:

- Scan the configured Telegram chat
- Download images locally
- Filter content
- Queue allowed images
- Send them to Discord in batches

---

## Project Structure

- `src/` — core bot logic
- `data/` — session data, queue, downloaded images
- `logs/` — runtime logs
- `tests/` — tests

---

## Important Notes

- SauceNAO API has strict daily limits.
- Images without SauceNAO matches are skipped.
- Designed for long-running background usage.

---

## Disclaimer

This project is provided as-is.
The author is not responsible for misuse or incorrect filtering results.

---

## License

MIT — see LICENSE.

---

## Contributing

PRs are welcome. See [CONTRIBUTING.md](CONTRIBUTING.md).

## Security

If you discover a security issue, please follow [SECURITY.md](SECURITY.md).
