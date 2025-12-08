# src/sauce_direct.py
import os
import mimetypes
import requests
from typing import Dict, Any, List, Optional

SAUCE_ENDPOINT = "https://saucenao.com/search.php"

class SauceQuotaError(Exception):
    def __init__(
        self,
        short_remaining: Optional[int] = None,
        long_remaining: Optional[int] = None,
        retry_after: float = 0.0,
        detail: str = "",
    ):
        super().__init__("SauceNAO quota hit")
        self.short_remaining = short_remaining
        self.long_remaining = long_remaining
        self.retry_after = retry_after
        self.detail = detail

class SauceClient:
    """Пряма обгортка над SauceNAO API (requests) з кешем лімітів/квоти."""

    def __init__(
        self,
        api_key: str,
        db: int = 999,
        numres: int = 6,
        timeout: int = 25,
        dedupe: Optional[int] = None,
        hide: Optional[int] = None,
        testmode: Optional[int] = None,
    ):
        self.api_key = api_key
        self.db = db
        self.numres = numres
        self.timeout = timeout
        self.dedupe = dedupe
        self.hide = hide
        self.testmode = testmode

        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": "Mozilla/5.0 (compatible; SauceDirect/1.1)",
            "Accept": "application/json",
        })

        # Кеш останніх лімітів/квоти і останнього retry_after (якщо був)
        self.last_limits: Dict[str, Any] = {}
        self._last_retry_after: float = 0.0

    # ---- helpers -------------------------------------------------------------

    def _params_base(self) -> Dict[str, Any]:
        p: Dict[str, Any] = {
            "output_type": 2,
            "api_key": self.api_key,
            "db": self.db,
            "numres": self.numres,
        }
        # ці опції документовані на сторінці API
        if self.dedupe is not None:
            p["dedupe"] = int(self.dedupe)
        if self.hide is not None:
            p["hide"] = int(self.hide)
        if self.testmode is not None:
            p["testmode"] = int(self.testmode)
        return p

    def _normalize(self, j: Dict[str, Any]) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        for r in j.get("results", []) or []:
            h = r.get("header", {}) or {}
            d = r.get("data", {}) or {}
            rec = {
                "index_name": h.get("index_name"),
                "similarity": h.get("similarity"),
                "title": d.get("title") or d.get("source") or d.get("material"),
                "author": d.get("member_name") or d.get("author") or d.get("creator"),
                "ext_urls": d.get("ext_urls") or [],
                "raw": r,
            }
            out.append(rec)
        return out

    def _update_limits_from_json(self, j: Dict[str, Any]):
        h = (j or {}).get("header", {}) or {}
        # стандартні поля із SauceNAO API
        self.last_limits = {
            "short_remaining": h.get("short_remaining"),
            "short_limit":     h.get("short_limit"),
            "long_remaining":  h.get("long_remaining"),
            "long_limit":      h.get("long_limit"),
            "minimum_similarity": h.get("minimum_similarity"),
            "account_type":    h.get("account_type"),
            "status":          h.get("status"),
            # плюс echo корисних локальних опцій
            "dedupe": self.dedupe,
            "hide": self.hide,
            "numres": self.numres,
            "testmode": self.testmode,
        }

    def _parse_retry_after(self, resp: requests.Response) -> float:
        # стандартний заголовок, якщо є
        ra = resp.headers.get("Retry-After")
        if ra:
            try:
                return float(ra)
            except Exception:
                pass
        # іноді SauceNAO кладе підказку тільки в тілі з header.status/message
        try:
            j = resp.json()
            h = (j or {}).get("header", {}) or {}
            # явного числа тут, як правило, нема; повертаємо дефолт
        except Exception:
            pass
        # дефолтний backoff після 429
        return 60.0

    def _check_header_limits_and_status(self, j: Dict[str, Any]):
        self._update_limits_from_json(j)
        h = self.last_limits

        # статус Sauce: 0 = success, >0 server error, <0 client error
        st = h.get("status")
        if isinstance(st, (int, float)) and st != 0:
            # не 0 — але може бути -2 (daily limit exceeded) всередині 200 OK
            # У такому випадку теж переводимо в квотну помилку
            sr = h.get("short_remaining")
            lr = h.get("long_remaining")
            raise SauceQuotaError(
                short_remaining=sr if isinstance(sr, int) else None,
                long_remaining=lr if isinstance(lr, int) else None,
                retry_after=self._last_retry_after,
                detail=f"status={st}",
            )

        # Якщо квота вичерпана навіть при status==0 (теоретично), теж кидаємо
        sr = h.get("short_remaining")
        lr = h.get("long_remaining")
        if (isinstance(sr, int) and sr <= 0) or (isinstance(lr, int) and lr <= 0):
            raise SauceQuotaError(
                short_remaining=sr if isinstance(sr, int) else None,
                long_remaining=lr if isinstance(lr, int) else None,
                retry_after=self._last_retry_after,
                detail="limits_exhausted",
            )

    def _raise_with_context(self, resp: requests.Response):
        if 200 <= resp.status_code < 300:
            return
        if resp.status_code == 429:
            self._last_retry_after = self._parse_retry_after(resp)
            # Позначимо це у last_limits
            self.last_limits = {
                **(self.last_limits or {}),
                "status": "http_429",
            }
            # Конвертуємо у квотну помилку — це зручніше для зовнішньої логіки
            raise SauceQuotaError(
                short_remaining=None,
                long_remaining=None,
                retry_after=self._last_retry_after,
                detail="http_429",
            )

        detail = ""
        try:
            detail = resp.text[:500]
        except Exception:
            pass
        raise requests.HTTPError(f"{resp.status_code} {resp.reason} | {detail}", response=resp)

    # ---- public --------------------------------------------------------------

    def by_url(self, image_url: str) -> List[Dict[str, Any]]:
        params = self._params_base()
        params["url"] = image_url
        resp = self.session.get(SAUCE_ENDPOINT, params=params, timeout=self.timeout)
        self._raise_with_context(resp)
        j = resp.json()
        self._update_limits_from_json(j)
        self._check_header_limits_and_status(j)
        return self._normalize(j)

    def by_file(self, path: str) -> List[Dict[str, Any]]:
        params = self._params_base()
        filename = os.path.basename(path)
        mime = mimetypes.guess_type(filename)[0] or "application/octet-stream"
        with open(path, "rb") as f:
            files = {"file": (filename, f, mime)}
            resp = self.session.post(SAUCE_ENDPOINT, params=params, files=files, timeout=self.timeout)
        self._raise_with_context(resp)
        j = resp.json()
        self._update_limits_from_json(j)
        self._check_header_limits_and_status(j)
        return self._normalize(j)

    def get_quota_snapshot(self) -> Dict[str, Any]:
        """Повертає останні відомі ліміти + останній retry_after (якщо був)."""
        snap = dict(self.last_limits or {})
        snap["retry_after"] = self._last_retry_after
        return snap
