# src/checker.py
import argparse, hashlib, logging, os, re, time
from urllib.parse import urlparse, parse_qs

from .discord_notify import send_text, send_image_url, send_file
from .cache_db import SimpleCache
from .sauce_direct import SauceClient, SauceQuotaError
from .gelbooru_client import GelbooruClient
from .danbooru_client import DanbooruClient
from .yandere_client import YandereClient
from .settings import (
    validate, SAUCE_API_KEY,
    GELBOORU_API_KEY, GELBOORU_USER_ID,
    DISCORD_WEBHOOK_OK, DISCORD_WEBHOOK_MOD, SEND_BLOCKED_SPOILER,
    CACHE_TTL_SEC, LOG_LEVEL,
    SAUCE_SIM_THRESHOLD, TAG_BLACKLIST, TAG_GREYLIST,
    DANBOORU_LOGIN, DANBOORU_API_KEY, DANBOORU_BASE,
    YANDERE_BASE, YANDERE_RATE_DELAY_SEC, SAUCE_DEDUPE, SAUCE_HIDE, SAUCE_TESTMODE, SAUCE_NUMRES
)

ROOT = os.path.dirname(os.path.dirname(__file__))
LOGDIR = os.path.join(ROOT, "logs")
os.makedirs(LOGDIR, exist_ok=True)

logging.basicConfig(
    filename=os.path.join(LOGDIR, "app.log"),
    level=getattr(logging, LOG_LEVEL, logging.INFO),
    format="%(asctime)s %(levelname)s %(message)s"
)
log = logging.getLogger("checker")

def sha256_hex(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()

def split_lists_by_policy(tags):
    """
    Повертає (bad, grey) як списки пар (pattern, matched_tag).
    - bad => стоп (чорний список)
    - grey => мод-черга (сірий список)
    """
    tags = [t.lower() for t in tags]
    bad  = [(b, t) for b in TAG_BLACKLIST for t in tags if b in t]
    grey = [(g, t) for g in TAG_GREYLIST  for t in tags if g in t]
    return bad, grey

def filter_by_similarity(sn_results, threshold: float):
    """Відсікає результати SauceNAO нижче threshold (якщо similarity присутня)."""
    filtered = []
    for r in sn_results:
        sim = r.get("similarity")
        if sim is None:
            filtered.append(r)
            continue
        try:
            if float(sim) >= threshold:
                filtered.append(r)
        except Exception:
            filtered.append(r)
    return filtered

def parse_post_id(url: str, netloc: str) -> int | None:
    """
    Витягує числовий post id з відомих URL-форматів Gelbooru / Danbooru / Yande.re.
    """
    u = urlparse(url)
    host = (u.netloc or "").split(":")[0].lower()
    if netloc not in host:
        return None

    # Gelbooru: https://gelbooru.com/index.php?page=post&s=view&id=123456
    if "gelbooru.com" in host:
        qs = parse_qs(u.query)
        if "id" in qs:
            try:
                return int(qs["id"][0])
            except Exception:
                return None
        # іноді /post/view/123456 або /posts/123456
        m = re.search(r'/posts?[/=](\d+)', u.path)
        if m:
            return int(m.group(1))
        return None

    # Danbooru: https://danbooru.donmai.us/posts/1234567
    if "danbooru.donmai.us" in host:
        m = re.search(r'/posts/(\d+)', u.path)
        if m:
            return int(m.group(1))
        return None

    # Yande.re: https://yande.re/post/show/123456 або ?tags=id:<id>
    if "yande.re" in host:
        m = re.search(r'/post/show/(\d+)', u.path)
        if m:
            return int(m.group(1))
        qs = parse_qs(u.query)
        tags_q = (qs.get("tags") or [""])[0]
        m2 = re.search(r'id:(\d+)', tags_q)
        if m2:
            return int(m2.group(1))
        return None

    return None

def main():
    validate()

    parser = argparse.ArgumentParser(description="Image filter checker")
    src = parser.add_mutually_exclusive_group(required=True)
    src.add_argument("--url", help="URL зображення")
    src.add_argument("--file", help="Шлях до файлу")
    parser.add_argument("--no-post", action="store_true", help="Не постити у Discord")
    parser.add_argument("--skip-cache", action="store_true", help="Ігнорувати кеш і робити новий запит")
    parser.add_argument("--force-post", action="store_true", help="Штовхнути повідомлення в Discord навіть при хіті кеша")
    args = parser.parse_args()

    source = args.file or args.url
    cache = SimpleCache()
    key = sha256_hex(source)

    cached = None if args.skip_cache else cache.get(key, max_age=CACHE_TTL_SEC)

    decision = {"allow": True, "reason": "no suspicious tags", "found": []}
    ext_urls = []
    tags_accum = []

    if cached:
        decision   = cached.get("decision", decision)
        ext_urls   = cached.get("ext_urls", [])
        tags_accum = cached.get("tags_found", [])
        print("CACHE:", decision)
    else:
        sc = SauceClient(
            api_key=SAUCE_API_KEY,
            numres=SAUCE_NUMRES,
            dedupe=SAUCE_DEDUPE,
            hide=SAUCE_HIDE,
            testmode=SAUCE_TESTMODE,
        )
        try:
            sn_raw = sc.by_file(source) if args.file else sc.by_url(source)
        except SauceQuotaError as qe:
            print(f"SAUCE QUOTA: short_rem={qe.short_remaining}, long_rem={qe.long_remaining}. "
                  f"Retry after ~{qe.retry_after}s")
            return
        sn_results = filter_by_similarity(sn_raw, SAUCE_SIM_THRESHOLD)
        lims = getattr(sc, "last_limits", {}) or {}
        if lims:
            print(
                "Sauce quota:",
                f"short {lims.get('short_remaining')}/{lims.get('short_limit')},",
                f"long {lims.get('long_remaining')}/{lims.get('long_limit')},",
                f"acct={lims.get('account_type')},",
                f"status={lims.get('status')},",
                f"min_sim={lims.get('minimum_similarity')}"
            )
        for r in sn_results:
            ext = r.get("ext_urls") or []
            if isinstance(ext, str):
                ext_urls.append(ext)
            else:
                ext_urls.extend(ext or [])
        ext_urls = list(dict.fromkeys([u for u in ext_urls if u]))
        print(f"SauceNAO results (kept >= {SAUCE_SIM_THRESHOLD}%): {len(sn_results)}, ext_urls: {len(ext_urls)}")

        # ініціалізуємо клієнти лише якщо потрібні
        gb = GelbooruClient(api_key=GELBOORU_API_KEY, user_id=GELBOORU_USER_ID) if (GELBOORU_API_KEY and GELBOORU_USER_ID) else None
        db = DanbooruClient(login=DANBOORU_LOGIN, api_key=DANBOORU_API_KEY, base_url=DANBOORU_BASE) if (DANBOORU_LOGIN and DANBOORU_API_KEY) else None
        yd = YandereClient(base_url=YANDERE_BASE, rate_delay=YANDERE_RATE_DELAY_SEC)

        # Перебір усіх джерел з SauceNAO. Перевіряємо GELBOORU, DANBOORU, YANDERE.
        for u in ext_urls:
            host = (urlparse(u).netloc or "").split(":")[0].lower()

            # ---- GELBOORU ----
            if gb and "gelbooru.com" in host:
                pid = parse_post_id(u, "gelbooru.com")
                if pid:
                    try:
                        tags = gb.post_tags_by_id(pid)
                        tags_accum.extend(tags)
                        bad, grey = split_lists_by_policy(tags)
                        if bad:
                            decision = {
                                "allow": False,
                                "reason": "suspicious_tags_in_gelbooru",
                                "found": bad,
                                "trigger_url": u,
                                "trigger_tags": tags[:50],
                            }
                            break
                        elif grey and decision["allow"]:
                            decision = {
                                "allow": False,
                                "reason": "greylist_review",
                                "found": grey,
                                "trigger_url": u,
                                "trigger_tags": tags[:50],
                            }
                            break
                    except Exception as e:
                        log.warning("Gelbooru API error for %s: %s", u, e)
                    time.sleep(0.4)  # трішки делей проти лімітів

            # ---- DANBOORU ----
            if db and "danbooru.donmai.us" in host:
                pid = parse_post_id(u, "danbooru.donmai.us")
                if pid:
                    try:
                        tags = db.post_tags_by_id(pid)
                        tags_accum.extend(tags)
                        bad, grey = split_lists_by_policy(tags)
                        if bad:
                            decision = {
                                "allow": False,
                                "reason": "suspicious_tags_in_danbooru",
                                "found": bad,
                                "trigger_url": u,
                                "trigger_tags": tags[:50],
                            }
                            break
                        elif grey and decision["allow"]:
                            decision = {
                                "allow": False,
                                "reason": "greylist_review",
                                "found": grey,
                                "trigger_url": u,
                                "trigger_tags": tags[:50],
                            }
                            break
                    except Exception as e:
                        log.warning("Danbooru API error for %s: %s", u, e)
                    time.sleep(0.2)  # Danbooru читає до ~10 rps, беремо запас

            # ---- YANDERE ----
            if "yande.re" in host:
                pid = parse_post_id(u, "yande.re")
                if pid:
                    try:
                        tags = yd.post_tags_by_id(pid)
                        tags_accum.extend(tags)
                        bad, grey = split_lists_by_policy(tags)
                        if bad:
                            decision = {
                                "allow": False,
                                "reason": "suspicious_tags_in_yandere",
                                "found": bad,
                                "trigger_url": u,
                                "trigger_tags": tags[:50],
                            }
                            break
                        elif grey and decision["allow"]:
                            decision = {
                                "allow": False,
                                "reason": "greylist_review",
                                "found": grey,
                                "trigger_url": u,
                                "trigger_tags": tags[:50],
                            }
                            break
                    except Exception as e:
                        log.warning("Yandere API error for %s: %s", u, e)
                    time.sleep(max(0.2, YANDERE_RATE_DELAY_SEC))

        # ---- Fallback: метадані SauceNAO ----
        if decision["allow"]:
            blob = " ".join([
                *(str(r.get("title") or "") for r in sn_results),
                *(str(r.get("author") or "") for r in sn_results),
                *(str(r.get("raw") or "") for r in sn_results),
            ]).lower()
            for pat in (TAG_BLACKLIST | TAG_GREYLIST):
                if pat in blob:
                    decision = {
                        "allow": False,
                        "reason": "greylist_review_metadata",
                        "found": [(pat, pat)],
                        "trigger_url": None,
                        "trigger_tags": []
                    }
                    break

        result = {
            "decision": decision,
            "tags_found": sorted(set(tags_accum)),
            "ext_urls": ext_urls
        }
        cache.set(key, result)

    # ---- Підсумок і логи ----
    print("FINAL:", decision)
    log.info(
        "SRC=%s DECISION=%s TRIGGER=%s TAGS_COUNT=%s",
        source, decision["reason"], decision.get("trigger_url"), len(tags_accum)
    )

    # ---- Відправка у Discord ----
    if not args.no_post and (DISCORD_WEBHOOK_OK or DISCORD_WEBHOOK_MOD) and (args.force_post or not cached):
        print(f"[DISCORD] allow={decision['allow']} file={bool(args.file)} cached={bool(cached)} force_post={args.force_post}")

        if decision["allow"] and DISCORD_WEBHOOK_OK:
            # Дозволене: надсилаємо картинку
            if args.file:
                ok = send_file(DISCORD_WEBHOOK_OK, "", source)
            else:
                ok = send_image_url(DISCORD_WEBHOOK_OK, "", source)
            if not ok:
                print("⚠️  Не вдалось надіслати в OK-канал (див. консоль/логи).")

        elif (not decision["allow"]) and DISCORD_WEBHOOK_MOD:
            found = decision.get("found") or []
            first = f"{found[0][0]} → {found[0][1]}" if found else "unknown"

            # Не світимо повний URL: лише домен/ID
            src = decision.get("trigger_url") or "n/a"
            redacted = "n/a"
            if src and src != "n/a":
                try:
                    uu = urlparse(src); q = parse_qs(uu.query)
                    pid = q.get("id", ["?"])[0]
                    if "danbooru.donmai.us" in (uu.netloc or ""):
                        # у пути /posts/<id>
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

            msg = f"⛔ Blocked\nReason: {decision['reason']}\nMatch: {first}\nSource: {redacted}"

            if SEND_BLOCKED_SPOILER and args.file:
                from pathlib import Path; import shutil
                p = Path(source)
                spoiler = str(p.with_name(f"SPOILER_{p.name}"))
                try:
                    shutil.copyfile(source, spoiler)
                    send_text(DISCORD_WEBHOOK_MOD, msg + "\n(спойлер нижче)")
                    ok = send_file(DISCORD_WEBHOOK_MOD, "", spoiler)
                    if not ok:
                        print("⚠️  Не вдалось надіслати спойлер-файл у MOD-канал.")
                finally:
                    try: os.remove(spoiler)
                    except Exception: pass
            else:
                send_text(DISCORD_WEBHOOK_MOD, msg)

if __name__ == "__main__":
    main()
