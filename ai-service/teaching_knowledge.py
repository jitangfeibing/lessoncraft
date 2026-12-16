import re
from collections.abc import Iterator
from dataclasses import dataclass
from threading import Lock
from typing import Literal

from pydantic import BaseModel, Field


PAGE_MARKER = re.compile(r"(?m)^【第 (\d+) 页】\r?\n")
MARKDOWN_HEADING = re.compile(r"^(#{1,6})[ \t]+\S")
NUMBERED_HEADING = re.compile(r"^第\s*[〇零一二两三四五六七八九十百0-9]+\s*([章节])[^。！？!?]{0,70}$")
CITATION = re.compile(r"【资料\s*(\d{1,3})】")
TOKEN = re.compile(r"[\u3400-\u9fff]+|[a-z0-9]+")
COMMON = {"请问", "根据", "关于", "资料", "文档", "其中", "什么", "是什", "怎么", "如何"}
MAX_PASSAGE = 700
PASSAGE_STEP = 580
STALE_SOURCE = "上轮出处已更新或不可访问，请明确要查的章节或页码。"


class KnowledgeDocument(BaseModel):
    id: str = ""
    revision: str = ""
    scope: str = "personal"
    fileName: str
    content: str
    publisher: str = ""
    version: str = ""
    stage: str = ""
    subject: str = ""


class Reference(BaseModel):
    documentId: str
    section: int = Field(ge=1)
    revision: str = ""


class KnowledgeContext(BaseModel):
    question: str = ""
    sources: list[Reference] = Field(default_factory=list)


class MaterialQuery(BaseModel):
    query: str = Field("", max_length=500, description="结合本轮问题和上下文写出具体检索词")
    relation: Literal["search", "same_section", "next_section", "next_page"] = Field(
        "search", description="查找资料，或沿用上轮出处检索同一节、下一节或下一页",
    )
    sourceNumber: int | None = Field(
        None, ge=1, description="上轮有多个出处时，填写本次明确承接的 knowledgeContext.sources 编号",
    )


KNOWLEDGE_TOOL = {
    "name": "search_teaching_materials",
    "description": "在老师选定且有权访问的资料中查找原文。可按上轮出处继续查当前节、下一节或下一页。",
    "inputSchema": MaterialQuery.model_json_schema(),
}


@dataclass(frozen=True)
class Section:
    source: str
    text: str
    level: str
    page: int


@dataclass(frozen=True)
class Passage:
    document_id: str
    section: int
    source: str
    text: str
    revision: str


def keywords(text: str) -> set[str]:
    words = set()
    for token in TOKEN.findall(text.casefold()):
        if token.isascii():
            if len(token) > 1:
                words.add(token)
        else:
            words.update(token[index:index + 2] for index in range(len(token) - 1))
    return words - COMMON


def heading_level(line: str) -> str:
    markdown = MARKDOWN_HEADING.match(line)
    title = line[markdown.end(1):].strip() if markdown else line
    numbered = NUMBERED_HEADING.fullmatch(title)
    if numbered:
        return numbered[1]
    return markdown[1] if markdown else ""


def split_sections(text: str, page: int = 0) -> Iterator[Section]:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if not lines:
        return
    levels = [heading_level(line) for line in lines]
    headings = [index for index, level in enumerate(levels) if level]
    first = headings[0] if headings else len(lines)
    starts = ([0] if page and first else list(range(first))) + headings
    for start, end in zip(starts, [*starts[1:], len(lines)]):
        source = f"第 {page} 页" if page else f"第 {start + 1} 段"
        if levels[start]:
            source += " · " + lines[start].lstrip("#").strip()
        yield Section(source, "\n".join(lines[start:end]), levels[start], page)


def sections(document: KnowledgeDocument) -> Iterator[Section]:
    content = document.content
    if content.startswith("【读取范围："):
        content = content.partition("\n")[2]
    if document.fileName.lower().endswith(".pdf"):
        parts = PAGE_MARKER.split(content)
        if len(parts) > 1:
            for number, text in zip(parts[1::2], parts[2::2]):
                yield from split_sections(text, int(number))
            return
    yield from split_sections(content)


def document_label(document: KnowledgeDocument) -> str:
    return " · ".join(value for value in (
        "学校共享" if document.scope == "school" else "", document.fileName,
        document.publisher, document.version, document.stage, document.subject
    ) if value)


def retrieve(prompt: str, documents: list[KnowledgeDocument]) -> list[Passage]:
    terms = keywords(prompt)
    if not terms:
        return []
    hits: list[tuple[int, Passage]] = []
    for document in documents:
        metadata = document_label(document)
        title_hits = len(terms & keywords(metadata))
        for index, section in enumerate(sections(document), 1):
            for start in range(0, len(section.text), PASSAGE_STEP):
                text = section.text[start:start + MAX_PASSAGE].strip()
                matches = len(terms & keywords(text))
                if matches:
                    passage = Passage(document.id, index, f"{metadata} · {section.source}", text, document.revision)
                    hits.append((matches * 2 + title_hits, passage))
                if start + MAX_PASSAGE >= len(section.text):
                    break
    hits.sort(key=lambda hit: hit[0], reverse=True)
    return [passage for _, passage in hits[:4]]


class KnowledgeTurn:
    stage = {"stage": "knowledge", "label": "正在检索教学资料"}

    def __init__(self, documents: list[KnowledgeDocument], previous: KnowledgeContext):
        self.documents = documents
        self.previous = previous
        self.passages: list[Passage] = []
        self.lock = Lock()

    def locate(self, reference: Reference) -> tuple[KnowledgeDocument, list[Section]] | None:
        document = next((item for item in self.documents if item.id == reference.documentId), None)
        if document is None or document.revision != reference.revision:
            return None
        parts = list(sections(document))
        return (document, parts) if reference.section <= len(parts) else None

    def context(self) -> dict:
        sources = []
        for number, reference in enumerate(self.previous.sources, 1):
            if current := self.locate(reference):
                document, parts = current
                sources.append({"number": number, "location": f"{document.fileName} · {parts[reference.section - 1].source}"})
        if sources:
            return {"question": self.previous.question, "sources": sources}
        return {"status": "unavailable", "message": STALE_SOURCE} if self.previous.sources else {}

    def search(self, query: MaterialQuery) -> dict:
        if query.relation == "search":
            hits = retrieve(query.query, self.documents)
            if not hits:
                return {"status": "not_found", "message": "在当前资料范围内没有找到相关依据。"}
        else:
            number = query.sourceNumber or (1 if len(self.previous.sources) == 1 else 0)
            if number == 0 or number > len(self.previous.sources):
                return {"status": "clarify", "message": "请明确要沿用的资料和章节或页码。",
                        "previousSources": self.context().get("sources", [])}
            reference = self.previous.sources[number - 1]
            if not (current := self.locate(reference)):
                return {"status": "unavailable", "message": STALE_SOURCE}
            document, parts = current
            hits = self.adjacent(document, parts, reference.section, query.relation)
            if not hits:
                return {"status": "not_found", "message": "原文没有可定位的相邻章节或页，请核对标题或页码。"}
        references = []
        with self.lock:
            for passage in hits:
                if passage not in self.passages:
                    self.passages.append(passage)
                references.append({"id": self.passages.index(passage) + 1, "source": passage.source, "text": passage.text})
        return {"status": "found", "references": references}

    @staticmethod
    def adjacent(document: KnowledgeDocument, parts: list[Section], index: int, relation: str) -> list[Passage]:
        if relation == "same_section":
            positions = [index]
        elif relation == "next_page":
            page = parts[index - 1].page
            positions = [i for i, part in enumerate(parts, 1) if page and part.page == page + 1][:4]
        else:
            # 分页可能把章节拆开。取原文上一个标题的级别，定位后续同级标题。
            level = next((part.level for part in reversed(parts[:index]) if part.level), "")
            next_index = next((i for i in range(index + 1, len(parts) + 1) if level and parts[i - 1].level == level), 0)
            positions = [next_index] if next_index else []
        label = document_label(document)
        return [Passage(document.id, i, f"{label} · {parts[i - 1].source}", parts[i - 1].text[:MAX_PASSAGE], document.revision)
                for i in positions]

    def citations(self, answer: str) -> tuple[str, list[dict]]:
        used = {int(number) for number in CITATION.findall(answer)}
        numbered = list(enumerate(self.passages, 1))
        selected = [(i, passage) for i, passage in numbered if i in used] or numbered
        references = dict.fromkeys((passage.document_id, passage.section, passage.revision) for _, passage in selected)
        return sources(selected), [{"documentId": doc, "section": section, "revision": rev}
                                   for doc, section, rev in references if doc]


def sources(passages: list[tuple[int, Passage]]) -> str:
    if not passages:
        return ""
    lines = []
    for number, passage in passages:
        label = " ".join(passage.source.split())
        label = re.sub(r"([\\\[\]()*_\x60<>])", r"\\\1", label)
        lines.append(f"- 【资料 {number}】{label}")
    return "\n\n**资料库来源**\n" + "\n".join(lines)
