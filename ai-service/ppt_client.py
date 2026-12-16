import base64
import io
import json
import os
import re
import urllib.error
import urllib.request
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from threading import Lock
from time import monotonic
from uuid import uuid4

from PIL import Image, ImageOps


SLIDE_MEDIA_DIR = Path(__file__).resolve().parent.parent / ".runtime" / "media" / "slides"
GENERATION_LOG = SLIDE_MEDIA_DIR.parents[1] / "ppt-generation.log"
_LOG_LOCK = Lock()
ASSET_NAME_RE = re.compile(r"^[a-zA-Z0-9_-]{4,64}\.(png|jpg|jpeg|webp)$")
DATA_IMAGE_RE = re.compile(r"data:image/[a-zA-Z0-9+.-]+;base64,([A-Za-z0-9+/=]+)")
URL_IMAGE_RE = re.compile(r"https?://[^\s)\"'>]+")


def _clean_env(name: str, default: str = "") -> str:
    return (os.getenv(name) or default).strip()


class RelayError(RuntimeError):
    """An error whose message is constructed from local constants and numeric status."""


class RelayFormatError(RelayError):
    pass


def relay_error(exc: Exception) -> str:
    if isinstance(exc, RelayError):
        return str(exc)
    if isinstance(exc, json.JSONDecodeError):
        return f"模型 JSON 解析失败（第 {exc.lineno} 行，第 {exc.colno} 列）"
    if isinstance(exc, TimeoutError):
        return "请求超时或已到达生成时限"
    if isinstance(exc, urllib.error.URLError):
        return "中转站连接超时" if isinstance(exc.reason, TimeoutError) else "无法连接中转站"
    if isinstance(exc, ValueError):
        return "模型返回的数据格式无效"
    return "生成请求处理失败"


def _safe_model(model):
    secrets = [value.strip() for name, value in os.environ.items()
               if any(word in name.upper() for word in ("KEY", "PASSWORD", "PASSWD", "TOKEN", "SECRET", "AUTH"))
               and value.strip()]
    if (not re.fullmatch(r"[a-zA-Z0-9_.:/-]{1,100}", model) or "://" in model
            or any(secret in model for secret in secrets)):
        return ""
    return model


def log_generation(stage, *, model="", slot=None, page_index=None, started=None,
                   http_status=None, error=None, attempt=None, reasons=None):
    # 只接收本地事件名、固定原因和数值。请求、响应、异常原文均不进入日志。
    record = {
        "timestamp": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
        "stage": stage, "model": _safe_model(model),
        "slot": slot if slot in {f"SLOT_{i}" for i in range(1, 6)} else None,
        "pageIndex": page_index, "elapsedMs": round((monotonic() - started) * 1000) if started else None,
        "httpStatus": http_status, "error": error,
    }
    if attempt is not None:
        record["attempt"] = attempt
    if reasons:
        record["reasons"] = reasons
    try:
        with _LOG_LOCK:
            GENERATION_LOG.parent.mkdir(parents=True, exist_ok=True)
            with GENERATION_LOG.open("a", encoding="utf-8") as output:
                output.write(json.dumps(record, ensure_ascii=False) + "\n")
    except OSError:
        # 日志写入故障不应使课件或单页重试失败。
        pass


def normalize_v1_base(url: str) -> str:
    cleaned = url.strip().rstrip("/")
    if not cleaned:
        return ""
    if cleaned.endswith("/v1beta"):
        cleaned = cleaned[:-7]
    if cleaned.endswith("/v1"):
        return cleaned
    return cleaned + "/v1"


def _root_base(url: str) -> str:
    v1 = normalize_v1_base(url)
    return v1[:-3] if v1.endswith("/v1") else v1


def llm_config() -> tuple[str, str, str]:
    base = normalize_v1_base(_clean_env("PPT_API_BASE_URL"))
    key = _clean_env("PPT_API_KEY")
    model = _clean_env("PPT_LLM_MODEL", "gemini-4-argon") or "gemini-4-argon"
    return base, key, model


def image_config() -> tuple[str, str, str, str]:
    base = normalize_v1_base(_clean_env("PPT_IMAGE_BASE_URL") or _clean_env("PPT_API_BASE_URL"))
    key = _clean_env("PPT_IMAGE_API_KEY") or _clean_env("PPT_API_KEY")
    model = _clean_env("PPT_IMAGE_MODEL", "gemini-nano-banana-2.1") or "gemini-nano-banana-2.1"
    fmt = (_clean_env("PPT_IMAGE_API_FORMAT", "auto") or "auto").lower()
    return base, key, model, fmt


def llm_status() -> dict:
    base, key, model = llm_config()
    ready = bool(base and key and model)
    return {"ready": ready, "model": _safe_model(model) if ready else ""}


def image_status() -> dict:
    base, key, model, fmt = image_config()
    ready = bool(base and key and model)
    return {"ready": ready, "model": _safe_model(model) if ready else "", "format": fmt}


def _http_post_json(url: str, headers: dict, payload: dict, timeout: int) -> tuple[int, str]:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        exc.close()
        return exc.code, ""


def _http_get_bytes(url: str, deadline: float, log_context: dict) -> bytes:
    started, code, error = monotonic(), None, None
    timeout = min(45, deadline - started)
    if timeout <= 0:
        raise TimeoutError()
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "LessonCraft-Workbench/1.0"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            code = resp.status
            return resp.read(16 * 1024 * 1024)
    except Exception as exc:
        if isinstance(exc, urllib.error.HTTPError):
            code = exc.code
            exc.close()
        error = _image_response_error(exc)
        raise
    finally:
        log_generation("image.download", **log_context, started=started, http_status=code, error=error)


def _extract_json_object(raw: str) -> dict:
    text = (raw or "").strip()
    if not text:
        raise RelayFormatError("模型返回内容为空")
    if fenced := re.search(r"```(?:json)?\s*(.*?)\s*```", text, re.S | re.I):
        text = fenced[1].strip()
    start = text.find("{")
    end = text.rfind("}")
    if start < 0 or end <= start:
        raise RelayFormatError("模型返回格式不是有效 JSON 对象")
    parsed = json.loads(text[start : end + 1])
    if not isinstance(parsed, dict):
        raise RelayFormatError("模型返回 JSON 顶层必须是对象")
    return parsed


def _flatten_content(content) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for item in content:
            if isinstance(item, dict) and item.get("type") == "text":
                parts.append(str(item.get("text", "")))
            elif isinstance(item, str):
                parts.append(item)
        return "\n".join(parts)
    return str(content or "")


def chat_json(
    system_prompt: str,
    user_content: str,
    *,
    temperature: float = 0.35,
    max_tokens: int = 8192,
    timeout: int = 120,
    stage: str = "llm",
    page_index: int | None = None,
    image_assets: list[str] | None = None,
) -> dict:
    base, key, model = llm_config()
    if not base or not key:
        raise RelayError("尚未配置课件对话模型")
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_content},
        ],
        "temperature": temperature,
        "max_tokens": max_tokens,
    }
    started, code, error = monotonic(), None, None
    try:
        if image_assets:
            payload["messages"][1]["content"] = [
                {"type": "text", "text": user_content},
                *({"type": "image_url", "image_url": {"url": _vision_data_uri(asset)}}
                  for asset in image_assets),
            ]
        code, raw = _http_post_json(f"{base}/chat/completions", headers, payload, timeout)
        if code != 200:
            raise RelayError(f"中转站返回 HTTP {code}")
        try:
            data = json.loads(raw)
            content = _flatten_content(data["choices"][0]["message"].get("content", ""))
        except (KeyError, IndexError, TypeError, AttributeError) as exc:
            raise RelayFormatError("中转站响应缺少对话内容") from exc
        return _extract_json_object(content)
    except Exception as exc:
        error = relay_error(exc)
        if isinstance(exc, (RelayError, json.JSONDecodeError)):
            raise
        raise RelayError(error) from None
    finally:
        log_generation(stage, model=model, page_index=page_index, started=started,
                       http_status=code, error=error)


def _save_png_bytes(image_bytes: bytes, prefix: str = "img") -> str:
    SLIDE_MEDIA_DIR.mkdir(parents=True, exist_ok=True)
    with Image.open(io.BytesIO(image_bytes)) as img:
        if img.mode not in ("RGB", "RGBA"):
            img = img.convert("RGB")
        filename = f"{prefix}_{uuid4().hex[:16]}.png"
        target = SLIDE_MEDIA_DIR / filename
        img.save(target, format="PNG", optimize=True)
        return filename


def save_uploaded_image(data: bytes, max_bytes: int = 5 * 1024 * 1024) -> str:
    if not data or len(data) > max_bytes:
        raise ValueError("图片不能为空且大小需在 5 MB 以内")
    try:
        return _save_png_bytes(data, prefix="up")
    except Exception as exc:
        raise ValueError("仅支持 PNG、JPEG、WebP 或 GIF 图片文件") from exc


def _image_from_openai_images(base, key, model, prompt, size, timeout, log_context):
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
    payload = {"model": model, "prompt": prompt, "size": size, "n": 1}
    deadline = monotonic() + timeout
    code, raw = _http_post_json(f"{base}/images/generations", headers, payload, timeout)
    if code != 200:
        return code, None, f"中转站返回 HTTP {code}"
    try:
        data = json.loads(raw)
        item = (data.get("data") or [{}])[0]
        if item.get("b64_json"):
            return 200, base64.b64decode(item["b64_json"]), ""
        if item.get("url"):
            return 200, _http_get_bytes(item["url"], deadline, log_context), ""
    except Exception as exc:
        return code, None, _image_response_error(exc)
    return code, None, "生图响应缺少图片数据"


def _image_from_gemini_native(base: str, key: str, model: str, prompt: str, timeout: int) -> tuple[int, bytes | None, str]:
    root = _root_base(base)
    headers = {"Authorization": f"Bearer {key}", "x-goog-api-key": key, "Content-Type": "application/json"}
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"responseModalities": ["IMAGE", "TEXT"]},
    }
    code, raw = _http_post_json(f"{root}/v1beta/models/{model}:generateContent", headers, payload, timeout)
    if code != 200:
        return code, None, f"中转站返回 HTTP {code}"
    try:
        data = json.loads(raw)
        for cand in data.get("candidates") or []:
            for part in cand.get("content", {}).get("parts") or []:
                inline = part.get("inlineData") or part.get("inline_data")
                if inline and inline.get("data"):
                    return 200, base64.b64decode(inline["data"]), ""
    except Exception as exc:
        return code, None, _image_response_error(exc)
    return code, None, "Gemini 原生接口未返回图像"


def _image_from_openai_chat(base, key, model, prompt, timeout, log_context):
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
    payload = {"model": model, "messages": [{"role": "user", "content": prompt}], "max_tokens": 1024}
    deadline = monotonic() + timeout
    code, raw = _http_post_json(f"{base}/chat/completions", headers, payload, timeout)
    if code != 200:
        return code, None, f"中转站返回 HTTP {code}"
    try:
        data = json.loads(raw)
        msg = data["choices"][0]["message"]
        content = _flatten_content(msg.get("content", ""))
        if match := DATA_IMAGE_RE.search(content):
            return 200, base64.b64decode(match[1]), ""
        if match := URL_IMAGE_RE.search(content):
            return 200, _http_get_bytes(match[0], deadline, log_context), ""
        for image_item in msg.get("images") or []:
            url = (image_item.get("image_url") or {}).get("url", "")
            if match := DATA_IMAGE_RE.search(url):
                return 200, base64.b64decode(match[1]), ""
            if url.startswith("http"):
                return 200, _http_get_bytes(url, deadline, log_context), ""
    except Exception as exc:
        return code, None, _image_response_error(exc)
    return code, None, "对话生图接口未返回图像"


def _image_response_error(exc):
    if isinstance(exc, urllib.error.HTTPError):
        return f"图片下载返回 HTTP {exc.code}"
    if isinstance(exc, (urllib.error.URLError, TimeoutError)):
        return "图片下载失败：" + relay_error(exc)
    return relay_error(exc)


def generate_image(prompt: str, *, size: str = "1024x1024", timeout: int = 90,
                   slot: str | None = None, page_index: int | None = None) -> str:
    base, key, model, fmt = image_config()
    if not base or not key:
        raise RelayError("尚未配置配图模型")
    clean_prompt = (prompt or "").strip()
    if not clean_prompt:
        raise ValueError("生图提示词不能为空")
    full_prompt = (
        f"{clean_prompt}. "
        "Clean modern educational slide illustration, clear visual focal point, balanced composition, "
        "high aesthetic quality, NO text, NO words, NO Chinese characters, NO letters, NO watermark."
    )

    attempts = {
        "openai_images": ["openai_images"],
        "gemini_native": ["gemini_native"],
        "openai_chat": ["openai_chat"],
    }.get(fmt, ["openai_images", "gemini_native", "openai_chat"])

    last_err = "生图失败"
    deadline = monotonic() + timeout
    log_context = {"model": model, "slot": slot, "page_index": page_index}
    for attempt, channel in enumerate(attempts, 1):
        started, code, error = monotonic(), None, None
        remaining = deadline - started
        if remaining <= 0:
            raise RelayError("已到达配图生成时限")
        try:
            if channel == "openai_images":
                code, raw_bytes, error = _image_from_openai_images(base, key, model, full_prompt, size, remaining, log_context)
            elif channel == "gemini_native":
                code, raw_bytes, error = _image_from_gemini_native(base, key, model, full_prompt, remaining)
            else:
                code, raw_bytes, error = _image_from_openai_chat(base, key, model, full_prompt, remaining, log_context)
            if code == 200 and raw_bytes:
                try:
                    return _save_png_bytes(raw_bytes, prefix="img")
                except (OSError, ValueError):
                    error = "无法读取或保存模型生成的图片"
        except Exception as exc:
            error = relay_error(exc)
        finally:
            log_generation(f"image.{channel}", **log_context,
                           started=started, http_status=code, error=error or None, attempt=attempt)
        last_err = error or "生图响应缺少图片数据"
        if fmt != "auto" or code not in (400, 404, 405, 501):
            break
    raise RelayError(last_err)


def asset_path(name: str) -> Path:
    if not name or not ASSET_NAME_RE.fullmatch(name):
        raise ValueError("无效的图片资源名")
    target = (SLIDE_MEDIA_DIR / name).resolve()
    if target.parent != SLIDE_MEDIA_DIR.resolve() or not target.is_file():
        raise FileNotFoundError("配图文件不存在")
    return target


def _vision_data_uri(asset: str) -> str:
    try:
        path = asset_path(asset)
        with Image.open(path) as source:
            # 在解码前限制像素数，避免小文件解压后占用过多内存。
            if source.width * source.height > 24_000_000:
                raise ValueError("图片像素超限")
            image = ImageOps.exif_transpose(source)
            image.thumbnail((2048, 2048), Image.Resampling.LANCZOS)
            rgba = image.convert("RGBA")
            rgb = Image.new("RGB", rgba.size, "white")
            rgb.paste(rgba, mask=rgba.getchannel("A"))
            output = io.BytesIO()
            if source.format == "PNG" and path.stat().st_size <= 768 * 1024 and image.size == source.size:
                rgb.save(output, format="PNG")
                if output.tell() <= 1024 * 1024:
                    return "data:image/png;base64," + base64.b64encode(output.getvalue()).decode("ascii")
                output = io.BytesIO()
            rgb.save(output, format="JPEG", quality=87)
            return "data:image/jpeg;base64," + base64.b64encode(output.getvalue()).decode("ascii")
    except (OSError, ValueError, Image.DecompressionBombError):
        raise RelayError("无法读取上传的课件图片") from None


@lru_cache(maxsize=64)
def _cached_data_uri(name: str, mtime_ns: int, max_width: int) -> str:
    path = asset_path(name)
    with Image.open(path) as img:
        if img.mode != "RGB":
            img = img.convert("RGB")
        if img.width > max_width:
            ratio = max_width / img.width
            img = img.resize((max_width, max(1, round(img.height * ratio))), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=85)
        encoded = base64.b64encode(buf.getvalue()).decode("ascii")
        return f"data:image/jpeg;base64,{encoded}"


def asset_data_uri(name: str, max_width: int = 960) -> str:
    if not name:
        return ""
    try:
        path = asset_path(name)
        return _cached_data_uri(name, path.stat().st_mtime_ns, max_width)
    except Exception:
        return ""
