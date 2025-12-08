# src/filter_core.py
from __future__ import annotations
from typing import Dict
from urllib.parse import urlparse, parse_qs
import re, time, logging
from requests import HTTPError

from .settings import (
    SAUCE_API_KEY, GELBOORU_API_KEY, GELBOORU_USER_ID, SAUCE_SIM_THRESHOLD,
    YANDERE_BASE, YANDERE_RATE_DELAY_SEC,
    SAUCE_DEDUPE, SAUCE_HIDE, SAUCE_TESTMODE, SAUCE_NUMRES,
)
from .sauce_direct import SauceClient, SauceQuotaError
from .gelbooru_client import GelbooruClient
from .yandere_client import YandereClient
from .checker import split_lists_by_policy, filter_by_similarity  # реюз функцій

log = logging.getLogger("telethon_bot")

def _log_quota(sc: SauceClient, where: str):
    try:
        q = sc.get_quota_snapshot() or {}
        log.info(
            "Sauce quota [%s]: short %s/%s, long %s/%s, min_sim=%s, status=%s, "
            "hide=%s, dedupe=%s, numres=%s, testmode=%s, retry_after=%s",
            where,
            q.get("short_remaining"), q.get("short_limit"),
            q.get("long_remaining"),  q.get("long_limit"),
            q.get("minimum_similarity"),
            q.get("status"),
            q.get("hide"),
            q.get("dedupe"),
            q.get("numres"),
            q.get("testmode"),
            q.get("retry_after"),  # NEW
        )
    except Exception:
        pass

def filter_image(source: str, is_file: bool) -> Dict:
    sc = SauceClient(
        api_key=SAUCE_API_KEY,
        numres=SAUCE_NUMRES,
        dedupe=SAUCE_DEDUPE,
        hide=SAUCE_HIDE,
        testmode=SAUCE_TESTMODE,
    )

    # --- SauceNAO ---
    try:
        sn_raw = sc.by_file(source) if is_file else sc.by_url(source)
        _log_quota(sc, "after_success")
    except SauceQuotaError:
        _log_quota(sc, "after_quota_error")
        raise
    except HTTPError as he:
        if getattr(he.response, "status_code", None) == 429:
            _log_quota(sc, "after_http_429")
        raise

    sn_results = filter_by_similarity(sn_raw, SAUCE_SIM_THRESHOLD)

    # ext_urls з SauceNAO
    ext_urls = []
    for r in sn_results:
        ext = r.get("ext_urls") or []
        ext_urls.extend([ext] if isinstance(ext, str) else (ext or []))
    ext_urls = list(dict.fromkeys([u for u in ext_urls if u]))

    decision = {"allow": True, "reason": "no suspicious tags", "found": []}
    tags_accum = []

    if ext_urls:
        yd = YandereClient(base_url=YANDERE_BASE, rate_delay=YANDERE_RATE_DELAY_SEC)
        gb = GelbooruClient(api_key=GELBOORU_API_KEY, user_id=GELBOORU_USER_ID) if (GELBOORU_API_KEY and GELBOORU_USER_ID) else None

        for u in ext_urls:
            pid = None
            uu = urlparse(u)
            host = (uu.netloc or "").split(":")[0].lower()
            q = parse_qs(uu.query)

            # універсальні варіанти пошуку id
            if "id" in q:
                try:
                    pid = int(q["id"][0])
                except Exception:
                    pid = None
            if not pid:
                m = re.search(r'/posts?[/=](\d+)', u)
                if m:
                    pid = int(m.group(1))
            if not pid and "yande.re" in host:
                m = re.search(r'/post/show/(\d+)', uu.path)
                if m:
                    pid = int(m.group(1))
                elif "tags" in q:
                    m2 = re.search(r'id:(\d+)', q.get("tags", [""])[0] or "")
                    if m2:
                        pid = int(m2.group(1))
            if not pid:
                continue

            # витягуємо теги з відповідного сайту
            if "gelbooru.com" in host and gb:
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
                time.sleep(0.5)

            elif "yande.re" in host:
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
                time.sleep(max(0.3, YANDERE_RATE_DELAY_SEC))

    # Фолбек: шукаємо патерни в метаданих SauceNAO
    if decision["allow"]:
        blob = " ".join([
            *(str(r.get("title") or "") for r in sn_results),
            *(str(r.get("author") or "") for r in sn_results),
            *(str(r.get("raw") or "") for r in sn_results),
        ]).lower()
        from .settings import TAG_BLACKLIST, TAG_GREYLIST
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

    return {
        "decision": decision,
        "tags_found": sorted(set(tags_accum)),
        "ext_urls": ext_urls,
        # NEW: повертаємо снапшот квоти для telethon_bot
        "sauce_limits": sc.get_quota_snapshot(),
    }
