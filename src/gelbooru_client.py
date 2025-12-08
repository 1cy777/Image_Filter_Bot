import time, re, requests
import xml.etree.ElementTree as ET
from typing import List, Any, Optional

BASE = "https://gelbooru.com/index.php"
UA = "Mozilla/5.0 (compatible; GelbooruClient/1.0)"

class GelbooruClient:
    def __init__(self, api_key: str, user_id: str, base: str = BASE, rate_delay: float = 0.6, timeout: int = 15):
        self.base = base
        self.api_key = api_key
        self.user_id = user_id
        self.rate_delay = rate_delay
        self.timeout = timeout
        self.s = requests.Session()
        self.s.headers.update({"User-Agent": UA})

    def _get(self, params: dict, prefer_json: bool = True) -> Any:
        p = {**params, "page": "dapi", "api_key": self.api_key, "user_id": self.user_id}
        if prefer_json:
            p["json"] = 1
        r = self.s.get(self.base, params=p, timeout=self.timeout)
        r.raise_for_status()
        ct = r.headers.get("Content-Type", "")
        txt = r.text.strip()
        if "json" in ct or (prefer_json and txt.startswith("{")):
            return r.json()
        return ET.fromstring(r.text)

    def post_tags_by_id(self, post_id: int) -> List[str]:
        data = self._get({"s": "post", "q": "index", "id": post_id})
        tags = []
        if isinstance(data, ET.Element):
            for post in data.findall(".//post"):
                tag_attr = post.get("tags")
                if tag_attr: tags.extend(tag_attr.split())
        else:
            posts = data.get("post") or data.get("posts") or []
            if isinstance(posts, dict):
                posts = [posts]
            for p in posts:
                tag_str = p.get("tags") or p.get("tag_string") or ""
                if tag_str: tags.extend(str(tag_str).split())
        tags = list(dict.fromkeys([t.strip().lower().replace(" ", "_") for t in tags]))
        time.sleep(self.rate_delay)
        return tags
