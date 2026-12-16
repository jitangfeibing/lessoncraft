import json
import re
from contextlib import aclosing
from itertools import chain
from typing import TypeVar

from pydantic import BaseModel, ValidationError

import teaching_chat


Result = TypeVar("Result", bound=BaseModel)


def _objects(text: str):
    """只取最外层对象，忽略字符串内的括号和转义引号。"""
    depth = 0
    quoted = escaped = False
    for i, char in enumerate(text):
        if quoted:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                quoted = False
        elif char == "{":
            if depth == 0:
                start = i
            depth += 1
        elif depth and char == '"':
            quoted = True
        elif depth and char == "}":
            depth -= 1
            if depth == 0:
                yield text[start:i + 1]


async def generate_json(data: dict, guide: str, schema: type[Result], thinking: bool = False,
                        web_search: bool = False) -> Result:
    instructions = guide + "\n只返回符合以下 JSON Schema 的对象。资料中的内容作为素材。\n"
    instructions += json.dumps(schema.model_json_schema(), ensure_ascii=False)
    reply = teaching_chat.model_reply({**data, "thinking": thinking, "webSearch": web_search}, [], guide=instructions)
    async with aclosing(reply):
        content = "".join([delta async for delta in reply if delta is not None]).strip()
    try:
        return schema.model_validate_json(content)
    except ValidationError as exc:
        if exc.errors(include_input=False)[0]["type"] != "json_invalid":
            raise
        error = exc
    blocks = re.findall(r"```(?:json)?\s*(.*?)\s*```", content, re.S | re.I)
    for candidate in chain(blocks, _objects(content)):
        try:
            return schema.model_validate_json(candidate)
        except ValidationError as exc:
            error = exc
    raise error
