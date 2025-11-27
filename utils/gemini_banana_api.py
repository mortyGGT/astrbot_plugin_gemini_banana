import asyncio
import base64
import json
import uuid
from datetime import datetime
from pathlib import Path
from typing import Optional, Tuple

import httpx
from astrbot.api import logger


class _State:
    def __init__(self):
        self._lock = asyncio.Lock()

    async def wait(self):
        async with self._lock:
            return


_state = _State()


async def _save_bytes(content: bytes, suffix: str = "png") -> str:
    plugin_root = Path(__file__).parent.parent
    images_dir = plugin_root / "images"
    images_dir.mkdir(exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    uid = uuid.uuid4().hex[:8]
    file_path = images_dir / f"gemini_banana_{ts}_{uid}.{suffix}"
    file_path.write_bytes(content)
    return str(file_path)


async def _decode_and_save_base64(data_b64: str, mime: Optional[str]) -> str:
    if data_b64.startswith("data:"):
        try:
            header, b64 = data_b64.split(",", 1)
            data_b64 = b64
        except Exception:
            pass
    raw = base64.b64decode(data_b64)
    suffix = "png"
    if mime:
        if "jpeg" in mime or "jpg" in mime:
            suffix = "jpg"
        elif "webp" in mime:
            suffix = "webp"
        elif "png" in mime:
            suffix = "png"
    return await _save_bytes(raw, suffix)


def _build_url(api_base: str, path: str, api_key: str, model: str, append_key_query: bool, extra_query: Optional[dict] = None) -> str:
    base = api_base.rstrip("/")
    if "{model}" in path:
        path = path.replace("{model}", model)
    path = path if path.startswith("/") else f"/{path}"
    query_items = []
    if append_key_query and api_key:
        query_items.append(("key", api_key))
    if extra_query:
        for k, v in extra_query.items():
            if v is not None:
                query_items.append((k, str(v)))
    if query_items:
        sep = "&" if "?" in base + path else "?"
        qs = "&".join([f"{k}={v}" for k, v in query_items])
        return f"{base}{path}{sep}{qs}"
    else:
        return f"{base}{path}"


async def _post_generate(prompt: str, api_key: str, model: str, url: str, input_images_b64: list[str], timeout_seconds: int, temperature: Optional[float]) -> Tuple[Optional[str], Optional[str]]:
    parts = [{"text": prompt}]
    for b64 in input_images_b64:
        mime_type = "image/png"
        if b64.startswith("data:"):
            try:
                header, b64data = b64.split(",", 1)
                if header.startswith("data:") and ";base64" in header:
                    mime_type = header[5: header.find(";")]
                b64 = b64data
            except Exception:
                pass
        parts.append({"inlineData": {"mimeType": mime_type, "data": b64}})

    payload: dict = {"contents": [{"role": "user", "parts": parts}]}
    if temperature is not None:
        gen = payload.get("generationConfig", {})
        gen2 = payload.get("generation_config", {})
        gen["temperature"] = temperature
        gen2["temperature"] = temperature
        payload["generationConfig"] = gen
        payload["generation_config"] = gen2

    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["x-goog-api-key"] = api_key
        headers["Authorization"] = f"Bearer {api_key}"

    async with httpx.AsyncClient(timeout=timeout_seconds) as client:
        resp = await client.post(url, headers=headers, json=payload)
        if resp.status_code != 200:
            try:
                err = resp.json()
            except Exception:
                err = {"text": resp.text}
            logger.error(f"Gemini 响应错误 {resp.status_code}: {err}")
            return None, None
        data = resp.json()
        image_path = None
        image_url = None
        if isinstance(data, dict):
            if data.get("error"):
                logger.error(f"Gemini 返回错误: {data['error']}")
                return None, None
            cands = data.get("candidates") or []
            if cands:
                parts = (cands[0].get("content") or {}).get("parts") or []
                for p in parts:
                    inline = p.get("inline_data") or p.get("inlineData")
                    if inline and inline.get("data"):
                        image_path = await _decode_and_save_base64(inline.get("data"), inline.get("mime_type") or inline.get("mimeType"))
                        break
        if image_path:
            return image_url, image_path
        logger.error("Gemini 响应未包含图片数据")
        return None, None


async def generate_or_edit_image_gemini(prompt: str, api_key: str, model: str, mode: str, api_base: str, endpoint_path: str, input_images_b64: Optional[list[str]] = None, max_retry_attempts: int = 3, timeout_seconds: int = 60, temperature: Optional[float] = None) -> Tuple[Optional[str], Optional[str]]:
    input_images_b64 = input_images_b64 or []
    base = api_base if mode != "google" else "https://generativelanguage.googleapis.com"
    for attempt in range(max_retry_attempts):
        if attempt > 0:
            await asyncio.sleep(min(2 ** attempt, 10))
        use_query_key = True if api_key else False
        url = _build_url(base, endpoint_path, api_key, model, use_query_key, None)
        try:
            return await _post_generate(prompt, api_key, model, url, input_images_b64, timeout_seconds, temperature)
        except (httpx.ConnectError, httpx.ReadTimeout) as e:
            logger.error(f"网络错误: {e}")
            continue
        except Exception as e:
            logger.error(f"调用异常: {e}")
            continue
    logger.error("重试次数用尽")
    return None, None


async def _parse_generate_content_json_for_image(data: dict) -> Tuple[Optional[str], Optional[str]]:
    image_path = None
    image_url = None
    try:
        cands = data.get("candidates") or []
        if cands:
            parts = (cands[0].get("content") or {}).get("parts") or []
            for p in parts:
                inline = p.get("inline_data") or p.get("inlineData")
                if inline and inline.get("data"):
                    image_path = await _decode_and_save_base64(inline.get("data"), inline.get("mime_type") or inline.get("mimeType"))
                    break
    except Exception as e:
        logger.warning(f"解析流式响应失败: {e}")
    return image_url, image_path


async def generate_or_edit_image_gemini_stream(prompt: str, api_key: str, model: str, mode: str, api_base: str, endpoint_path: str, input_images_b64: Optional[list[str]] = None, max_retry_attempts: int = 3, timeout_seconds: int = 60, temperature: Optional[float] = None) -> Tuple[Optional[str], Optional[str]]:
    input_images_b64 = input_images_b64 or []
    base = api_base if mode != "google" else "https://generativelanguage.googleapis.com"
    for attempt in range(max_retry_attempts):
        if attempt > 0:
            await asyncio.sleep(min(2 ** attempt, 10))
        use_query_key = True if api_key else False
        url = _build_url(base, endpoint_path, api_key, model, use_query_key, {"alt": "sse"})
        headers = {"Content-Type": "application/json"}
        if api_key:
            headers["x-goog-api-key"] = api_key
            headers["Authorization"] = f"Bearer {api_key}"
        parts = [{"text": prompt}]
        for b64 in input_images_b64:
            mime_type = "image/png"
            if b64.startswith("data:"):
                try:
                    header, b64data = b64.split(",", 1)
                    if header.startswith("data:") and ";base64" in header:
                        mime_type = header[5: header.find(";")]
                    b64 = b64data
                except Exception:
                    pass
            parts.append({"inlineData": {"mimeType": mime_type, "data": b64}})
        payload: dict = {"contents": [{"role": "user", "parts": parts}]}
        if temperature is not None:
            gen = payload.get("generationConfig", {})
            gen2 = payload.get("generation_config", {})
            gen["temperature"] = temperature
            gen2["temperature"] = temperature
            payload["generationConfig"] = gen
            payload["generation_config"] = gen2
        try:
            async with httpx.AsyncClient(timeout=timeout_seconds) as client:
                async with client.stream("POST", url, headers=headers, json=payload) as resp:
                    if resp.status_code != 200:
                        try:
                            err_text = await resp.aread()
                            logger.error(f"流式接口状态 {resp.status_code}: {err_text[:200]}")
                        except Exception:
                            logger.error(f"流式接口状态 {resp.status_code}")
                        break
                    ctype = resp.headers.get("content-type", "")
                    if "text/event-stream" in ctype:
                        async for line in resp.aiter_lines():
                            if not line:
                                continue
                            if line.startswith(":"):
                                continue
                            if line.startswith("data:"):
                                data_str = line[5:].strip()
                                if data_str in ("[DONE]", "DONE"):
                                    break
                                try:
                                    data_json = json.loads(data_str)
                                except Exception:
                                    continue
                                if isinstance(data_json, dict) and data_json.get("error"):
                                    logger.error(f"流式错误帧: {data_json.get('error')}")
                                    break
                                image_url, image_path = await _parse_generate_content_json_for_image(data_json)
                                if image_path:
                                    return image_url, image_path
                    else:
                        buf = b""
                        async for chunk in resp.aiter_bytes():
                            buf += chunk
                            while b"\n" in buf:
                                line, buf = buf.split(b"\n", 1)
                                line = line.strip()
                                if not line:
                                    continue
                                try:
                                    data_json = json.loads(line.decode("utf-8", errors="ignore"))
                                except Exception:
                                    continue
                                if isinstance(data_json, dict) and data_json.get("error"):
                                    logger.error(f"流式分块错误: {data_json.get('error')}")
                                    break
                                image_url, image_path = await _parse_generate_content_json_for_image(data_json)
                                if image_path:
                                    return image_url, image_path
        except (httpx.ConnectError, httpx.ReadTimeout) as e:
            logger.error(f"流式网络错误: {e}")
            continue
        except Exception as e:
            logger.error(f"流式调用异常: {e}")
            continue
    logger.error("流式接口未返回图片数据")
    return None, None

async def test_generate_raw(
    prompt: str,
    api_key: str,
    model: str,
    mode: str,
    api_base: str,
    endpoint_path: str,
    input_images_b64: Optional[list[str]] = None,
    timeout_seconds: int = 60,
    temperature: Optional[float] = None,
) -> Tuple[int, str]:
    input_images_b64 = input_images_b64 or []
    base = api_base if mode != "google" else "https://generativelanguage.googleapis.com"
    use_query_key = True if api_key else False
    url = _build_url(base, endpoint_path, api_key, model, use_query_key, None)
    parts = [{"text": prompt}]
    for b64 in input_images_b64:
        mime_type = "image/png"
        if b64.startswith("data:"):
            try:
                header, b64data = b64.split(",", 1)
                if header.startswith("data:") and ";base64" in header:
                    mime_type = header[5: header.find(";")]
                b64 = b64data
            except Exception:
                pass
        parts.append({"inlineData": {"mimeType": mime_type, "data": b64}})
    payload: dict = {"contents": [{"role": "user", "parts": parts}]}
    if temperature is not None:
        gen = payload.get("generationConfig", {})
        gen2 = payload.get("generation_config", {})
        gen["temperature"] = temperature
        gen2["temperature"] = temperature
        payload["generationConfig"] = gen
        payload["generation_config"] = gen2
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["x-goog-api-key"] = api_key
        headers["Authorization"] = f"Bearer {api_key}"
    async with httpx.AsyncClient(timeout=timeout_seconds) as client:
        resp = await client.post(url, headers=headers, json=payload)
        status = resp.status_code
        try:
            body = resp.json()
            text = json.dumps(body, ensure_ascii=False)
        except Exception:
            text = resp.text
        return status, text