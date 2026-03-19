import os
import asyncio
import logging
import time
import random
import sys
import uuid
import aiohttp
from aiohttp import web
from pathlib import Path
from typing import Optional, List
from dotenv import load_dotenv
from loguru import logger
from requests import HTTPError

from telethon import TelegramClient, events
from telethon.tl.types import MessageMediaPhoto, MessageMediaDocument
from telethon.errors.rpcerrorlist import FileReferenceExpiredError

# Local imports
from src import filter_core
from src.discord_notify import send_file, send_text
from src.sauce_direct import SauceQuotaError
from src.database import DatabaseSession, QueueRepository, HistoryRepository, MetaRepository

# ---- Config from .env ----
load_dotenv()

API_ID = int(os.getenv("TELEGRAM_API_ID", "0"))
API_HASH = os.getenv("TELEGRAM_API_HASH", "")
SESSION_FILE = os.getenv("TELEGRAM_STATE_DB", "data/tg_session")
SOURCE_CHAT = os.getenv("TELEGRAM_SOURCE_CHAT", "").strip()
DOWNLOAD_DIR = Path(os.getenv("TELEGRAM_DOWNLOAD_DIR", "data/inbox"))
DB_PATH = Path(os.getenv("TG_QUEUE_DB", "data/tg_queue.db"))

BATCH_SIZE = int(os.getenv("BATCH_SIZE", "5"))
BATCH_INTERVAL_HOURS = float(os.getenv("BATCH_INTERVAL_HOURS", "3"))

FILTER_COOLDOWN = float(os.getenv("FILTER_COOLDOWN_SEC", "1.0"))
SAUCE_RETRIES = int(os.getenv("SAUCE_RETRIES", "5"))
SAUCE_BACKOFF_BASE = float(os.getenv("SAUCE_BACKOFF_BASE", "30"))
SAUCE_BACKOFF_MAX  = float(os.getenv("SAUCE_BACKOFF_MAX",  "900"))
SAUCE_GLOBAL_DELAY_SEC = float(os.getenv("SAUCE_GLOBAL_DELAY_SEC", "910"))
SAUCE_DAILY_LIMIT = int(os.getenv("SAUCE_DAILY_LIMIT", "95"))
SAUCE_WINDOW_SEC = int(os.getenv("SAUCE_WINDOW_SEC", str(24 * 3600)))

DISCORD_OK = os.getenv("DISCORD_WEBHOOK_OK", "")
DISCORD_MOD = os.getenv("DISCORD_WEBHOOK_MOD", "")

# Configure loguru format with trace_id
logger.remove()
logger.add(
    sys.stderr, 
    level="INFO", 
    format="<green>{time:YYYY-MM-DD HH:mm:ss}</green> | <level>{level: <8}</level> | <cyan>{extra[trace_id]}</cyan> | <level>{message}</level>"
)
logger.add(
    "logs/bot.log", 
    level="INFO", 
    rotation="10 MB", 
    serialize=True
)
logger.configure(extra={"trace_id": "SYS"})

# Migrate Python logging to loguru
class InterceptHandler(logging.Handler):
    def emit(self, record):
        try:
            level = logger.level(record.levelname).name
        except ValueError:
            level = record.levelno
        frame, depth = logging.currentframe(), 2
        while frame and frame.f_code.co_filename == logging.__file__:
            frame = frame.f_back
            depth += 1
        logger.opt(depth=depth, exception=record.exc_info).log(level, record.getMessage())

logging.basicConfig(handlers=[InterceptHandler()], level=0, force=True)

DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)
DB_PATH.parent.mkdir(parents=True, exist_ok=True)

class Context:
    db: DatabaseSession
    queue: QueueRepository
    history: HistoryRepository
    meta: MetaRepository
    http_session: aiohttp.ClientSession

ctx = Context()

# ---- Sauce throttle with global pause ----
class SauceThrottle:
    def __init__(self, base: float, max_delay: float):
        self.base = base
        self.max = max_delay
        self._backoff = 0.0
        self._next_ok_at = 0.0
        self._sem = asyncio.Semaphore(1)

        self.daily_limit = SAUCE_DAILY_LIMIT
        self.window_sec = SAUCE_WINDOW_SEC
        self.requests = []

    def enforce_daily_limit(self):
        now = time.time()
        self.requests = [t for t in self.requests if now - t < self.window_sec]
        if len(self.requests) >= self.daily_limit:
            next_ok = self.requests[0] + self.window_sec
            wait_for = max(0, next_ok - now)
            logger.warning(f"[SAUCE] Daily limit hit, sleeping for {wait_for / 3600.0:.2f}h")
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

# ---- Filtering wrapper ----
async def run_filter(path: str):
    await sauce_gate.acquire()
    try:
        for attempt in range(1, SAUCE_RETRIES + 1):
            await sauce_gate.wait()
            await asyncio.to_thread(sauce_gate.enforce_daily_limit)
            
            delay = SAUCE_GLOBAL_DELAY_SEC + random.uniform(1.0, 5.0)
            logger.info(f"[SAUCE] Global delay before request: {delay:.1f}s")
            await asyncio.sleep(delay)

            try:
                res = await asyncio.to_thread(filter_core.filter_image, path, True)
                sauce_gate.on_success()
                await asyncio.sleep(FILTER_COOLDOWN + random.uniform(0.05, 0.35))
                return res
            except SauceQuotaError as sqe:
                logger.warning(f"Sauce quota hit for {path}: {sqe}. Backing off...")
                sauce_gate.on_429()
                raise RuntimeError("sauce_temp_block")
            except HTTPError as he:
                code = getattr(he.response, "status_code", None)
                if code == 429:
                    logger.warning(f"429 on {path} (attempt {attempt}/{SAUCE_RETRIES}). Backing off...")
                    sauce_gate.on_429()
                    continue
                raise
    finally:
        sauce_gate.release()
    raise RuntimeError("sauce_temp_block")

# ---- Batch sender task ----
async def batch_sender_task():
    """Reads from QueueRepository and sends batches asynchronously."""
    last_send = 0.0
    interval_sec = BATCH_INTERVAL_HOURS * 3600.0
    
    while True:
        try:
            now = time.time()
            if not DISCORD_OK:
                await asyncio.sleep(60.0)
                continue
                
            batch = ctx.queue.get_pending_batch(BATCH_SIZE)
            
            if batch and ((now - last_send) >= interval_sec or len(batch) >= BATCH_SIZE):
                logger.info(f"Sending batch of {len(batch)} files to Discord")
                
                for item in batch:
                    file_path = item["file_path"]
                    item_id = item["id"]
                    trace_id = f"Q{item_id}_{uuid.uuid4().hex[:4]}"

                    with logger.contextualize(trace_id=trace_id):
                        try:
                            ok, error_msg = await send_file(ctx.http_session, DISCORD_OK, "", file_path)
                            if ok:
                                ctx.queue.mark_sent(item_id)
                                logger.info(f"Successfully sent {file_path} (ID: {item_id})")
                            else:
                                ctx.queue.mark_failed(item_id, str(error_msg))
                                logger.warning(f"Failed to send {file_path}. Returned to queue. Error: {error_msg}")

                        except Exception as e:
                            ctx.queue.mark_failed(item_id, str(e))
                            logger.exception(f"Exception while sending {file_path}")

                    last_send = now
            await asyncio.sleep(10.0)
        except Exception as e:
            logger.exception(f"batch_sender failed: {e}")
            await asyncio.sleep(10.0)

# ---- Helper ----
async def download_media_safe(client: TelegramClient, message, dest_dir: Path) -> Optional[Path]:
    try:
        media = getattr(message, "media", None)
        ttl = getattr(media, "ttl_seconds", None)
        if ttl:
            return None
    except Exception:
        pass

    attempts = 0
    while attempts < 3:
        attempts += 1
        try:
            fn = await client.download_media(message, file=str(dest_dir))
            return Path(str(fn)) if fn else None
        except FileReferenceExpiredError:
            try:
                peer = getattr(message, "peer_id", None) or getattr(message, "chat_id", None)
                if not peer:
                    peer = getattr(message, "input_chat", None) or getattr(message, "to_id", None)
                
                fresh = await client.get_messages(peer, ids=getattr(message, "id", None))
                if not fresh:
                    return None
                message = fresh[0] if isinstance(fresh, list) else fresh
                continue
            except Exception:
                return None
        except Exception:
            return None
    return None

# ---- Message Processor Helper ----
async def process_single_message(client: TelegramClient, msg, source_entity):
    if not msg or not getattr(msg, "id", None):
        return
    
    chat_id = getattr(msg.to_id, "channel_id", None) or (msg.chat_id or (source_entity.id if hasattr(source_entity, "id") else 0))
    msg_id = getattr(msg, "id", 0)

    if ctx.history.is_processed(chat_id, msg_id):
        return

    has_image = False
    if msg.photo:
        has_image = True
    elif msg.document:
        mtype = getattr(msg.document, "mime_type", "")
        if mtype.startswith("image/"):
            has_image = True

    if not has_image:
        ctx.history.mark_processed(chat_id, msg_id)
        return

    path = await download_media_safe(client, msg, DOWNLOAD_DIR)
    if not path:
        ctx.history.mark_processed(chat_id, msg_id)
        return

    try:
        result = await run_filter(str(path))
        
        decision = result.get("decision", {})
        allow = decision.get("allow", True)
        ext_urls = result.get("ext_urls", [])

        if not ext_urls:
            allow = False
            logger.info(f"Skipped {path} (msg={msg_id}): no matches")

        if allow:
            ctx.queue.enqueue(str(path))
            logger.info(f"Enqueued {path} (msg={msg_id})")
        else:
            reason = decision.get("reason", "Unknown")
            logger.info(f"Blocked {path} (msg={msg_id}) -> {reason}")
            if DISCORD_MOD:
                await send_text(ctx.http_session, DISCORD_MOD, f"⛔ Blocked\nReason: {reason}\nSource msg_id: {msg_id}")

        ctx.history.mark_processed(chat_id, msg_id)

    except RuntimeError as e:
        if str(e) == "sauce_temp_block":
            pause_until = time.time() + max(SAUCE_BACKOFF_BASE, 60.0)
            ctx.meta.set_value("sauce_pause_until", str(pause_until))
            return
        else:
            ctx.history.mark_processed(chat_id, msg_id)
    except Exception as e:
        logger.error(f"Filter failed for {path}: {e}")
        ctx.history.mark_processed(chat_id, msg_id)


# ---- Catch-up Worker ----
async def catchup_worker(client: TelegramClient, source: str):
    """Parses older messages using cursor pagination from DB."""
    entity = await client.get_entity(source)
    if isinstance(entity, list):
        entity = entity[0]
    cursor_key = f"cursor_{getattr(entity, 'id', source)}"
    
    while True:
        try:
            pause_until = float(ctx.meta.get_value("sauce_pause_until") or "0")
            now = time.time()
            if pause_until > now:
                await asyncio.sleep(min(900.0, pause_until - now))
                continue
                
            last_scanned_str = ctx.meta.get_value(cursor_key)
            last_scanned = int(last_scanned_str) if last_scanned_str else 0
            
            logger.info(f"[CATCH-UP] Scanning {source} after msg_id={last_scanned}")

            # min_id retrieves messages chronologically after the last_scanned id.
            iter_call = client.iter_messages(entity, limit=100, reverse=True, min_id=last_scanned)

            found_any = False
            highest_id_in_batch = last_scanned

            async for msg in iter_call:
                found_any = True
                msg_id = getattr(msg, 'id', 0)
                if msg_id > highest_id_in_batch:
                    highest_id_in_batch = msg_id

                trace_id = f"CT{msg_id}_{uuid.uuid4().hex[:4]}"
                with logger.contextualize(trace_id=trace_id):
                    await process_single_message(client, msg, entity)

            if found_any and highest_id_in_batch > last_scanned:
                ctx.meta.set_value(cursor_key, str(highest_id_in_batch))
            else:
                logger.info("[CATCH-UP] Fully caught up (no more old messages). Sleeping for 1 hour.")
                await asyncio.sleep(3600)
            
        except Exception as e:
            logger.error(f"Catch-up worker error: {e}")
            await asyncio.sleep(60)

# ---- Health / Metrics Server ----
async def health_endpoint(request: web.Request) -> web.Response:
    try:
        queue_stats = ctx.queue.get_stats()
        processed = ctx.history.get_total_processed()
        return web.json_response({
            "status": "ok",
            "bot_alive": True,
            "metrics": {
                "processed_messages": processed,
                "queue": queue_stats
            }
        })
    except Exception as e:
        return web.json_response({"status": "error", "error": str(e)}, status=500)

async def start_health_server():
    app = web.Application()
    app.router.add_get('/health', health_endpoint)
    runner = web.AppRunner(app)
    await runner.setup()
    
    port = int(os.getenv("HEALTH_PORT", "8080"))
    site = web.TCPSite(runner, '0.0.0.0', port)
    await site.start()
    logger.info(f"Health and metrics server started on port {port}")

async def main():
    if not API_ID or not API_HASH:
        logger.error("TELEGRAM_API_ID / TELEGRAM_API_HASH missing.")
        return

    ctx.db = DatabaseSession(DB_PATH)
    ctx.queue = QueueRepository(ctx.db)
    ctx.history = HistoryRepository(ctx.db)
    ctx.meta = MetaRepository(ctx.db)
    
    ctx.http_session = aiohttp.ClientSession()

    client = TelegramClient(str(SESSION_FILE), API_ID, API_HASH)
    await client.start() # type: ignore
    logger.info("Telethon client authorized and connected.")

    asyncio.create_task(start_health_server())
    asyncio.create_task(batch_sender_task())
    asyncio.create_task(catchup_worker(client, SOURCE_CHAT))

    @client.on(events.NewMessage(chats=SOURCE_CHAT))
    async def live_handler(event):
        trace_id = f"TL{event.message.id}_{uuid.uuid4().hex[:4]}"
        with logger.contextualize(trace_id=trace_id):
            logger.info(f"[LIVE] New message received: {event.message.id}")
            try:
                entity = await client.get_entity(SOURCE_CHAT)
                if isinstance(entity, list):
                    entity = entity[0]
                await process_single_message(client, event.message, entity)
            except Exception as e:
                logger.error(f"Live event error: {e}")

    logger.info("Started fully asynchronous pipeline (Bot + Queue + Catchup). Listening for updates...")
    await client.run_until_disconnected() # type: ignore
    await ctx.http_session.close()

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        logger.warning("Interrupted by user. Exiting.")
