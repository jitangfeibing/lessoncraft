import json
import os
from urllib.parse import urlparse


BASE_URL = os.getenv("MODEL_BASE_URL", "").rstrip("/")
MODEL = os.getenv("MODEL_NAME", "")
API_KEY = os.getenv("MODEL_API_KEY", "")
MODE = "model" if BASE_URL and MODEL else "demo"
DEEPSEEK_OFFICIAL = MODE == "model" and urlparse(BASE_URL).hostname == "api.deepseek.com"
DEEPSEEK_FLASH = DEEPSEEK_OFFICIAL and MODEL == "deepseek-flash"
VISION_SUPPORTED = MODE == "model" and os.getenv("MODEL_VISION", str(DEEPSEEK_FLASH)).lower() == "true"


def recent_messages(history: list[dict], *, include_attachments: bool = True) -> list[dict]:
    messages = []
    for message in history[-18:]:
        role = message.get("role")
        if role not in ("user", "assistant"):
            continue
        content = message["content"]
        if include_attachments and role == "user" and message.get("attachment"):
            content = json.dumps({
                "prompt": content,
                "fileName": message.get("fileName", ""),
                "attachment": message["attachment"],
            }, ensure_ascii=False)
        messages.append({"role": role, "content": content})
    return messages
