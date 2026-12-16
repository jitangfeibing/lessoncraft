import re

from docx import Document
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls
from latex2mathml.converter import convert as mathml
from mathml2omml import convert as office_math


INLINE = re.compile(r"(\*\*|\$\$[^$\n]{1,600}\$\$|\$[^$\s][^$\n]{0,598}\$)")
HEADING = re.compile(r"^(#{1,6})[ \t]+(.+)")
SEPARATOR = re.compile(r":?-{3,}:?")


def add_inline(paragraph, text: str, *, bold=False):
    base_bold = bold
    for token in INLINE.split(text):
        if token == "**":
            bold = not bold if not base_bold else True
            continue
        if token.startswith("$") and token.endswith("$") and len(token) > 2:
            try:
                markup = office_math(mathml(token.strip("$").strip()))
                wrapper = parse_xml(f"<m:oMathPara {nsdecls('m')}>{markup}</m:oMathPara>")
                paragraph._p.append(wrapper[0])
                continue
            except Exception:
                # 少数扩展 LaTeX 命令无法转换，原式保留在教师文档中。
                pass
        if token:
            paragraph.add_run(token).bold = bold or None


def table_cells(line: str) -> list[str]:
    line = line.strip()
    if "|" not in line:
        return []
    return [cell.strip().replace(r"\|", "|") for cell in re.split(r"(?<!\\)\|", line.strip("|"))]


def render_docx(buffer, title: str, content: str):
    doc = Document()
    doc.add_heading(title, 0)
    append_markdown(doc, content)
    doc.save(buffer)


def append_markdown(doc, content: str, inline=add_inline):
    lines = content.splitlines()
    index = 0
    while index < len(lines):
        line = lines[index].strip()
        cells = table_cells(line)
        delimiter = table_cells(lines[index + 1]) if index + 1 < len(lines) else []
        if len(cells) >= 2 and len(delimiter) == len(cells) and all(SEPARATOR.fullmatch(cell) for cell in delimiter):
            table = doc.add_table(rows=1, cols=len(cells), style="Table Grid")
            for cell, value in zip(table.rows[0].cells, cells):
                inline(cell.paragraphs[0], value, bold=True)
            index += 2
            while index < len(lines):
                row = table_cells(lines[index])
                if len(row) != len(cells):
                    break
                for cell, value in zip(table.add_row().cells, row):
                    inline(cell.paragraphs[0], value)
                index += 1
            continue
        if heading := HEADING.match(line):
            inline(doc.add_heading(level=len(heading[1])), heading[2])
        elif line.startswith(("- ", "* ")):
            inline(doc.add_paragraph(style="List Bullet"), line[2:])
        elif line:
            inline(doc.add_paragraph(), line)
        index += 1
