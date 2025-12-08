# src/yandere_client.py
from __future__ import annotations
import time, requests
from typing import List, Dict, Any, Optional
from urllib.parse import urljoin

UA = "Mozilla/5.0 (compatible; YandereClient/1.0)"

class YandereClient:
    """
    Мінімальний клієнт для читання постів і тегів з yande.re (Moebooru API).
    """
    def __init__(self, base_url: str = "https://yande.re", rate_delay: float = 0.5, timeout: int = 15):
        self.base = base_url.rstrip("/")
        self.rate_delay = rate_delay
        self.timeout = timeout
        self.s = requests.Session()
        self.s.headers.update({"User-Agent": UA, "Accept": "application/json"})

    def _get(self, path: str, params: Optional[Dict[str, Any]] = None) -> Any:
        url = urljoin(self.base + "/", path.lstrip("/"))
        r = self.s.get(url, params=params or {}, timeout=self.timeout)
        r.raise_for_status()
        return r.json()

    def post_json_by_id(self, post_id: int) -> Optional[Dict[str, Any]]:
        data = self._get("/post.json", params={"tags": f"id:{post_id}", "limit": 1})
        if isinstance(data, list) and data:
            return data[0]
        return None

    def post_tags_by_id(self, post_id: int) -> List[str]:
        js = self.post_json_by_id(post_id)
        tags: List[str] = []
        if js:
            raw = str(js.get("tags") or "")
            if raw:
                tags = [t.strip().lower().replace(" ", "_") for t in raw.split() if t.strip()]
        time.sleep(self.rate_delay)
        return list(dict.fromkeys(tags))
