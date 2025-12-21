# Image Filter Bot (NSFW - to SFW(Almost :| ))

Цей бот призначений для фільтрації зображень у Telegram з використанням SauceNAO та інших сервісів (Danbooru, Gelbooru, Yandere). Він перевіряє зображення на наявність дублікатів або небажаного контенту та може надсилати сповіщення у Discord.

## Функціонал

- Інтеграція з Telegram через Telethon.
- Пошук джерела зображення через SauceNAO.
- Перевірка тегів на Danbooru/Gelbooru/Yandere.
- Сповіщення у Discord (Webhooks).
- Локальне кешування результатів.

## Встановлення

1.  **Клонуйте репозиторій:**
    ```bash
    git clone <URL_ВАШОГО_РЕПОЗИТОРІЮ>
    cd image-filter-bot
    ```

2.  **Створіть віртуальне середовище:**
    ```bash
    python -m venv .venv
    # Windows
    .venv\Scripts\activate
    # Linux/macOS
    source .venv/bin/activate
    ```

3.  **Встановіть залежності:**
    ```bash
    pip install -r requirements.txt
    ```

4.  **Налаштування:**
        - Скопіюйте файл `.env.example` у `.env`:
            ```bash
            # Windows (PowerShell)
            Copy-Item .env.example .env
            # Linux/macOS
            cp .env.example .env
            ```
        - Відкрийте `.env` та заповніть необхідні API ключі (SauceNAO, Telegram API ID/Hash, Discord Webhooks тощо).

## Запуск

```bash
python -m src.telethon_bot
# або
python src/telethon_bot.py
```

## Структура проекту

- `src/` - Основний код бота.
- `data/` - Дані сесій та завантажені файли.
- `logs/` - Логи роботи.
- `tests/` - Тести.
