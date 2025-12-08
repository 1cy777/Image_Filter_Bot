# src/danbooru_client.py
from __future__ import annotations
import requests
from typing import List, Dict, Any
from urllib.parse import urljoin

class DanbooruClient:
    """
    Мінімальний клієнт для читання постів і тегів з Danbooru.

    Аутентифікація: basic auth (username:api_key)
    Документація: https://danbooru.donmai.us/wiki_pages/help:api
    """
    def __init__(self, login: str, api_key: str, base_url: str = "https://danbooru.donmai.us", timeout: int = 20):
        self.base = base_url.rstrip("/") + "/"
        self.session = requests.Session()
        # HTTP Basic Auth: (login, api_key)
        self.session.auth = (login, api_key)
        self.timeout = timeout

    def _get(self, path: str, params: Dict[str, Any] | None = None) -> Any:
        url = urljoin(self.base, path.lstrip("/"))
        r = self.session.get(url, params=params or {}, timeout=self.timeout)
        r.raise_for_status()
        return r.json()

    def post_json(self, post_id: int) -> Dict[str, Any]:
        """
        GET /posts/{id}.json -> JSON з полями т.ч. tag_string тощо.
        """
        return self._get(f"/posts/{post_id}.json")

    def post_tags_by_id(self, post_id: int) -> List[str]:
        """
        Повертає список тегів для поста. Данбору має кілька полів:
        - tag_string (усі теги одним рядком)
        - або поділені: tag_string_general / tag_string_character / tag_string_artist / ...
        Забираємо все, що є, і розбиваємо по пробілах.
        """
        data = self.post_json(post_id)
        tags: List[str] = []

        def split(s: str | None) -> List[str]:
            if not s:
                return []
            # теги пробіло-розділені
            return [t for t in s.split() if t]

        if "tag_string" in data and data["tag_string"]:
            tags.extend(split(data["tag_string"]))
        else:
            # зібрати по категоріях, якщо нема загального рядка
            for key in (
                "tag_string_general",
                "tag_string_character",
                "tag_string_copyright",
                "tag_string_artist",
                "tag_string_meta",
                "tag_string_lore",
            ):
                tags.extend(split(data.get(key)))

        # У деяких випадках може ще бути 'tags' масив, але стандарт — рядки вище
        # Уніфікуємо в lower для подальшої політики
        return sorted({t.strip() for t in tags if t})
