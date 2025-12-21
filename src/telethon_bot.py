# telethon_bot.py
import os
import asyncio
import sqlite3
import logging
import time
import random
from pathlib import Path
from typing import Optional, List
from dotenv import load_dotenv
from requests import HTTPError

from telethon import TelegramClient
from telethon.tl.types import MessageMediaPhoto, MessageMediaDocument
from telethon.errors.rpcerrorlist import FileReferenceExpiredError

# Локальні модулі
from src import filter_core
from src.discord_notify import send_file, send_image_url
from src.sauce_direct import SauceQuotaError

# ---- Конфіг з .env ----
load_dotenv()

API_ID = int(os.getenv("TELEGRAM_API_ID", "0"))
API_HASH = os.getenv("TELEGRAM_API_HASH", "")
SESSION_FILE = os.getenv("TELEGRAM_STATE_DB", "data/tg_session")
SOURCE_CHAT = os.getenv("TELEGRAM_SOURCE_CHAT", "").strip()
DOWNLOAD_DIR = Path(os.getenv("TELEGRAM_DOWNLOAD_DIR", "data/inbox"))
DB_PATH = Path(os.getenv("TG_QUEUE_DB", "data/tg_queue.db"))

# Batching
BATCH_SIZE = int(os.getenv("BATCH_SIZE", "5"))
BATCH_INTERVAL_HOURS = float(os.getenv("BATCH_INTERVAL_HOURS", "3"))

# Throttling
FILTER_COOLDOWN = float(os.getenv("FILTER_COOLDOWN_SEC", "1.0"))
SAUCE_RETRIES = int(os.getenv("SAUCE_RETRIES", "5"))
SAUCE_BACKOFF_BASE = float(os.getenv("SAUCE_BACKOFF_BASE", "30"))
SAUCE_BACKOFF_MAX  = float(os.getenv("SAUCE_BACKOFF_MAX",  "900"))

# NEW: глобальна пауза між запитами до SauceNAO (≈15 хв із запасом під 95/доба)
SAUCE_GLOBAL_DELAY_SEC = float(os.getenv("SAUCE_GLOBAL_DELAY_SEC", "910"))
# NEW: ковзна квота (щоб не вискакувати за 100/24h). 95 з запасом у 5.
SAUCE_DAILY_LIMIT = int(os.getenv("SAUCE_DAILY_LIMIT", "95"))
SAUCE_WINDOW_SEC = int(os.getenv("SAUCE_WINDOW_SEC", str(24 * 3600)))

# Discord
DISCORD_OK = os.getenv("DISCORD_WEBHOOK_OK", "")
DISCORD_MOD = os.getenv("DISCORD_WEBHOOK_MOD", "")

# Logging
LOGDIR = Path("logs")
LOGDIR.mkdir(parents=True, exist_ok=True)
_LOG_FORMAT = "%(asctime)s %(levelname)s %(message)s"
logging.basicConfig(
    filename=LOGDIR / "telethon_bot.log",
    level=logging.INFO,
    format=_LOG_FORMAT,
)
log = logging.getLogger("telethon_bot")

# Also log to console so it doesn't look "stuck"
try:
    _console = logging.StreamHandler()
    _console.setLevel(logging.INFO)
    _console.setFormatter(logging.Formatter(_LOG_FORMAT))
    root_logger = logging.getLogger()
    if not any(isinstance(h, logging.StreamHandler) for h in root_logger.handlers):
        root_logger.addHandler(_console)
except Exception:
    pass

# Ensure dirs
DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)
DB_PATH.parent.mkdir(parents=True, exist_ok=True)


def _redact(val: str) -> str:
    v = (val or "").strip()
    if not v:
        return "<empty>"
    if len(v) <= 8:
        return "***"
    return f"***{v[-4:]}"


def preflight_print():
    """Print a minimal, non-secret startup summary (helps when bot seems idle)."""
    try:
        from src.settings import SAUCE_API_KEY
    except Exception:
        SAUCE_API_KEY = ""

    log.info("=== Preflight ===")
    log.info("TELEGRAM_SOURCE_CHAT=%s", SOURCE_CHAT or "<empty>")
    log.info("SESSION_FILE=%s", str(SESSION_FILE))
    log.info("DOWNLOAD_DIR=%s", str(DOWNLOAD_DIR))
    log.info("TG_QUEUE_DB=%s", str(DB_PATH))
    log.info("DISCORD_WEBHOOK_OK=%s", _redact(DISCORD_OK))
    log.info("DISCORD_WEBHOOK_MOD=%s", _redact(DISCORD_MOD))
    log.info("SAUCE_API_KEY=%s", _redact(SAUCE_API_KEY))
    log.info("BATCH_SIZE=%s BATCH_INTERVAL_HOURS=%s", BATCH_SIZE, BATCH_INTERVAL_HOURS)
    log.info("SAUCE_GLOBAL_DELAY_SEC=%s FILTER_COOLDOWN_SEC=%s", SAUCE_GLOBAL_DELAY_SEC, FILTER_COOLDOWN)
    log.info("=================")

# ---- DB: processed messages + queue + meta ----
def init_db(conn: sqlite3.Connection):
    conn.execute("""
      CREATE TABLE IF NOT EXISTS processed (
        chat_id INTEGER,
        msg_id INTEGER,
        PRIMARY KEY(chat_id, msg_id)
      )
    """)
    conn.execute("""
      CREATE TABLE IF NOT EXISTS queue (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        file_path TEXT,
        added_ts INTEGER
      )
    """)
    conn.execute("""
      CREATE TABLE IF NOT EXISTS meta (
        k TEXT PRIMARY KEY,
        v TEXT
      )
    """)
    conn.commit()

def meta_get(conn: sqlite3.Connection, key: str) -> Optional[str]:
    row = conn.execute("SELECT v FROM meta WHERE k=?", (key,)).fetchone()
    return row[0] if row else None

def meta_set(conn: sqlite3.Connection, key: str, val: str):
    conn.execute("REPLACE INTO meta(k, v) VALUES(?,?)", (key, val))
    conn.commit()

def mark_processed(conn: sqlite3.Connection, chat_id: int, msg_id: int):
    conn.execute("INSERT OR IGNORE INTO processed(chat_id, msg_id) VALUES(?,?)", (chat_id, msg_id))
    conn.commit()

def is_processed(conn: sqlite3.Connection, chat_id: int, msg_id: int) -> bool:
    cur = conn.execute("SELECT 1 FROM processed WHERE chat_id=? AND msg_id=? LIMIT 1", (chat_id, msg_id)).fetchone()
    return cur is not None

def enqueue_file(conn: sqlite3.Connection, path: str):
    conn.execute("INSERT INTO queue(file_path, added_ts) VALUES(?,?)", (str(path), int(time.time())))
    conn.commit()

def dequeue_batch(conn: sqlite3.Connection, n: int) -> List[str]:
    rows = conn.execute("SELECT id, file_path FROM queue ORDER BY id ASC LIMIT ?", (n,)).fetchall()
    ids = [r[0] for r in rows]
    paths = [r[1] for r in rows]
    if ids:
        conn.execute(f"DELETE FROM queue WHERE id IN ({','.join('?'*len(ids))})", ids)
        conn.commit()
    return paths

def queue_size(conn: sqlite3.Connection) -> int:
    r = conn.execute("SELECT COUNT(*) FROM queue").fetchone()
    return int(r[0])

# ---- Sauce throttle with global pause ----
class SauceThrottle:
    def __init__(self, base: float, max_delay: float):
        self.base = base
        self.max = max_delay
        self._backoff = 0.0
        self._next_ok_at = 0.0
        self._sem = asyncio.Semaphore(1)  # 1 запит до фільтра одночасно

        # NEW: параметризована добова квота (ковзне вікно)
        self.daily_limit = SAUCE_DAILY_LIMIT
        self.window_sec = SAUCE_WINDOW_SEC
        self.requests = []

    def enforce_daily_limit(self):
        now = time.time()
        # чистимо старі таймстемпи за межами 24h вікна
        self.requests = [t for t in self.requests if now - t < self.window_sec]
        if len(self.requests) >= self.daily_limit:
            next_ok = self.requests[0] + self.window_sec
            wait_for = max(0, next_ok - now)
            log.warning("[SAUCE] Daily limit hit, sleeping for %.2fh", wait_for / 3600.0)
            time.sleep(wait_for)
        self.requests.append(now)

    async def acquire(self):
        await self._sem.acquire()

    def release(self):
        try:
            self._sem.release()
        except ValueError:
            pass

    async def wait(self):
        now = time.time()
        if now < self._next_ok_at:
            await asyncio.sleep(self._next_ok_at - now)

    def on_success(self):
        if self._backoff > 0:
            self._backoff = max(0.0, self._backoff * 0.5)
        self._next_ok_at = time.time() + self._backoff

    def on_429(self):
        self._backoff = max(self.base, self._backoff * 2 or self.base)
        self._backoff = min(self._backoff, self.max)
        self._next_ok_at = time.time() + self._backoff

sauce_gate = SauceThrottle(SAUCE_BACKOFF_BASE, SAUCE_BACKOFF_MAX)

# ---- Filtering wrapper (sync function is in filter_core) ----
async def run_filter(path: str):
    await sauce_gate.acquire()
    try:
        for attempt in range(1, SAUCE_RETRIES + 1):
            await sauce_gate.wait()

            # NEW: ковзна добова квота (95/24h за замовчуванням)
            await asyncio.to_thread(sauce_gate.enforce_daily_limit)

            # NEW: глобальна пауза між зверненнями до SauceNAO (~15 хв + джитер)
            delay = SAUCE_GLOBAL_DELAY_SEC + random.uniform(1.0, 5.0)
            log.info("[SAUCE] Global delay before request: %.1fs", delay)
            await asyncio.sleep(delay)

            try:
                res = await asyncio.to_thread(filter_core.filter_image, path, True)
                sauce_gate.on_success()
                await asyncio.sleep(FILTER_COOLDOWN + random.uniform(0.05, 0.35))
                return res
            except SauceQuotaError as sqe:
                # Квота SauceNAO: переходимо в “глобальну паузу”, як і для 429
                log.warning("Sauce quota hit for %s: %s. Backing off...", path, sqe)
                sauce_gate.on_429()
                # Перетворимо в контрольовану помилку, щоб crawl_channel не маркував message як processed
                raise RuntimeError("sauce_temp_block")
            except HTTPError as he:
                code = getattr(he.response, "status_code", None)
                if code == 429:
                    log.warning("429 on %s (attempt %s/%s). Backing off...", path, attempt, SAUCE_RETRIES)
                    sauce_gate.on_429()
                    continue
                raise
    finally:
        sauce_gate.release()
    raise RuntimeError("sauce_temp_block")


# ---- Download media helper ----
async def download_media_and_return_path(client: TelegramClient, message, dest_dir: Path) -> Optional[Path]:
    """
    Качає медіа з повідомлення. Якщо file_reference протух —
    перевитягуємо свіже повідомлення і пробуємо ще раз.
    Відсікаємо view-once / TTL медіа, бо їх качати не можна.
    """
    # 1) миттєва перевірка на самознищуване медіа
    try:
        media = getattr(message, "media", None)
        ttl = getattr(media, "ttl_seconds", None)
        if ttl:  # view-once / тимчасові
            log.info("Skip TTL media (msg_id=%s, ttl=%s)", getattr(message, "id", "?"), ttl)
            return None
    except Exception:
        pass

    # 2) до 3 спроб із рефрешем file_reference
    attempts = 0
    while attempts < 3:
        attempts += 1
        try:
            fn = await client.download_media(message, file=dest_dir)
            if not fn:
                return None
            return Path(fn)
        except FileReferenceExpiredError:
            # освіжаємо повідомлення і повторюємо
            try:
                # витягнути peer для get_messages
                peer = getattr(message, "peer_id", None) or getattr(message, "chat_id", None)
                if peer is None:
                    # запасний варіант: з entity всередині message
                    peer = getattr(message, "input_chat", None) or getattr(message, "to_id", None)

                fresh = await client.get_messages(peer, ids=getattr(message, "id", None))
                if not fresh:
                    log.warning("File reference expired and failed to refetch msg_id=%s", getattr(message, "id", "?"))
                    return None
                message = fresh  # оновили посилання
                log.info("Refreshed message for expired file_reference (msg_id=%s, attempt=%s)", getattr(message, "id", "?"), attempts)
                continue
            except Exception as e:
                log.exception("Refetch after FileReferenceExpiredError failed: %s", e)
                return None
        except Exception as e:
            log.exception("download_media failed: %s", e)
            return None

    # якщо всі спроби згоріли
    log.warning("download_media exhausted retries for msg_id=%s", getattr(message, "id", "?"))
    return None

# ---- Batch sender task ----
async def batch_sender_task(conn: sqlite3.Connection):
    """
    Кожні BATCH_INTERVAL_HOURS відправляє до BATCH_SIZE файлів у Discord.
    Якщо в черзі >= BATCH_SIZE — відправляє одразу (але не частіше ніж інтервал).
    """
    last_send = 0.0
    interval_sec = BATCH_INTERVAL_HOURS * 3600.0
    while True:
        try:
            now = time.time()
            size = queue_size(conn)
            log.debug("Batch sender idle: queue_size=%s last_send_age=%.1fs", size, (now - last_send) if last_send else -1.0)
            if size >= BATCH_SIZE or (size > 0 and (now - last_send) >= interval_sec):
                batch = dequeue_batch(conn, BATCH_SIZE)
                if batch:
                    log.info("Sending batch of %s files to Discord", len(batch))
                    for p in batch:
                        try:
                            if DISCORD_OK:
                                ok = await asyncio.to_thread(send_file, DISCORD_OK, "", p)
                                if not ok:
                                    log.warning("Discord send_file returned False for %s", p)
                            else:
                                log.info("DISCORD_WEBHOOK_OK not set; skipping send for %s", p)
                        except Exception as e:
                            log.exception("Failed to send %s to Discord: %s", p, e)
                    last_send = now
            await asyncio.sleep(10.0)
        except Exception as e:
            log.exception("batch_sender failed: %s", e)
            await asyncio.sleep(10.0)

# ---- Main crawling and processing ----
async def crawl_channel(client: TelegramClient, conn: sqlite3.Connection, source: str):
    """
    Проходить усю історію від найстарішого до найновішого.
    Завантажує фото, фільтрує, кладе дозволені у чергу. При 429 ставить глобальну паузу.
    """
    # Check global pause
    try:
        pause_until = float(meta_get(conn, "sauce_pause_until") or "0")
    except Exception:
        pause_until = 0.0
    now = time.time()
    if pause_until > now:
        sleep_for = min(900.0, pause_until - now)
        log.warning("Sauce paused until %.0f, sleeping for %.1fs", pause_until, sleep_for)
        await asyncio.sleep(sleep_for)

    # Resolve entity
    entity = await client.get_entity(source)
    log.info("Start iter_messages for %s", source)

    async for msg in client.iter_messages(entity, limit=None, reverse=True):
        try:
            if not msg or not getattr(msg, "id", None):
                continue
            chat_id = getattr(msg.to_id, "channel_id", None) or (msg.chat_id or (entity.id if hasattr(entity, 'id') else None))
            if chat_id is None:
                chat_id = getattr(entity, "id", None) or 0

            if is_processed(conn, chat_id, msg.id):
                continue

            # Detect images
            has_image = False
            if msg.photo:
                has_image = True
            elif msg.document:
                mtype = getattr(msg.document, "mime_type", "") or ""
                if mtype.startswith("image/"):
                    has_image = True

            if not has_image:
                mark_processed(conn, chat_id, msg.id)
                continue

            # Download
            path = await download_media_and_return_path(client, msg, DOWNLOAD_DIR)
            if not path:
                mark_processed(conn, chat_id, msg.id)
                continue

            # Filter
            try:
                result = await run_filter(str(path))
                try:
                    lims = (result or {}).get("sauce_limits") or {}
                    if lims:
                        log.info(
                            "Sauce quota: short %s/%s, long %s/%s, acct=%s, status=%s, min_sim=%s",
                            lims.get("short_remaining"), lims.get("short_limit"),
                            lims.get("long_remaining"), lims.get("long_limit"),
                            lims.get("account_type"), lims.get("status"),
                            lims.get("minimum_similarity"),
                        )
                except Exception:
                    pass
            except RuntimeError as e:
                if str(e) == "sauce_temp_block":
                    pause_until = time.time() + max(SAUCE_BACKOFF_BASE, 60.0)
                    meta_set(conn, "sauce_pause_until", str(pause_until))
                    log.warning("Sauce temp block, pausing until %.0f", pause_until)
                    return
                else:
                    log.exception("Unexpected runtime filter error for %s: %s", path, e)
                    mark_processed(conn, chat_id, msg.id)
                    continue
            except HTTPError as he:
                log.exception("HTTP error for %s: %s", path, he)
                mark_processed(conn, chat_id, msg.id)
                continue
            except SauceQuotaError as qe:
                # 200 OK, але всередині квота — ставимо коротку глобальну паузу (30с за замовчуванням)
                pause_until = time.time() + max(qe.retry_after, SAUCE_BACKOFF_BASE, 30.0)
                meta_set(conn, "sauce_pause_until", str(pause_until))
                log.warning("Sauce quota hit (short_rem=%s,long_rem=%s). Pausing until %.0f",
                            qe.short_remaining, qe.long_remaining, pause_until)
                # НЕ позначаємо processed — повернемося до цього msg наступним колом
                return
            except Exception as e:
                log.exception("Filter failed for %s: %s", path, e)
                mark_processed(conn, chat_id, msg.id)
                continue

            decision = result.get("decision", {})
            allow = decision.get("allow", True)
            ext_urls = result.get("ext_urls", [])

            if not ext_urls:
                allow = False
                log.info("Skipped %s (msg=%s): no matches on SauceNAO", path, msg.id)

            if allow:
                enqueue_file(conn, str(path))
                log.info("Enqueued %s (msg=%s) -> allowed", path, msg.id)
            else:
                log.info("Blocked %s (msg=%s) -> %s", path, msg.id, decision.get("reason"))
                if DISCORD_MOD:
                    msg_text = f"⛔ Blocked\nReason: {decision.get('reason')}\nSource msg_id: {msg.id}"
                    await asyncio.to_thread(send_text_safe, DISCORD_MOD, msg_text)

            mark_processed(conn, chat_id, msg.id)

        except Exception as e:
            log.exception("Error processing msg %s: %s", getattr(msg, "id", "<no id>"), e)
            try:
                chat_id = chat_id if 'chat_id' in locals() else 0
                mark_processed(conn, chat_id, msg.id)
            except Exception:
                pass

def send_text_safe(webhook: str, text: str):
    try:
        return send_text(webhook, text)
    except Exception as e:
        log.exception("send_text failed: %s", e)
        return False

# send_text імпортуємо після визначення send_text_safe (на випадок циклів)
try:
    from src.discord_notify import send_text
except Exception:
    def send_text(*a, **k):
        log.warning("discord_notify.send_text not available")
        return False

# ---- Entrypoint ----
async def main():
    preflight_print()

    if not API_ID or not API_HASH:
        print("TELEGRAM_API_ID / TELEGRAM_API_HASH not set in env")
        return

    if not SOURCE_CHAT:
        print("TELEGRAM_SOURCE_CHAT not set in env")
        return

    if not (DISCORD_OK or DISCORD_MOD):
        log.warning("No Discord webhooks set (DISCORD_WEBHOOK_OK / DISCORD_WEBHOOK_MOD). Bot will run but nothing will be sent to Discord.")

    client = TelegramClient(str(SESSION_FILE), API_ID, API_HASH)
    await client.start()
    print("Telethon client started")

    conn = sqlite3.connect(str(DB_PATH))
    init_db(conn)

    asyncio.create_task(batch_sender_task(conn))

    # Вічний цикл проходів: якщо отримали глобальну паузу — crawl повертається,
    # і ми зайдемо знову після короткої затримки.
    while True:
        try:
            await crawl_channel(client, conn, SOURCE_CHAT)
        except Exception as e:
            log.exception("crawl_channel crashed: %s", e)
        await asyncio.sleep(5.0)

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("Interrupted; exiting")
