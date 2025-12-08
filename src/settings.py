import os
from dotenv import load_dotenv

load_dotenv()

def _parse_wordlist(val: str, default):
    """
    Приймає рядок зі словами, розділеними комами/пробілами/переносами.
    Повертає set рядків у lower_case з заміною пробілів на '_'.
    """
    if val is None or str(val).strip() == "":
        return set(default)
    raw = str(val).replace("\n", " ").replace("\t", " ")
    # дозволяємо і коми, і пробіли
    parts = []
    for token in raw.split(","):
        parts.extend(token.strip().split())
    norm = []
    for t in parts:
        t = t.strip().lower().replace(" ", "_")
        if t:
            norm.append(t)
    return set(norm)

# Ключі/інтеграції
SAUCE_API_KEY     = os.getenv("SAUCE_API_KEY", "").strip()

GELBOORU_API_KEY  = os.getenv("GELBOORU_API_KEY", "").strip()
GELBOORU_USER_ID  = os.getenv("GELBOORU_USER_ID", "").strip()

DANBOORU_API_KEY = os.getenv("DANBOORU_API_KEY", "").strip()
DANBOORU_LOGIN  = os.getenv("DANBOORU_LOGIN", "").strip()
DANBOORU_BASE   = os.getenv("DANBOORU_BASE", "https://danbooru.donmai.us").strip()

YANDERE_BASE = os.getenv("YANDERE_BASE", "https://yande.re").strip()
YANDERE_RATE_DELAY_SEC = float(os.getenv("YANDERE_RATE_DELAY_SEC", "0.5"))

DISCORD_WEBHOOK_OK  = os.getenv("DISCORD_WEBHOOK_OK", "").strip()
DISCORD_WEBHOOK_MOD = os.getenv("DISCORD_WEBHOOK_MOD", "").strip()
SEND_BLOCKED_SPOILER = os.getenv("SEND_BLOCKED_SPOILER", "false").lower() in ("1","true","yes","y")
# Параметри
CACHE_TTL_SEC     = int(os.getenv("CACHE_TTL_SEC", "86400"))
LOG_LEVEL         = os.getenv("LOG_LEVEL", "INFO").upper()
RATE_DELAY_SEC    = float(os.getenv("RATE_DELAY_SEC", "0.6"))

# Фільтри
SAUCE_SIM_THRESHOLD = float(os.getenv("SAUCE_SIM_THRESHOLD", "60"))
SAUCE_DEDUPE   = int(os.getenv("SAUCE_DEDUPE", "2"))
SAUCE_HIDE     = int(os.getenv("SAUCE_HIDE", "0"))
SAUCE_TESTMODE = int(os.getenv("SAUCE_TESTMODE", "0"))
SAUCE_NUMRES   = int(os.getenv("SAUCE_NUMRES", "6"))

_DEFAULT_BLACKLIST  = {"loli", "shota", "lolicon", "shotacon", "underage", "child", "young", "minor"}
_DEFAULT_GREYLIST   = {"teen", "flat_chest"}

TAG_BLACKLIST = _parse_wordlist(os.getenv("TAG_BLACKLIST"), _DEFAULT_BLACKLIST)
TAG_GREYLIST  = _parse_wordlist(os.getenv("TAG_GREYLIST"),  _DEFAULT_GREYLIST)



def validate():
    if not SAUCE_API_KEY:
        raise RuntimeError("❌ SAUCE_API_KEY is missing in .env")
