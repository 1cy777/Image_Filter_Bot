import os
import asyncio
import aiohttp
from typing import Optional, Tuple
from loguru import logger

async def _post_webhook(
    session: aiohttp.ClientSession, 
    webhook: str, 
    data: Optional[aiohttp.FormData] = None, 
    json: Optional[dict] = None, 
    timeout: int = 60, 
    max_wait: int = 180
) -> Tuple[bool, Optional[str]]:
    """Core async webhook poster with smart retry logic and no blocking sleeps"""
    start_time = asyncio.get_event_loop().time()
    
    while True:
        try:
            client_timeout = aiohttp.ClientTimeout(total=timeout)
            async with session.post(webhook, data=data, json=json, timeout=client_timeout) as resp:
                if resp.status != 429:
                    if resp.status >= 400:
                        text = await resp.text()
                        logger.error(f"Discord API Error {resp.status}: {text[:200]}")
                        return False, f"HTTP {resp.status}: {text[:100]}"
                    return True, None
                
                # Handling 429 Rate Limits from Discord successfully without blocking entire loop
                try:
                    resp_json = await resp.json()
                    retry_after = float(resp_json.get("retry_after", 1.5))
                except Exception:
                    retry_after = 1.5
                    
        except Exception as e:
            msg = f"Discord Network error: {e}"
            logger.error(msg)
            return False, msg
            
        if asyncio.get_event_loop().time() - start_time + retry_after > max_wait:
            msg = f"Discord 429: gave up after {max_wait}s max limit."
            logger.error(msg)
            return False, msg
            
        logger.warning(f"Discord Rate Limit (429). Sleeping asynchronously for {retry_after}s...")
        await asyncio.sleep(retry_after)

async def send_text(session: aiohttp.ClientSession, webhook: str, content: str) -> Tuple[bool, Optional[str]]:
    return await _post_webhook(session, webhook, json={"content": content})

async def send_image_url(session: aiohttp.ClientSession, webhook: str, content: str, image_url: str) -> Tuple[bool, Optional[str]]:
    payload = {"content": content, "embeds": [{"image": {"url": image_url}}]}
    return await _post_webhook(session, webhook, json=payload)

async def send_file(session: aiohttp.ClientSession, webhook: str, content: str, file_path: str) -> Tuple[bool, Optional[str]]:
    """Streams the file securely and correctly using aiohttp to Discord."""
    if not os.path.exists(file_path):
        return False, "File does not exist on disk"
        
    fn = os.path.basename(file_path)
    data = aiohttp.FormData()
    data.add_field("content", content)
    
    try:
        # Note: the file file pointer remains open only during the 'with' block, 
        # and _post_webhook must be awaited inside it so data gets streamed.
        with open(file_path, "rb") as f:
            data.add_field("file", f, filename=fn, content_type="application/octet-stream")
            return await _post_webhook(session, webhook, data=data)
    except Exception as e:
        msg = f"File reading/upload error: {e}"
        logger.error(msg)
        return False, msg
