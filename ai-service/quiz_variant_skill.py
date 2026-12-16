import re
from pathlib import Path


SKILLS = Path(__file__).parent / "skills/quiz-variant"


def load_variant_skill(subject: str) -> str:
    common = (SKILLS / "common.md").read_text(encoding="utf-8")
    name = re.sub(r"^(小学|初中|高中)", "", subject.strip().lower())
    name = {"数学": "math", "语文": "chinese", "英语": "english"}.get(name, name)
    if name != "common" and re.fullmatch(r"[\w-]+", name):
        path = SKILLS / f"{name}.md"
        if path.is_file():
            return common + "\n" + path.read_text(encoding="utf-8")
    return common
