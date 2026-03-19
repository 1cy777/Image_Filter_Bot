# src/filter_core.py
from __future__ import annotations
from typing import Dict
from urllib.parse import urlparse, parse_qs
import re, time
from loguru import logger
from requests import HTTPError

from .settings import (
    SAUCE_API_KEY, GELBOORU_API_KEY, GELBOORU_USER_ID, SAUCE_SIM_THRESHOLD,
    YANDERE_BASE, YANDERE_RATE_DELAY_SEC,
    DANBOORU_LOGIN, DANBOORU_API_KEY, DANBOORU_BASE,
    SAUCE_DEDUPE, SAUCE_HIDE, SAUCE_TESTMODE, SAUCE_NUMRES,
)
from .sauce_direct import SauceClient, SauceQuotaError
from .gelbooru_client import GelbooruClient
from .yandere_client import YandereClient
from .danbooru_client import DanbooruClient
from .policy_utils import split_lists_by_policy, filter_by_similarity

# Setup loguru (will use caller context)
# `log` is an alias to `logger` for backward compatibility in this file
log = logger

def _log_quota(sc: SauceClient, where: str):
    try:
        q = sc.get_quota_snapshot() or {}
        log.info(
            "Sauce quota [{}]: short {}/{}, long {}/{}, min_sim={}, status={}, "
            "hide={}, dedupe={}, numres={}, testmode={}, retry_after={}",
            where,
            q.get("short_remaining"), q.get("short_limit"),
            q.get("long_remaining"),  q.get("long_limit"),
            q.get("minimum_similarity"),
            q.get("status"),
            q.get("hide"),
            q.get("dedupe"),
            q.get("numres"),
            q.get("testmode"),
            q.get("retry_after"),
        )
    except Exception:
        pass


def parse_post_id(url: str, netloc: str) -> int | None:
    """
    Витягує числовий post id з відомих URL-форматів Gelbooru / Danbooru / Yande.re.
    """
    u = urlparse(url)
    host = (u.netloc or "").split(":")[0].lower()
    if netloc not in host:
        return None

    # Gelbooru
    if "gelbooru.com" in host:
        qs = parse_qs(u.query)
        if "id" in qs:
            try:
                return int(qs["id"][0])
            except Exception:
                return None
        m = re.search(r'/post(?:s)?[/0-9a-zA-Z]*(?:view|show)?[/=](\d+)', u.path)
        if not m:
            m = re.search(r'/post/(?:view|show)/(\d+)', u.path)
        if not m:
            m = re.search(r'/posts/(\d+)', u.path)
            
        if m:
            return int(m.group(1))
        return None

    # Danbooru
    if "danbooru.donmai.us" in host:
        m = re.search(r'/posts/(\d+)', u.path)
        if m:
            return int(m.group(1))
        return None

    # Yande.re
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
        db = DanbooruClient(login=DANBOORU_LOGIN, api_key=DANBOORU_API_KEY, base_url=DANBOORU_BASE) if (DANBOORU_LOGIN and DANBOORU_API_KEY) else None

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
                        log.warning("Gelbooru API error for {}: {}", u, e)
                    time.sleep(0.4)

            # ---- DANBOORU ----
            elif db and "danbooru.donmai.us" in host:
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
                        log.warning("Danbooru API error for {}: {}", u, e)
                    time.sleep(0.2)

            # ---- YANDERE ----
            elif "yande.re" in host:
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
                        log.warning("Yandere API error for {}: {}", u, e)
                    time.sleep(max(0.2, YANDERE_RATE_DELAY_SEC))

    # Fallback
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
        "sauce_limits": sc.get_quota_snapshot(),
    }
