"""MathType MTEF v5 / Office Math → LaTeX。无法保真的公式交给质检拦截。"""

import re
import struct


def equation_native(data: bytes) -> bytes:
    """按 CFB 目录和扇区链读取 Equation Native，返回去掉 OLE 头的 MTEF。"""
    if data[:8] != bytes.fromhex("d0cf11e0a1b11ae1"):
        raise ValueError("不是 OLE2 文件")
    shift, mini_shift = struct.unpack_from("<HH", data, 30)
    if shift not in (9, 12) or mini_shift != 6:
        raise ValueError("非法 CFB 扇区大小")
    size = 1 << shift
    fat_count, directory, _, cutoff, mini_fat, mini_count, difat, difat_count = struct.unpack_from(
        "<8I", data, 44
    )

    def sector(index):
        start = (index + 1) * size
        if start + size > len(data):
            raise ValueError("CFB 扇区越界")
        return data[start:start + size]

    def words(block):
        return struct.unpack(f"<{len(block) // 4}I", block)

    ids = list(words(data[76:512]))
    if difat_count > len(data) // size:
        raise ValueError("DIFAT 过长")
    for _ in range(difat_count):
        entries = words(sector(difat))
        ids.extend(entries[:-1])
        difat = entries[-1]
    fat = words(b"".join(sector(i) for i in ids[:fat_count]))

    def chain(index, table=fat, read=sector):
        seen = set()
        blocks = []
        while index != 0xFFFFFFFE:
            if index >= len(table) or index in seen:
                raise ValueError("CFB 扇区链损坏")
            seen.add(index)
            blocks.append(read(index))
            index = table[index]
        return b"".join(blocks)

    entries = chain(directory)
    streams = {}
    for offset in range(0, len(entries), 128):
        entry = entries[offset:offset + 128]
        if entry[66] in (2, 5):
            name = entry[:entry[64] - 2].decode("utf-16le")
            streams[name] = struct.unpack_from("<IQ" if shift == 12 else "<II", entry, 116)
    if "Equation Native" not in streams:
        raise ValueError("缺少 Equation Native")
    start, length = streams["Equation Native"]
    if length < cutoff:
        # 短流按 64 字节编址，根流本身仍然走普通 FAT。
        base, total = streams["Root Entry"]
        pool = chain(base)[:total]
        table = words(chain(mini_fat)[:mini_count * size])
        raw = chain(start, table, lambda i: pool[i * 64:(i + 1) * 64])
    else:
        raw = chain(start)
    header, count = struct.unpack_from("<H6xI", raw)
    if header < 12 or header + count > min(length, len(raw)):
        raise ValueError("Equation Native 长度错误")
    return raw[header:header + count]


_SYMBOLS = {
    "\uef02": r"\,", "\uef04": r"\;", "\uef05": r"\quad ", "\uef0a": r"\quad ",
    "−": "-", "﹣": "-", "–": "-", "∣": "|", "∥": r"\parallel", "‖": r"\parallel",
    "⊥": r"\perp", "⊿": r"\triangle", "△": r"\triangle", "∆": r"\triangle", "▵": r"\triangle",
    "∽": r"\sim", "～": r"\sim", "°": r"^\circ", "∘": r"\circ",
    "·": r"\cdot", "⋅": r"\cdot", "…": r"\ldots", "⋯": r"\cdots",
    "□": r"\square", "′": "'", "″": "''", "∞": r"\infty",
    "\u200b": "", "\u2061": "", "\u2062": "", "\u00a0": " ",
    "\u2009": r"\,", "\u2002": r"\;", "\u2003": r"\quad",
}
_SYMBOLS.update(zip("×÷≠≤≥±∓∠≅∼∵∴≈≡→⇒⇔∈∉∪∩⊙",
                    (f"\\{s}" for s in "times div neq le ge pm mp angle cong sim because therefore approx equiv to Rightarrow Leftrightarrow in notin cup cap odot".split()), strict=True))
_SYMBOLS.update(zip("αβγδεζηθικλμνξπρστυφχψωΓΔΘΛΞΠΣΦΨΩ",
                    (f"\\{s}" for s in "alpha beta gamma delta epsilon zeta eta theta iota kappa lambda mu nu xi pi rho sigma tau upsilon phi chi psi omega Gamma Delta Theta Lambda Xi Pi Sigma Phi Psi Omega".split()), strict=True))


def _symbol(c):
    if c in _SYMBOLS:
        result = _SYMBOLS[c]
        return result + " " if result.startswith(("\\", "^")) and result[-1:].isalpha() else result
    if "！" <= c <= "～":
        c = chr(ord(c) - 0xfee0)
    if "\ue000" <= c <= "\uf8ff" or not c.isprintable():
        raise ValueError(f"未知字符 U+{ord(c):04X}")
    return "\\" + c if c in "{}%&#_$" else c


def _script(mark, value):
    if not value:
        raise ValueError("空上下标")
    if value in (r"\circ", r"^\circ"):
        return r"^\circ "
    return mark + (value if len(value) == 1 and value.isalnum() else "{" + value + "}")


def _fence(left, body, right):
    if left == "{" and not right and body.strip():
        for env in ("matrix", "gathered"):
            body = body.removeprefix(r"\begin{" + env + "}").removesuffix(r"\end{" + env + "}")
        return r"\begin{cases}" + body + r"\end{cases}"
    return left.replace("{", r"\{") + body + right.replace("}", r"\}")


def _template(kind, variation, slots):
    if not slots:
        raise ValueError(f"模板 {kind} 缺少内容")
    a = slots[0]
    if kind <= 7:
        left, right = [(r"\langle ", r"\rangle "), "()", "{}", "[]", "||",
                       (r"\Vert ", r"\Vert "), (r"\lfloor ", r"\rfloor "),
                       (r"\lceil ", r"\rceil ")][kind]
        return _fence("" if variation == 2 else left, a, "" if variation == 1 else right)
    if kind == 10:
        if not a or (variation and not slots[1]):
            raise ValueError("根式缺项")
        degree = f"[{slots[1]}]" if variation else ""
        return rf"\sqrt{degree}{{{a}}}"
    if kind == 11:
        if not a or not slots[1]:
            raise ValueError("分数缺项")
        return rf"\frac{{{a}}}{{{slots[1]}}}"
    if kind in (12, 13):
        bar = "overline" if kind == 13 else "underline"
        result = f"\\{bar}{{{a}}}"
        return f"\\{bar}{{{result}}}" if variation & 1 else result
    if kind == 14 and variation in (20, 36):
        arrow = "xleftarrow" if variation == 20 else "xrightarrow"
        return f"\\{arrow}{{{a}}}"
    if kind == 21 and len(slots) == 4:
        return slots[3] + _script("_", slots[1]) + _script("^", slots[2]) + a
    if kind == 24:
        if variation & 1:
            return rf"\overbrace{{{a}}}^{{{slots[1]}}}"
        return rf"\underbrace{{{a}}}_{{{slots[1]}}}"
    if kind in (27, 28, 29):
        sub = _script("_", a) if kind != 28 else ""
        sup = _script("^", slots[-1]) if kind != 27 else ""
        return ("{}" if variation & 1 else "") + sub + sup
    raise ValueError(f"未知模板 {kind}")


class _MTEF:
    def __init__(self, data, *, records_only=False):
        self.data = data
        if records_only:
            self.legacy = False
            self.pos = 0
            return
        self.pos = 5
        self.legacy = data[0] == 3
        if data[0] == 5:
            self.string()
            self.byte()
        elif not self.legacy:
            raise ValueError(f"未知 MTEF 版本 {data[0]}")

    def byte(self):
        value = self.data[self.pos]
        self.pos += 1
        return value

    def word(self):
        return self.byte() | self.byte() << 8

    def number(self):
        n = self.byte()
        return self.word() if n == 255 else n

    def string(self):
        self.pos = self.data.index(0, self.pos) + 1

    def formatting(self, tag):
        if tag == 7:
            # 标尺的每个制表位由类型和位置组成
            tabs = self.byte()
            self.pos += 3 * tabs
        elif tag == 8:
            self.number()
            self.byte()
        elif tag == 9:
            length = {100: 3, 101: 2}.get(self.byte(), 1)
            self.pos += length
        elif 10 <= tag <= 14:
            return
        elif tag == 15:
            self.number()
        elif tag == 16:
            flags = self.byte()
            self.pos += 8 if flags & 1 else 6
            if flags & 4:
                self.string()
        elif tag in (17, 19):
            if tag == 17:
                self.number()
            self.string()
        elif tag == 102:  # MathType 附带的 TeX 输入源，排版内容仍以后面的记录为准
            length = self.number()
            self.pos += length
        elif tag == 18:
            self.byte()
            # 字号和间距按半字节打包，每个值以 F 结尾，每组单独对齐。
            for _ in range(2):
                count = self.byte()
                while count > 0:
                    pair = self.byte()
                    count -= (pair >> 4 == 15) + (pair & 15 == 15)
            for _ in range(self.byte()):
                if self.number():
                    self.byte()
        else:
            raise ValueError(f"未知 MTEF 记录 {tag}（偏移 {self.pos - 1}）")

    def character(self, flags, decoration):
        self.number()
        code = None if flags & 32 else self.word()
        if flags & 4:
            self.byte()
        if flags & 16:
            self.word()
        if code is None:
            raise ValueError("缺少 MTCode")
        # 模板自带的伸缩括号是字形，不再重复输出。
        text = "" if decoration else _symbol(chr(code))
        if flags & 1:
            for accent in self.records():
                if accent in (5, 6, 18):
                    text += "'" * {5: 1, 6: 2, 18: 3}[accent]
                else:
                    command = {2: "dot", 3: "ddot", 9: "hat", 11: "vec", 17: "overline"}[accent]
                    text = f"\\{command}{{{text}}}"
        return text

    def records(self, template=False):
        parts = []
        while True:
            tag = self.byte()
            if self.legacy:
                flags, tag = tag >> 4, tag & 15
                if tag == 2:
                    flags = flags & 8 | (flags & 2) >> 1
            elif 1 <= tag <= 6:
                flags = self.byte()
            if tag == 0:
                return parts
            if tag >= 7:
                self.formatting(tag)
                continue
            if flags & 8 and self.word() == 0x8080:
                self.pos += 4
            if tag == 1:
                if flags & 4:
                    self.word()
                if flags & 2:
                    self.formatting(7)
                parts.append("" if flags & 1 else "".join(self.records()).strip())
            elif tag == 2:
                text = self.character(flags, template)
                if not template:
                    parts.append(text)
            elif tag == 3:
                kind, variation = self.byte(), self.byte()
                if variation & 128:
                    variation = (variation & 127) | self.byte() << 8
                self.byte()
                if self.legacy:
                    if kind == 15 and variation == 1:
                        kind, variation = 27, 0
                    elif kind > 7:
                        raise ValueError(f"未知旧版模板 {kind}")
                parts.append(_template(kind, variation, self.records(template=True)))
            elif tag == 4:
                self.pos += 2
                if flags & 2:
                    self.formatting(7)
                rows = self.records()
                parts.append(r"\begin{gathered}" + r"\\".join(rows) + r"\end{gathered}")
            elif tag == 5:
                self.pos += 3
                rows, cols = self.byte(), self.byte()
                self.pos += (rows + 4) // 4 + (cols + 4) // 4
                cells = self.records()
                if not cols or len(cells) != rows * cols:
                    raise ValueError("矩阵缺项")
                lines = ["&".join(cells[i:i + cols]) for i in range(0, len(cells), cols)]
                parts.append(r"\begin{matrix}" + r"\\".join(lines) + r"\end{matrix}")
            elif tag == 6:
                parts.append(self.byte())


def _clean(text):
    text = re.sub(r"(?<=[A-Za-z]) +(?=[^A-Za-z ])", "", text.strip())
    if not text:
        raise ValueError("空公式")
    return text


def mtef_to_latex(data: bytes, *, wmf=False) -> tuple[str, list[str]]:
    """接受 OLE 文件、独立 WMF 或裸 MTEF 流。失败时不返回可能改变题意的半截公式。"""
    try:
        if data.startswith(b"\xd0\xcf"):
            data = equation_native(data)
        if wmf and b"MathTypeUU" in data:
            start = data.index(b"MathTypeUU") + 12
            count = struct.unpack_from("<H", data, start - 2)[0]
            data = data[start:start + count]
            wmf = False
        if wmf:
            # 部分独立 WMF 的 INSI 注释覆盖了字体头，保留了从 EQN_PREFS 到 END 的记录。
            start = data.index(b"AppsMFCC\x01\x00")
            end = start + struct.unpack_from("<H", data, start - 2)[0]
            if end > len(data):
                raise ValueError("WMF 注释截断")
            data = data[data.index(b"\x12\x00\x08", start, end):end]
        reader = _MTEF(data, records_only=wmf)
        text = _clean("".join(reader.records()))
        # 旧版 Equation Native 可能在顶层 END 后保留编辑前的缓存。
        if wmf and data[reader.pos:].strip(b"\0"):
            raise ValueError("公式结束后仍有未解析记录")
        return text, []
    except (ValueError, IndexError, KeyError, TypeError, struct.error, RecursionError) as exc:
        return "", [f"MTEF 解析失败：{exc}"]


_M = "{http://schemas.openxmlformats.org/officeDocument/2006/math}"


def _omml(node):
    tag = node.tag.split("}")[-1]
    if tag.endswith("Pr"):
        return ""
    if tag == "t":
        return "".join(_symbol(c) for c in node.text or "")

    def slot(name):
        child = node.find(_M + name)
        return _omml(child).strip() if child is not None else ""

    def prop(name, default):
        element = node.find(f"{_M}{tag}Pr/{_M}{name}")
        return default if element is None else element.get(_M + "val", default)

    if tag == "f":
        return _template(11, 0, [slot("num"), slot("den")])
    if tag == "rad":
        degree = slot("deg")
        return _template(10, bool(degree), [slot("e"), degree])
    if tag in ("sSup", "sSub", "sSubSup"):
        base = slot("e")
        if tag != "sSup":
            base += _script("_", slot("sub"))
        if tag != "sSub":
            base += _script("^", slot("sup"))
        return base
    if tag == "d":
        body = prop("sepChr", "|").join(_omml(e) for e in node.findall(_M + "e"))
        return _fence(prop("begChr", "("), body, prop("endChr", ")"))
    if tag in ("eqArr", "m", "mr"):
        cells = [_omml(e).strip() for e in node if e.tag in (_M + "e", _M + "mr")]
        if tag == "mr":
            return "&".join(cells)
        return r"\begin{matrix}" + r"\\".join(cells) + r"\end{matrix}"
    if tag == "bar":
        return _template(12 if prop("pos", "top") == "bot" else 13, 0, [slot("e")])
    if tag in ("acc", "limUpp"):
        mark = prop("chr", "̂") if tag == "acc" else slot("lim")
        command = {"̅": "overline", "¯": "overline", "̂": "hat", "⃗": "vec",
                   "̇": "dot", r"\cdot": "dot", "¨": "ddot", "̈": "ddot"}.get(mark)
        if command:
            return f"\\{command}{{{slot('e')}}}"
        if tag == "limUpp":
            return rf"\overset{{{mark}}}{{{slot('e')}}}"
    if tag in ("oMath", "oMathPara", "r", "e", "num", "den", "deg", "sup", "sub", "lim", "box"):
        return "".join(_omml(e) for e in node)
    raise ValueError(f"未知 OMML 结构 {tag}")


def omml_to_latex(node) -> tuple[str, list[str]]:
    try:
        return _clean(_omml(node)), []
    except (ValueError, RecursionError) as exc:
        return "", [f"OMML 解析失败：{exc}"]

