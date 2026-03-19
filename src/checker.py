# src/checker.py
import argparse, hashlib, os, re, sys, uuid
from urllib.parse import urlparse, parse_qs
from loguru import logger

from .discord_notify import send_text, send_image_url, send_file
from .cache_db import SimpleCache
from .filter_core import filter_image
from .sauce_direct import SauceQuotaError
from .settings import (
    validate, DISCORD_WEBHOOK_OK, DISCORD_WEBHOOK_MOD, SEND_BLOCKED_SPOILER,
    CACHE_TTL_SEC, LOG_LEVEL
)

ROOT = os.path.dirname(os.path.dirname(__file__))
LOGDIR = os.path.join(ROOT, "logs")
os.makedirs(LOGDIR, exist_ok=True)

logger.remove()
logger.add(sys.stderr, level=LOG_LEVEL, format="<green>{time:YYYY-MM-DD HH:mm:ss}</green> | <level>{level: <8}</level> | <cyan>{extra[trace_id]}</cyan> | <level>{message}</level>")
logger.add(os.path.join(LOGDIR, "app.log"), level=LOG_LEVEL, rotation="10 MB", serialize=True)
logger.configure(extra={"trace_id": "NO-TRACE"})

log = logger

def sha256_hex(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()

def _main():
    validate()

    parser = argparse.ArgumentParser(description="Image filter checker")
    src_group = parser.add_mutually_exclusive_group(required=True)
    src_group.add_argument("--url", help="URL зображення")
    src_group.add_argument("--file", help="Шлях до файлу")
    parser.add_argument("--no-post", action="store_true", help="Не постити у Discord")
    parser.add_argument("--skip-cache", action="store_true", help="Ігнорувати кеш і робити новий запит")
    parser.add_argument("--force-post", action="store_true", help="Штовхнути повідомлення в Discord навіть при хіті кеша")
    args = parser.parse_args()

    source = args.file or args.url
    is_file = bool(args.file)
    cache = SimpleCache()
    key = sha256_hex(source)

    cached = None if args.skip_cache else cache.get(key, max_age=CACHE_TTL_SEC)

    if cached:
        print("CACHE:", cached.get("decision"))
        result = cached
    else:
        try:
            result = filter_image(source, is_file)
            cache.set(key, result)
            lims = result.get("sauce_limits") or {}
            if lims:
                print(
                    "Sauce quota:",
                    f"short {lims.get('short_remaining')}/{lims.get('short_limit')},",
                    f"long {lims.get('long_remaining')}/{lims.get('long_limit')},"
                )
        except SauceQuotaError as qe:
            print(f"SAUCE QUOTA: short_rem={qe.short_remaining}, long_rem={qe.long_remaining}. "
                  f"Retry after ~{qe.retry_after}s")
            return
        except Exception as e:
            log.exception("Error checking image")
            print(f"Error checking image: {e}")
            return

    decision = result["decision"]
    tags_accum = result.get("tags_found", [])
    
    print("FINAL:", decision)
    log.info("SRC={} DECISION={} TRIGGER={} TAGS_COUNT={}", 
             source, decision.get("reason"), decision.get("trigger_url"), len(tags_accum))

    if not args.no_post and (DISCORD_WEBHOOK_OK or DISCORD_WEBHOOK_MOD) and (args.force_post or not cached):
        print(f"[DISCORD] allow={decision.get('allow')} file={is_file} cached={bool(cached)} force_post={args.force_post}")

        if decision.get("allow") and DISCORD_WEBHOOK_OK:
            if is_file:
                ok = send_file(DISCORD_WEBHOOK_OK, "", source)
            else:
                ok = send_image_url(DISCORD_WEBHOOK_OK, source)
            if not ok:
                print("⚠️ Не вдалось надіслати в OK-канал (див. лог).")

        elif not decision.get("allow") and DISCORD_WEBHOOK_MOD:
            found = decision.get("found") or []
            first = f"{found[0][0]} → {found[0][1]}" if found else "unknown"

            src_url = decision.get("trigger_url") or "n/a"
            redacted = "n/a"
            if src_url and src_url != "n/a":
                try:
                    uu = urlparse(src_url); q = parse_qs(uu.query)
                    pid = q.get("id", ["?"])[0]
                    if "danbooru.donmai.us" in (uu.netloc or ""):
                        m = re.search(r'/posts/(\d+)', uu.path)
                        pid = m.group(1) if m else pid
                    if "yande.re" in (uu.netloc or ""):
                        m = re.search(r'/post/show/(\d+)', uu.path)
                        if m:
                            pid = m.group(1)
                        else:
                            m2 = re.search(r'id:(\d+)', (q.get("tags", [""])[0] or ""))
                            if m2:
                                pid = m2.group(1)
                    redacted = f"{uu.netloc} (id:{pid})"
                except Exception:
                    redacted = "redacted"

            msg = f"⛔ Blocked\nReason: {decision.get('reason')}\nMatch: {first}\nSource: {redacted}"

            if SEND_BLOCKED_SPOILER and is_file:
                from pathlib import Path; import shutil
                p = Path(source)
                spoiler = str(p.with_name(f"SPOILER_{p.name}"))
                try:
                    shutil.copyfile(source, spoiler)
                    send_text(DISCORD_WEBHOOK_MOD, msg + "\n(спойлер нижче)")
                    ok = send_file(DISCORD_WEBHOOK_MOD, "", spoiler)
                    if not ok:
                        print("⚠️ Не вдалось надіслати спойлер-файл у MOD-канал.")
                finally:
                    try: os.remove(spoiler)
                    except Exception: pass
            else:
                send_text(DISCORD_WEBHOOK_MOD, msg)

def main():
    trace_id = uuid.uuid4().hex[:8]
    with logger.contextualize(trace_id=trace_id):
        _main()

if __name__ == "__main__":
    main()
