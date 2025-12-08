# src/discord_notify.py
import os, time, requests

def _post_json(webhook, payload, timeout=20, max_wait=120):
    start = time.time()
    while True:
        r = requests.post(webhook, json=payload, timeout=timeout)
        if r.status_code != 429:
            print("Discord JSON ->", r.status_code, r.text[:200])
            r.raise_for_status()
            return True
        try:
            retry_after = float(r.json().get("retry_after", 1.0))
        except Exception:
            retry_after = 1.0
        if time.time() - start + retry_after > max_wait:
            print("Discord JSON -> 429, gave up after wait")
            r.raise_for_status()  # кине HTTPError
        time.sleep(retry_after)

def _post_file(webhook, content, file_path, timeout=60, max_wait=180):
    fn = os.path.basename(file_path)
    start = time.time()
    while True:
        with open(file_path, "rb") as f:
            r = requests.post(webhook, data={"content": content},
                              files={"file": (fn, f, "application/octet-stream")},
                              timeout=timeout)
        if r.status_code != 429:
            print("Discord FILE ->", r.status_code, r.text[:200])
            r.raise_for_status()
            return True
        try:
            retry_after = float(r.json().get("retry_after", 1.5))
        except Exception:
            retry_after = 1.5
        if time.time() - start + retry_after > max_wait:
            print("Discord FILE -> 429, gave up after wait")
            r.raise_for_status()
        time.sleep(retry_after)

def send_text(webhook: str, content: str) -> bool:
    try: return _post_json(webhook, {"content": content})
    except Exception as e: print("Discord error:", e); return False

def send_image_url(webhook: str, content: str, image_url: str) -> bool:
    try: return _post_json(webhook, {"content": content, "embeds":[{"image":{"url": image_url}}]})
    except Exception as e: print("Discord error:", e); return False

def send_file(webhook: str, content: str, file_path: str) -> bool:
    try: return _post_file(webhook, content, file_path)
    except Exception as e: print("Discord error:", e); return False
