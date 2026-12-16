from dataclasses import dataclass, field
from xml.etree import ElementTree as ET

from pptx import Presentation

from slide_models import TEMPLATES, Slide, SlideCard, SlideImageSlot, SlideTable, get_template, page_layout, slide_lines as lines
from slide_render import HEIGHT, WIDTH, Scene, SlideSpaceError, as_svg, circle_diagram, draw_pptx, pptx_size
from svg_pptx import SVG_NS, compile_svg_to_slide, sanitize_svg
from teaching_drawing import illustration_scene


LEFT, RIGHT = 72, 1208
BODY_WIDTH = RIGHT - LEFT


def _palette(template: dict) -> dict:
    colors = dict(template.get("colors") or {})
    paper = colors.get("paper", "FFFFFF")
    ink = colors.get("ink", "22252A")
    accent = colors.get("accent", "2F4E8A")
    tint = colors.get("tint", "F0F4F8")
    return {
        "paper": paper,
        "surface": colors.get("surface", "FFFFFF" if paper != "1E2A26" else "263530"),
        "ink": ink,
        "sub": colors.get("sub", ink),
        "accent": accent,
        "accent2": colors.get("accent2", accent),
        "line": colors.get("line", tint),
        "tint": tint,
        "dark": colors.get("dark", accent),
        "headerInk": colors.get("headerInk", "FFFFFF"),
    }


def cover_scene(template: dict, title: str, grade: str, cover_asset: str = "") -> Scene:
    colors = _palette(template)
    scene = Scene(colors["paper"])
    ink, accent, sub = colors["ink"], colors["accent"], colors["sub"]
    cover_style = template.get("cover", "open")

    if cover_asset:
        # 若有封面主视觉图，采用大气左文右图布局。
        scene.rounded_rect((LEFT, 92, 68, 7), accent, radius=4)
        scene.text((LEFT, 122, 600, 34), f"教学课件 · {grade or '课堂教学'}", 22, accent, bold=True)
        scene.text((LEFT, 182, 610, 290), title or "教学课件", 64, ink, bold=True, minimum=28)
        scene.rounded_rect((LEFT, 520, 420, 62), colors["tint"], accent, weight=1, radius=14)
        scene.text((LEFT + 22, 534, 376, 36), template.get("name", "课堂教学"), 20, ink, bold=True)
        scene.image((722, 76, 492, 568), cover_asset, radius=20, fill=colors["tint"], stroke=accent, ink=sub)
        return scene

    if cover_style == "split":
        scene.background = colors["dark"]
        scene.rectangle((910, 0, WIDTH - 910, HEIGHT), accent)
        scene.rounded_rect((LEFT, 198, 92, 6), colors["tint"], radius=3)
        scene.text((LEFT, 138, 760, 36), "课工坊智慧教学课件", 22, colors["tint"], bold=True)
        scene.text((LEFT, 232, 790, 240), title or "教学课件", 74, "FFFFFF", bold=True, minimum=30)
        scene.text((LEFT, 515, 760, 44), grade or "课堂教学", 26, colors["tint"])
        return scene

    if cover_style == "frame":
        scene.rounded_rect((48, 48, WIDTH - 96, HEIGHT - 96), colors["surface"], accent, weight=2, radius=18)
        scene.rounded_rect((86, 176, 6, 350), accent, radius=3)
        scene.text((124, 176, 980, 36), "教学课件", 22, accent, bold=True)
        scene.text((124, 234, 1010, 240), title or "教学课件", 74, ink, bold=True, minimum=30)
        scene.text((124, 500, 980, 42), grade or "课堂教学", 26, sub)
        return scene

    if cover_style == "band":
        scene.rectangle((0, 0, WIDTH, 186), colors["dark"])
        scene.text((LEFT, 74, BODY_WIDTH, 40), "课工坊 · 教学课件", 24, colors["tint"], bold=True)
        scene.text((LEFT, 246, BODY_WIDTH, 224), title or "教学课件", 76, ink, bold=True, minimum=30)
        scene.line((LEFT, 514), (RIGHT, 514), accent, 2)
        scene.text((LEFT, 540, BODY_WIDTH, 42), grade or "课堂教学", 26, accent, bold=True)
        return scene

    # "open"
    scene.rounded_rect((LEFT, 184, 112, 8), accent, radius=4)
    scene.line((LEFT + 128, 188), (RIGHT, 188), colors["tint"], 2)
    scene.text((LEFT, 236, BODY_WIDTH, 244), title or "教学课件", 78, ink, bold=True, minimum=30)
    scene.rounded_rect((LEFT, 520, 240, 50), colors["tint"], radius=25)
    scene.text((LEFT + 16, 531, 208, 30), grade or "课堂教学", 22, accent, bold=True, center=True)
    return scene


def _cards_from_page(page: Slide, target: int = 3) -> list[SlideCard]:
    if page.cards:
        return page.cards[:4]
    items = [p.strip() for p in page.points + page.tasks if p.strip()]
    if not items and page.focus.strip():
        items = [page.focus.strip()]
    cards: list[SlideCard] = []
    for idx, raw in enumerate(items[:4], start=1):
        if "：" in raw and len(raw.split("：", 1)[0]) <= 16:
            head, body = raw.split("：", 1)
            cards.append(SlideCard(heading=head.strip(), body=body.strip()))
        elif ":" in raw and len(raw.split(":", 1)[0]) <= 16:
            head, body = raw.split(":", 1)
            cards.append(SlideCard(heading=head.strip(), body=body.strip()))
        else:
            cards.append(SlideCard(heading=f"要点 {idx}", body=raw))
    while len(cards) < min(target, 2) and page.focus.strip():
        cards.append(SlideCard(heading="核心提示", body=page.focus.strip()))
    return cards


def _footer_bar(scene: Scene, page: Slide, colors: dict):
    has_interaction = bool(page.interaction and page.interaction.strip())
    if has_interaction:
        bar_y = 636
        scene.rounded_rect((LEFT, bar_y, BODY_WIDTH, 48), colors["tint"], colors["accent"], weight=1, radius=24)
        scene.rounded_rect((LEFT + 10, bar_y + 8, 108, 32), colors["accent"], radius=16)
        scene.text((LEFT + 10, bar_y + 13, 108, 24), "课堂互动", 16, colors["headerInk"], bold=True, center=True)
        scene.text((LEFT + 132, bar_y + 11, BODY_WIDTH - 150, 28), page.interaction.strip(), 19, colors["ink"], bold=True)
        if page.source:
            scene.text((LEFT, 690, BODY_WIDTH, 22), f"参考 · {page.source}", 13, colors["sub"], minimum=11)
    elif page.source:
        scene.text((LEFT, 660, BODY_WIDTH, 34), f"参考 · {page.source}", 16, colors["sub"], minimum=12)


def _content_bottom(page: Slide) -> int:
    return 618 if (page.interaction and page.interaction.strip()) else 642


def _visual(scene: Scene, page: Slide, colors: dict):
    bottom = _content_bottom(page)
    img_w = 528
    img_h = bottom - 186 - (36 if page.imageCaption.strip() else 0)
    scene.image(
        (LEFT, 186, img_w, img_h),
        page.imageAsset,
        radius=16,
        fill=colors["tint"],
        stroke=colors["accent"],
        ink=colors["sub"],
    )
    if page.imageCaption.strip():
        scene.text((LEFT, 186 + img_h + 10, img_w, 28), page.imageCaption.strip(), 16, colors["sub"], center=True)

    rx = LEFT + img_w + 34
    rw = RIGHT - rx
    body_top = 186
    if page.focus.strip():
        scene.rounded_rect((rx, 186, rw, 126), colors["tint"], radius=14)
        scene.rounded_rect((rx, 186, 6, 126), colors["accent"], radius=3)
        scene.text((rx + 22, 202, rw - 36, 98), page.focus, 30, colors["ink"], bold=True, minimum=18)
        body_top = 330
    scene.rounded_rect((rx, body_top, rw, bottom - body_top), colors["surface"], colors["tint"], weight=1.5, radius=14)
    body_text = lines(page.points + page.tasks)
    if body_text:
        scene.text((rx + 24, body_top + 22, rw - 48, bottom - body_top - 40), body_text, 25, colors["ink"], minimum=16)


def _timeline(scene: Scene, page: Slide, colors: dict):
    bottom = _content_bottom(page)
    top = 184
    if page.focus.strip():
        scene.text((LEFT, top, BODY_WIDTH, 52), page.focus, 28, colors["accent"], bold=True, minimum=18)
        top += 66
    cards = _cards_from_page(page, target=3)
    count = max(len(cards), 1)
    gap = 20
    card_w = (BODY_WIDTH - gap * (count - 1)) / count
    line_y = top + 28
    if count > 1:
        first_cx = LEFT + card_w / 2
        last_cx = RIGHT - card_w / 2
        scene.line((first_cx, line_y), (last_cx, line_y), colors["accent"], 3)
    card_y = top + 70
    card_h = bottom - card_y
    for idx, card in enumerate(cards):
        cx = LEFT + idx * (card_w + gap)
        badge_x = cx + card_w / 2 - 24
        scene.ellipse((badge_x, top + 4, 48, 48), colors["accent"])
        scene.text((badge_x, top + 14, 48, 30), str(idx + 1), 22, colors["headerInk"], bold=True, center=True)
        scene.rounded_rect((cx, card_y, card_w, card_h), colors["surface"], colors["tint"], weight=1.5, radius=14)
        scene.rounded_rect((cx, card_y, card_w, 8), colors["accent"], radius=4)
        scene.text((cx + 18, card_y + 24, card_w - 36, 62), card.heading or f"阶段 {idx + 1}", 25, colors["ink"], bold=True, minimum=16)
        scene.text((cx + 18, card_y + 96, card_w - 36, card_h - 114), card.body, 21, colors["sub"], minimum=14)


def _cards(scene: Scene, page: Slide, colors: dict):
    bottom = _content_bottom(page)
    top = 184
    if page.focus.strip():
        scene.rounded_rect((LEFT, top, BODY_WIDTH, 68), colors["tint"], radius=12)
        scene.text((LEFT + 22, top + 14, BODY_WIDTH - 44, 42), page.focus, 27, colors["accent"], bold=True, minimum=17)
        top += 88
    cards = _cards_from_page(page, target=3)
    count = max(len(cards), 1)
    gap = 20
    card_w = (BODY_WIDTH - gap * (count - 1)) / count
    card_h = bottom - top
    for idx, card in enumerate(cards):
        cx = LEFT + idx * (card_w + gap)
        scene.rounded_rect((cx, top, card_w, card_h), colors["surface"], colors["tint"], weight=1.5, radius=16)
        scene.rounded_rect((cx + 18, top + 20, 44, 30), colors["tint"], radius=15)
        scene.text((cx + 18, top + 24, 44, 24), f"0{idx + 1}", 16, colors["accent"], bold=True, center=True)
        scene.text((cx + 18, top + 64, card_w - 36, 72), card.heading or f"要点 {idx + 1}", 26, colors["ink"], bold=True, minimum=16)
        scene.line((cx + 18, top + 142), (cx + card_w - 18, top + 142), colors["tint"], 2)
        scene.text((cx + 18, top + 160, card_w - 36, card_h - 180), card.body, 22, colors["sub"], minimum=14)


def _concept(scene: Scene, page: Slide, colors: dict):
    bottom = _content_bottom(page)
    has_img = bool(page.imageAsset)
    has_circle = page.diagram == "circle" or page.visualKind == "diagram_circle"
    text_w = 620 if (has_img or has_circle) else BODY_WIDTH
    body_y = 186
    if page.focus.strip():
        scene.rounded_rect((LEFT, 186, text_w, 134), colors["tint"], radius=14)
        scene.rounded_rect((LEFT, 186, 6, 134), colors["accent"], radius=3)
        scene.text((LEFT + 26, 204, text_w - 44, 100), page.focus, 38 if (has_img or has_circle) else 46, colors["accent"], bold=True, minimum=20)
        body_y = 338
    scene.rounded_rect((LEFT, body_y, text_w, bottom - body_y), colors["surface"], colors["tint"], weight=1.5, radius=14)
    scene.text((LEFT + 26, body_y + 22, text_w - 52, bottom - body_y - 40), lines(page.points + page.tasks), 28, colors["ink"], minimum=16)
    if has_img:
        scene.image((LEFT + text_w + 30, 186, RIGHT - (LEFT + text_w + 30), bottom - 186), page.imageAsset, radius=16, fill=colors["tint"], stroke=colors["accent"], ink=colors["sub"])
    elif has_circle:
        circle_diagram(scene, 826, 240, 292, colors)


def _steps(scene: Scene, page: Slide, colors: dict):
    bottom = _content_bottom(page)
    top = 184
    if page.focus.strip():
        scene.text((LEFT, top, BODY_WIDTH, 60), page.focus, 32, colors["accent"], bold=True, minimum=18)
        top += 76
    sequence = [item.strip() for item in (page.points or page.tasks) if item.strip()]
    has_tasks = bool(page.points and any(t.strip() for t in page.tasks))
    list_bottom = bottom - (82 if has_tasks else 0)
    if sequence:
        row_h = min(92, max(58, (list_bottom - top - 12 * (len(sequence) - 1)) / len(sequence)))
        for idx, step in enumerate(sequence[:5]):
            y = top + idx * (row_h + 12)
            scene.rounded_rect((LEFT, y, BODY_WIDTH, row_h), colors["surface"], colors["tint"], weight=1.5, radius=12)
            scene.ellipse((LEFT + 18, y + (row_h - 38) / 2, 38, 38), colors["accent"])
            scene.text((LEFT + 18, y + (row_h - 24) / 2, 38, 26), str(idx + 1), 19, colors["headerInk"], bold=True, center=True)
            scene.text((LEFT + 74, y + 10, BODY_WIDTH - 96, row_h - 18), step, 26, colors["ink"], minimum=15, middle=True)
    if has_tasks:
        scene.rounded_rect((LEFT, list_bottom + 12, BODY_WIDTH, 58), colors["tint"], radius=12)
        scene.text((LEFT + 22, list_bottom + 24, BODY_WIDTH - 44, 36), "课堂任务 · " + " · ".join(t.strip() for t in page.tasks if t.strip()), 22, colors["accent"], bold=True, minimum=15)


def _compare(scene: Scene, page: Slide, colors: dict):
    bottom = _content_bottom(page)
    top = 184
    if page.focus.strip():
        scene.text((LEFT, top, BODY_WIDTH, 60), page.focus, 30, colors["ink"], bold=True, minimum=18)
        top += 76
    headings = (page.labels + ["对比方面 A", "对比方面 B"])[:2]
    col_w = (BODY_WIDTH - 64) / 2
    card_h = bottom - top
    for idx, (x, heading, values) in enumerate(zip((LEFT, RIGHT - col_w), headings, (page.points, page.tasks))):
        bg = colors["surface"] if idx == 0 else colors["tint"]
        scene.rounded_rect((x, top, col_w, card_h), bg, colors["tint"], weight=1.5, radius=16)
        scene.rounded_rect((x, top, col_w, 58), colors["accent"] if idx == 0 else colors["dark"], radius=14)
        scene.text((x + 20, top + 12, col_w - 40, 36), heading or f"方面 {idx + 1}", 26, colors["headerInk"], bold=True, minimum=16)
        scene.text((x + 24, top + 80, col_w - 48, card_h - 100), lines(values), 26, colors["ink"], minimum=15)
    scene.ellipse((640 - 26, top + card_h / 2 - 26, 52, 52), colors["accent"])
    scene.text((640 - 26, top + card_h / 2 - 14, 52, 30), "VS", 20, colors["headerInk"], bold=True, center=True)


def _experiment(scene: Scene, page: Slide, colors: dict):
    bottom = _content_bottom(page)
    top = 184
    if page.focus.strip():
        scene.text((LEFT, top, BODY_WIDTH, 54), page.focus, 30, colors["accent"], bold=True, minimum=18)
        top += 66
    has_tasks = any(t.strip() for t in page.tasks)
    main_bottom = bottom - (76 if has_tasks else 0)
    left_w = 450 if page.table else BODY_WIDTH
    scene.rounded_rect((LEFT, top, left_w, main_bottom - top), colors["surface"], colors["tint"], weight=1.5, radius=14)
    scene.text((LEFT + 22, top + 18, left_w - 44, main_bottom - top - 34), lines(page.points, numbered=True), 25, colors["ink"], minimum=15)
    if page.table:
        tx = LEFT + left_w + 26
        tw = RIGHT - tx
        scene.text((tx, top, tw, 32), "实验记录表", 21, colors["accent"], bold=True)
        scene.table((tx, top + 40, tw, main_bottom - top - 40), [page.table.headers, *page.table.rows], colors)
    if has_tasks:
        scene.rounded_rect((LEFT, main_bottom + 12, BODY_WIDTH, 56), colors["tint"], radius=12)
        scene.text((LEFT + 22, main_bottom + 24, BODY_WIDTH - 44, 34), "观察与讨论 · " + " · ".join(t.strip() for t in page.tasks if t.strip()), 22, colors["ink"], minimum=15)


def _example(scene: Scene, page: Slide, colors: dict):
    bottom = _content_bottom(page)
    top = 184
    if page.focus.strip():
        scene.rounded_rect((LEFT, top, BODY_WIDTH, 118), colors["tint"], radius=14)
        scene.rounded_rect((LEFT, top, 6, 118), colors["accent"], radius=3)
        scene.text((LEFT + 26, top + 16, BODY_WIDTH - 48, 88), page.focus, 31, colors["ink"], bold=True, minimum=18)
        top += 136
    has_tasks = any(t.strip() for t in page.tasks)
    step_bottom = bottom - (76 if has_tasks else 0)
    scene.rounded_rect((LEFT, top, BODY_WIDTH, step_bottom - top), colors["surface"], colors["tint"], weight=1.5, radius=14)
    scene.text((LEFT + 26, top + 20, BODY_WIDTH - 52, step_bottom - top - 38), lines(page.points, numbered=True), 28, colors["ink"], minimum=15)
    if has_tasks:
        scene.rounded_rect((LEFT, step_bottom + 12, BODY_WIDTH, 56), colors["tint"], radius=12)
        scene.text((LEFT + 22, step_bottom + 24, BODY_WIDTH - 44, 34), "追问与思考 · " + " · ".join(t.strip() for t in page.tasks if t.strip()), 22, colors["accent"], bold=True, minimum=15)


def _practice(scene: Scene, page: Slide, colors: dict):
    bottom = _content_bottom(page)
    top = 184
    if page.focus.strip():
        scene.rounded_rect((LEFT, top, BODY_WIDTH, 118), colors["tint"], radius=14)
        scene.text((LEFT + 26, top + 18, BODY_WIDTH - 52, 86), page.focus, 32, colors["ink"], bold=True, minimum=18)
        top += 136
    left_w = 540
    scene.rounded_rect((LEFT, top, left_w, bottom - top), colors["surface"], colors["tint"], weight=1.5, radius=14)
    scene.text((LEFT + 22, top + 20, left_w - 44, bottom - top - 40), lines(page.points + page.tasks), 26, colors["ink"], minimum=15)
    wx = LEFT + left_w + 28
    ww = RIGHT - wx
    scene.rounded_rect((wx, top, ww, bottom - top), colors["surface"], colors["accent"], weight=1.5, radius=14)
    scene.text((wx + 20, top + 16, ww - 40, 34), "思考 / 演算区", 22, colors["accent"], bold=True)
    for ratio in (0.34, 0.56, 0.78):
        ly = top + (bottom - top) * ratio
        scene.line((wx + 20, ly), (RIGHT - 20, ly), colors["tint"], 2)


def _summary(scene: Scene, page: Slide, colors: dict):
    bottom = _content_bottom(page)
    top = 184
    if page.focus.strip():
        scene.rounded_rect((LEFT, top, BODY_WIDTH, 130), colors["dark"], radius=16)
        scene.text((LEFT + 30, top + 24, BODY_WIDTH - 60, 86), page.focus, 38, "FFFFFF", bold=True, minimum=20)
        top += 150
    has_both = bool(page.points and page.tasks)
    if has_both:
        col_w = (BODY_WIDTH - 24) / 2
        scene.rounded_rect((LEFT, top, col_w, bottom - top), colors["surface"], colors["tint"], weight=1.5, radius=14)
        scene.text((LEFT + 22, top + 18, col_w - 44, 34), "知识回顾", 22, colors["accent"], bold=True)
        scene.text((LEFT + 22, top + 62, col_w - 44, bottom - top - 80), lines(page.points), 24, colors["ink"], minimum=15)
        rx = LEFT + col_w + 24
        scene.rounded_rect((rx, top, col_w, bottom - top), colors["tint"], radius=14)
        scene.text((rx + 22, top + 18, col_w - 44, 34), "课后延伸", 22, colors["accent"], bold=True)
        scene.text((rx + 22, top + 62, col_w - 44, bottom - top - 80), lines(page.tasks), 24, colors["ink"], minimum=15)
    else:
        scene.rounded_rect((LEFT, top, BODY_WIDTH, bottom - top), colors["surface"], colors["tint"], weight=1.5, radius=14)
        scene.text((LEFT + 26, top + 22, BODY_WIDTH - 52, bottom - top - 44), lines(page.points + page.tasks), 27, colors["ink"], minimum=16)


COMPOSITIONS = {
    "concept": _concept,
    "visual": _visual,
    "timeline": _timeline,
    "cards": _cards,
    "compare": _compare,
    "steps": _steps,
    "experiment": _experiment,
    "example": _example,
    "practice": _practice,
    "summary": _summary,
}


def page_scene(template: dict, page: Slide, *, footer=True) -> Scene:
    if page.illustration is not None:
        return illustration_scene(page.illustration.model_copy(update={"title": page.title}), on_slide=True)
    colors = _palette(template)
    scene = Scene(colors["paper"])
    # 顶部紧凑教学环节标签 + 大标题 + 装饰分割线
    scene.rounded_rect((LEFT, 36, 92, 32), colors["tint"], radius=16)
    scene.text((LEFT, 41, 92, 24), page.role, 17, colors["accent"], bold=True, center=True)
    if page.subtitle and page.subtitle.strip():
        scene.text((LEFT + 108, 42, BODY_WIDTH - 108, 26), page.subtitle.strip(), 17, colors["sub"], minimum=13)
    scene.text((LEFT, 78, BODY_WIDTH, 78), page.title, 44, colors["ink"], bold=True, minimum=22)
    scene.rounded_rect((LEFT, 164, 72, 4), colors["accent"], radius=2)
    scene.line((LEFT + 82, 166), (RIGHT, 166), colors["tint"], 1.5)

    layout_key = page_layout(page)
    COMPOSITIONS.get(layout_key, _concept)(scene, page, colors)
    if footer:
        _footer_bar(scene, page, colors)
    elif page.interaction:
        scene.text((LEFT, 638, BODY_WIDTH, 40), page.interaction, 18, colors["sub"], minimum=14)
    return scene


def add_scene(presentation, scene: Scene):
    blank = next(
        (item for item in presentation.slide_layouts if item.name.lower() in {"blank", "空白"}),
        presentation.slide_layouts[-1],
    )
    slide = presentation.slides.add_slide(blank)
    draw_pptx(slide, scene)
    return slide


def export_slides(buffer, title: str, template_id: str, pages: list[Slide], grade: str = "", *, legacy_cover=None):
    template = get_template(template_id)
    presentation = Presentation()
    presentation.slide_width, presentation.slide_height = pptx_size(WIDTH), pptx_size(HEIGHT)
    presentation.core_properties.title = (title or "教学课件")[:255]

    has_cover = bool(pages and pages[0].layout == "cover" and pages[0].svg.strip())
    add_cover = not has_cover if legacy_cover is None else legacy_cover
    if add_cover:
        cover_asset = next((p.imageAsset for p in pages if p.imageAsset), "")
        add_scene(presentation, cover_scene(template, title, grade, cover_asset=cover_asset))

    for index, page in enumerate(pages, start=2 if add_cover else 1):
        try:
            if page.svg.strip():
                compile_svg_to_slide(presentation, page.svg, page.notes)
                continue
            scene = cover_scene(template, page.title, grade, cover_asset=page.imageAsset) if page.layout == "cover" else page_scene(template, page)
            slide = add_scene(presentation, scene)
        except ValueError as exc:
            raise SlideSpaceError(f"第 {index} 页 · {exc}") from exc
        if page.notes:
            slide.notes_slide.notes_text_frame.text = page.notes
    presentation.save(buffer)


@dataclass
class FallbackScene(Scene):
    paths: dict[int, list[ET.Element]] = field(default_factory=dict)


def _theme_motif(scene, colors, motif, *, cover=False):
    tint, accent, second, line = (colors[key] for key in ("tint", "accent", "accent2", "line"))
    x, y, w, h = (708, 105, 470, 480) if cover else (1138, 33, 70, 105)
    if motif in {"swiss", "blueprint", "newsroom", "circuit"}:
        for column in range(5):
            gx = x + column * w / 4
            scene.line((gx, y), (gx, y + h), line)
            scene.line((gx, y), (gx, y + 6), accent, 2)
        for row in range(4):
            gy = y + row * h / 3
            scene.line((x, gy), (x + w, gy), line)
        if motif == "blueprint":
            _curve(scene, f"M{x} {y+h*.6} l{w*.5} {-h*.27} l{w*.5} {h*.27} l{-w*.5} {h*.27} Z",
                   accent, fill=tint)
        elif motif == "circuit":
            _curve(scene, f"M{x} {y+h*.8} h{w*.35} v{-h*.45} h{w*.65}", accent, weight=4)
            scene.ellipse((x + w*.35 - 7, y + h*.35 - 7, 14, 14), second)
        elif motif == "newsroom":
            for index, length in enumerate((.73, .44, .62)):
                scene.rectangle((x, y + h*(.24 + .22*index), w*length, h*.1), accent if index == 0 else second)
        else:
            scene.rectangle((x + w*.18, y + h*.33, w*.72, h*.26), accent)
    elif motif in {"chalk", "notebook", "sketch"}:
        scene.ellipse((x + w*.21, y + h*.2, w*.53, h*.6), tint)
        for index in range(3):
            start = y + h*(.25 + index*.21)
            _curve(scene, f"M{x} {start} Q{x+w*.38} {start-h*.12} {x+w*.67} {start+h*.08} "
                          f"Q{x+w*.83} {start+h*.14} {x+w} {start-h*.03}", accent if index == 1 else second,
                   weight=3 if cover else 1.5)
        if motif == "chalk":
            _curve(scene, f"M{x+w*.97} {y+h*.13} Q{x+w*.81} {y+h*.03} {x+w*.04} {y+h*.08} "
                          f"L{x+w*.015} {y+h*.9} Q{x+w*.42} {y+h*.95} {x+w*.98} {y+h*.91}",
                   line, weight=3)
            scene.line((x+w*.04, y+h*.95), (x+w*.59, y+h*.96), line, 2)
        elif motif == "notebook":
            _curve(scene, f"M{x+w*.2} {y+h*.13} H{x+w*.09} L{x+w*.07} {y+h*.87} H{x+w*.2}", accent, weight=3)
        else:
            for ratio in (.19, .53, .85):
                scene.ellipse((x+w*ratio, y+h*.84, w*.065, w*.065), second, opacity=.7)
    elif motif in {"ink", "cutout", "cinema", "photograph", "poster"}:
        if not cover:
            return
        if motif in {"cinema", "photograph", "poster"}:
            scene.rectangle((x, y, w, h), colors["dark"] if motif == "cinema" else tint)
        scene.ellipse((x + w*.47, y + h*.1, w*.4, h*.4), accent, opacity=.7)
        for index, fill in enumerate((second, colors["dark"] if motif == "ink" else accent)):
            high = y + h*(.5 + index*.23)
            horizon = (f"L{x+w*.24} {high-h*.22} L{x+w*.49} {high-h*.04} L{x+w*.78} {high-h*.23} L{x+w} {high}"
                       if motif == "cutout" else f"Q{x+w*.25} {high-h*.32} {x+w*.53} {high-h*.08} "
                       f"Q{x+w*.77} {high-h*.24} {x+w} {high}")
            _curve(scene, f"M{x} {high} {horizon} V{y+h} H{x} Z",
                   "", fill=fill, opacity=.33 if motif in {"ink", "photograph"} else .65)
        if motif == "ink":
            scene.rectangle((x + w*.8, y + h*.75, w*.16, min(h*.2, w*.16)), accent)
        elif motif == "photograph":
            scene.rectangle((x+w*.09, y+h*.08, w*.82, h*.8), "", line)
            scene.line((x+w*.09, y+h*.92), (x+w*.47, y+h*.92), accent, 3)
        elif motif == "cinema":
            scene.line((x+w*.08, y+h*.82), (x+w*.92, y+h*.82), tint, 1.5)
        elif motif == "poster":
            for ratio in (.14, .37, .66, .87):
                scene.line((x+w*.07, y+h*ratio), (x+w*.38, y+h*.43), line, 2)
    elif motif in {"organic", "pills", "glass"}:
        scene.ellipse((x, y, w*.74, h*.86), tint)
        scene.ellipse((x + w*.28, y + h*.23, w*.7, h*.72), second, opacity=.25)
        scene.rounded_rect((x + w*.12, y + h*.31, w*.83, h*.38), tint, accent, radius=min(36, w*.3), opacity=.7)
        if motif == "organic":
            _curve(scene, f"M{x} {y+h*.8} Q{x+w*.4} {y+h*.18} {x+w} {y+h*.44}", second)
        elif motif == "glass":
            scene.rounded_rect((x+w*.19, y+h*.39, w*.79, h*.39), tint, line, radius=min(34, w*.22), opacity=.36)
            scene.line((x+w*.27, y+h*.45), (x+w*.87, y+h*.45), accent)
        else:
            for index in range(3):
                scene.ellipse((x+w*(.27 + .19*index), y+h*.43, w*.12, w*.12), accent if index == 0 else second, opacity=.58)
    elif motif in {"blocks", "confetti"}:
        _curve(scene, f"M{x} {y+h*.27} L{x+w} {y} L{x+w*.85} {y+h*.81} L{x+w*.17} {y+h} Z", "", fill=tint)
        scene.ellipse((x + w*.51, y + h*.33, w*.34, h*.34), accent)
        _curve(scene, f"M{x} {y+h*.6} l{w*.17} {-h*.13} l{w*.14} {h*.19} l{w*.15} {-h*.11}",
               second, weight=5 if cover else 2)
    else:
        scene.rectangle((x, y, w, h), tint)
        for ratio in (.18, .61, .75):
            scene.line((x + w*ratio, y), (x + w*ratio, y+h), line)
        scene.line((x, y + h*.73), (x + w, y + h*.73), accent, 3)


def _curve(scene, path, stroke, *, fill="", weight=3, opacity=1):
    position = len(scene.artwork) + len(scene.elements)
    scene.paths.setdefault(position, []).append(ET.Element("path", d=path, attrib={
        "fill": f"#{fill}" if fill else "none", "stroke": f"#{stroke}" if stroke else "none",
        "stroke-width": str(weight), "opacity": str(opacity),
    }))


def _shape_svg(scene):
    return as_svg(scene, asset_refs=True, paths=scene.paths)


def _image_panels(scene, images, c, radius, top, bottom):
    if not images:
        return
    gap = 22
    columns = 2 if len(images) >= 4 else 1
    rows = (len(images) + columns - 1) // columns
    width, height = (440 - gap * (columns - 1)) / columns, (bottom - top - gap * (rows - 1)) / rows
    for index, image in enumerate(images):
        x, y = 768 + index % columns * (width + gap), top + index // columns * (height + gap)
        caption_height = 27 if image.caption else 0
        scene.image((x, y, width, height - caption_height), image.asset or image.slot,
                    radius=radius, fill=c["tint"], stroke=c["line"], ink=c["sub"])
        if image.caption:
            scene.text((x, y + height - 23, width, 24), image.caption, 15, c["sub"], minimum=11)


def _fallback_body(scene, page, c, width, top, bottom, radius, motif, compact):
    layout = page_layout(page)
    left = LEFT
    height = bottom - top
    points = [value for value in page.points + page.tasks if value.strip()]
    cards = _cards_from_page(page, target=1)
    if page.table:
        if points:
            lead_h = min(68, height * .22)
            scene.text((left, top, width, lead_h), " · ".join(points), 22, c["sub"], minimum=12)
            top += lead_h
        scene.table((left, top, width, bottom - top), [page.table.headers, *page.table.rows], c)
    elif layout == "mindmap" and cards and not compact:
        center_x = left + width*.5
        node_width = width*.265
        center_width = width*.28
        mid_y = top + height*.5
        scene.rounded_rect((center_x-center_width/2, mid_y-48, center_width, 96), c["tint"], c["accent"], radius=radius)
        scene.text((center_x-center_width/2+10, mid_y-41, center_width-20, 82), page.focus or page.title,
                   27, c["ink"], bold=True, minimum=13, center=True, middle=True)
        for index, card in enumerate(cards):
            on_left = index % 2 == 0
            x = left if on_left else left + width - node_width
            y = top + (height - 86) * (0.13 if index < 2 else 0.86)
            scene.rounded_rect((x, y, node_width, 86), c["surface"], c["line"], radius=radius)
            label = card.body if card.heading.startswith("要点 ") else " · ".join(filter(None, (card.heading, card.body)))
            scene.text((x+10, y+7, node_width-20, 72), label, 21, c["ink"], minimum=12, center=True, middle=True)
            start = center_x + (-1 if on_left else 1)*center_width/2
            end = x + node_width if on_left else x
            turn = (start + end) / 2
            _curve(scene, f"M{start} {mid_y} C{turn} {mid_y} {turn} {y+43} {end} {y+43}", c["accent2"])
    elif layout == "timeline" and cards and not compact:
        column = width / len(cards)
        centers = [left + (i+.5)*column for i in range(len(cards))]
        baseline = top + height*.47
        curved = motif in {"chalk", "sketch", "organic", "ink", "notebook"}
        axes = [baseline + 13 * (-1)**index if curved else baseline for index in range(len(cards))]
        if len(centers) > 1:
            if curved:
                segments = []
                for start, end, first_y, last_y in zip(centers, centers[1:], axes, axes[1:]):
                    middle = (start + end) / 2
                    segments.append(f"C{middle} {first_y} {middle} {last_y} {end} {last_y}")
                _curve(scene, f"M{centers[0]} {axes[0]} " + " ".join(segments), c["accent2"])
            else:
                scene.line((centers[0], baseline), (centers[-1], baseline), c["accent2"], 3)
        for index, (center, axis, card) in enumerate(zip(centers, axes, cards)):
            stem = -29 if index % 2 == 0 else 29
            scene.line((center, axis), (center, baseline+stem), c["accent2"], 2)
            scene.ellipse((center-10, axis-10, 20, 20), c["accent"])
            x, y = center-column/2+8, baseline-112 if index % 2 == 0 else baseline+39
            scene.text((x, y, column-16, 72), card.heading, 25, c["ink"], bold=True, center=True, minimum=13, middle=True)
            body_y = top+10 if index % 2 == 0 else y+78
            body_h = max(36, y-body_y-6 if index % 2 == 0 else bottom-body_y)
            scene.text((x, body_y, column-16, body_h), card.body, 19, c["sub"], center=True, minimum=11)
    elif layout == "compare" and (page.tasks or len(cards) > 1):
        gap = 20
        column = (width-gap)/2
        headings = (page.labels + ["观察一", "观察二"])[:2]
        sides = (page.points, page.tasks) if page.tasks else (points[::2], points[1::2])
        for index, (heading, side) in enumerate(zip(headings, sides)):
            x = left + index*(column+gap)
            scene.rounded_rect((x, top, column, height), c["tint"] if index == 0 else c["surface"], c["line"], radius=radius)
            scene.rectangle((x+18, top+18, 34, 4), c["accent"] if index == 0 else c["accent2"])
            scene.text((x+18, top+34, column-36, 54), heading, 30, c["ink"], bold=True)
            scene.text((x+18, top+100, column-36, height-114), lines(side), 25, c["ink"], minimum=12)
    elif layout == "infographic" and cards and not compact:
        lead, *details = cards
        lead_width = width*.39
        scene.rounded_rect((left, top, lead_width, height), c["tint"], c["line"], radius=radius)
        scene.text((left+18, top+14, lead_width-36, height-28), lead.body or lead.heading, 40, c["ink"],
                   bold=True, minimum=17, middle=True)
        if details:
            x = left + lead_width + 28
            row = height / len(details)
            for index, card in enumerate(details):
                y = top + index*row
                scene.ellipse((x, y+14, 12, 12), c["accent"])
                scene.line((x+24, y+20), (left+width, y+20), c["line"])
                scene.text((x+24, y+31, width-lead_width-65, row-38), card.body or card.heading, 27,
                           c["ink"], minimum=13)
    elif layout in {"cards", "summary"} and len(cards) > 1 and not compact:
        gap = 16
        column = (width-gap*(len(cards)-1))/len(cards)
        for index, card in enumerate(cards):
            x = left + index*(column+gap)
            y = top + 20*(index % 2)
            scene.rounded_rect((x, y, column, bottom-y), c["tint"] if index % 2 == 0 else c["surface"], c["line"], radius=radius)
            scene.rectangle((x+14, y+18, 34, 4), c["accent"] if index % 2 == 0 else c["accent2"])
            scene.text((x+14, y+36, column-28, 91), card.heading, 27, c["ink"], bold=True, minimum=13)
            scene.text((x+14, y+136, column-28, bottom-y-146), card.body, 21, c["sub"], minimum=11)
    else:
        entries = points or [" · ".join(filter(None, (card.heading, card.body))) for card in cards]
        if not entries:
            return
        if layout == "visual" and width > 900:
            lead_width = width*.42
            scene.rectangle((left, top, 4, height), c["accent"])
            scene.text((left+22, top+10, lead_width-44, height-22), entries[0], 38, c["ink"], bold=True, minimum=17, middle=True)
            entries = entries[1:]
            left += lead_width
            width -= lead_width
        row = min(115, height / max(1, len(entries)))
        for index, detail in enumerate(entries):
            y = top + index*row
            scene.line((left, y), (left+width, y), c["line"])
            marker = str(index+1) if layout in {"steps", "example", "experiment"} else "·"
            scene.text((left+4, y+3, 34, row-5), marker, 21, c["accent"], bold=True, middle=True)
            scene.text((left+46, y+3, width-54, row-6), detail, 26, c["ink"], minimum=11, middle=True)


def fallback_svg(template: dict, page: Slide, grade: str = "", *, compact=False) -> str:
    c = _palette(template)
    scene = FallbackScene(c["paper"])
    motif = template["styleGuide"]["motif"]
    radius = 0 if motif in {"swiss", "blueprint", "newsroom", "editorial", "photograph", "poster"} else 20
    font = "SimSun" if motif in {"editorial", "ink", "notebook", "poster"} else "Microsoft YaHei"
    images = [image for image in page.images if image.asset or image.slot][:5]
    if not images and page.imageAsset:
        images = [SlideImageSlot(slot="LEGACY", asset=page.imageAsset, caption=page.imageCaption)]

    if page.layout == "cover":
        _theme_motif(scene, c, motif, cover=not images)
        cover = template["cover"]
        title_y = {"split": 218, "frame": 169, "band": 238, "open": 190}[cover]
        if cover == "frame":
            scene.rectangle((42, 47, 1196, 626), "", c["line"], weight=2)
        elif cover == "band":
            scene.rectangle((LEFT, title_y-9, 112, 6), c["accent"])
        elif cover == "split":
            scene.line((664, 110), (664, 590), c["accent"], 2)
        scene.text((LEFT, 118, 590, 40), grade or page.subtitle or template["category"], 25, c["accent"], bold=True)
        scene.text((LEFT, title_y, 580, 228), page.title, 69, c["ink"], bold=True, minimum=23, font=font, middle=True)
        if page.focus:
            scene.text((LEFT, title_y+245, 595, 104), page.focus, 26, c["sub"], minimum=15)
        _image_panels(scene, images, c, radius, 110, 617)
        return _shape_svg(scene)

    _theme_motif(scene, c, motif)
    width = 650 if images else BODY_WIDTH
    if page.role:
        scene.text((LEFT, 42, width, 26), page.role, 18, c["accent"], bold=True)
    if page.subtitle:
        scene.text((LEFT+100, 42, min(width-100, 900), 28), page.subtitle, 17, c["sub"], minimum=12)
    scene.text((LEFT, 76, 1034, 78), page.title, 49, c["ink"], bold=True, minimum=20, font=font)
    scene.line((LEFT, 163), (RIGHT, 163), c["line"], 2)
    top = 195
    bottom = 614 if page.interaction else 648 if page.source else 660
    if page.focus and (page.layout != "mindmap" or compact or not (page.points or page.cards or page.tasks)):
        scene.line((LEFT, top+4), (LEFT, top+59), c["accent"], 4)
        scene.text((LEFT+16, top, width-16, 64), page.focus, 28, c["accent"], bold=True, minimum=13)
        top += 80
    _image_panels(scene, images, c, radius, 194, bottom)
    _fallback_body(scene, page, c, width, top, bottom, radius, motif, compact)
    if page.interaction:
        scene.line((LEFT, 632), (LEFT+44, 632), c["accent2"], 2)
        scene.text((LEFT, 640, BODY_WIDTH, 39 if page.source else 60), page.interaction, 20, c["ink"], minimum=12)
    if page.source:
        scene.text((LEFT, 686 if page.interaction else 666, BODY_WIDTH, 23), f"参考 · {page.source}",
                   14, c["sub"], minimum=11)
    return _shape_svg(scene)


def retheme_fallback_svg(template: dict, svg: str) -> str:
    # 模型重绘失败时保留 SVG 内已经手动修改过的字和坐标，按最近的旧色板重配颜色。
    root = ET.fromstring(sanitize_svg(svg))
    paints = ("fill", "stroke", "stop-color")

    def hex_color(paint):
        paint = paint.removeprefix("#").upper()
        return "".join(char * 2 for char in paint) if len(paint) == 3 else paint

    used = {hex_color(value) for node in root.iter() for key in paints
            if (value := node.get(key, "")).startswith("#")}
    previous = max(TEMPLATES, key=lambda candidate: len(used & set(candidate["colors"].values())))
    colors = template["colors"]
    replacements = {value: colors[key] for key, value in previous["colors"].items()}
    root.set("fill", f"#{colors['ink']}")
    for node in root.iter():
        for key in paints:
            value = node.get(key)
            if not value or value.startswith("url(") or value in {"none", "inherit"}:
                continue
            target = replacements.get(hex_color(value))
            if target is None and node.tag in (f"{{{SVG_NS}}}text", f"{{{SVG_NS}}}tspan") and key == "fill":
                target = colors["ink"]
            if target:
                node.set(key, f"#{target}")
    for node in root.findall(f"{{{SVG_NS}}}rect"):
        if (node.get("width") in ("1280", "1280.0") and node.get("height") in ("720", "720.0")
                and not node.get("fill", "").startswith("url(")):
            node.set("fill", f"#{colors['paper']}")
            break
    return sanitize_svg(ET.tostring(root, encoding="unicode"))


# 每套样张使用同一课堂情境贯穿三页。
PREVIEW_LESSONS = {
    "editorial-warm": ("一封家书", "从称呼、语气和落款读人物选择", "visual", "timeline", ("写信缘起", "语气转折", "落款含义")),
    "documentary-dark": ("远洋航行", "观察光线、水面与船身的关系", "compare", "timeline", ("沿岸辨位", "远海定向", "记录航迹")),
    "chalk-studio": ("谁导热更快？", "控制变量，比较器材两端的变化", "experiment", "mindmap", ("金属尺", "木棒", "玻璃棒")),
    "swiss-academic": ("三个月的降水", "在同一尺度下比较降水变化", "compare", "bars", ("六月", "七月", "八月")),
    "lessoncraft-fresh": ("植物如何生长", "根据观察区分条件与结果", "cards", "mindmap", ("光照", "水分", "温度")),
    "stem-blueprint": ("搭一座纸桥", "桥面怎样把重量分到两端？", "experiment", "timeline", ("固定跨度", "逐次加码", "记录形变")),
    "oriental-ink": ("江雪", "从远景到近景，读柳宗元的笔墨", "visual", "timeline", ("千山", "万径", "孤舟")),
    "vibrant-workshop": ("复盘你的解法", "小组用一张图讲清楚一道题", "cards", "timeline", ("找线索", "说依据", "画关系")),
    "ink-notes": ("还原一段史料", "给人物写一张带证据的档案卡", "visual", "timeline", ("人物来历", "关键选择", "后续影响")),
    "photo-editorial": ("河流留下的形状", "沿着一条河观察三种地貌", "visual", "mindmap", ("上游切蚀", "中游输运", "下游堆积")),
    "data-journalism": ("校园用水调查", "沿着数据追问：谁用得最多？", "compare", "bars", ("教学楼", "食堂", "运动区")),
    "paper-cut": ("一张纸的立体森林", "用剪影和叠层呈现远近", "cards", "timeline", ("裁轮廓", "叠前中景", "留出空隙")),
    "memphis": ("设计你的游戏规则", "用一轮试玩检验规则是否清楚", "cards", "timeline", ("写规则", "试玩", "现场修订")),
    "sketch-notes": ("给长文画路线", "用问题链找出段落之间的连接", "visual", "mindmap", ("提出问题", "找线索", "连成一句")),
    "vintage-poster": ("街巷记忆展", "挑一件老物件，讲清一段地方故事", "visual", "timeline", ("采访记录", "物件定年", "策展陈列")),
    "glassmorphism": ("屋顶花园项目", "围绕进度、成本和成活率汇报", "cards", "bars", ("已栽种", "已生根", "待补种")),
    "dark-tech": ("传感器如何看见光", "沿着信号链定位输入、处理和输出", "compare", "mindmap", ("感知光强", "转换信号", "触发动作")),
    "soft-rounded": ("小数是怎样来的", "从一整块认识十分之一", "cards", "mindmap", ("平均分", "取一份", "写成 0.1")),
}

PREVIEW_EXAMPLES = {
    "editorial-warm": ("称呼变化提示写信人的身份", "从转折句读出写信时的处境", "落款让读者定位写信时间"),
    "documentary-dark": ("贴岸航线可以沿地标校准", "离岸后改用星体或仪器定向", "对照日志重建船只的位置"),
    "chalk-studio": ("在每根材料一端滴上等量蜡", "同距离加热并观察蜡滴", "以蜡先后熔化的顺序作比较"),
    "swiss-academic": ("六月的模拟记录为 32 毫米", "七月和八月的记录逐月下降", "比较三个月时保持尺度一致"),
    "lessoncraft-fresh": ("同种幼苗放在不同光照处", "每次浇水前先观察土壤", "记录不同温度下的长势"),
    "stem-blueprint": ("每座桥的支点间距相同", "把砝码放在桥面中央", "记录纸面开始弯曲时的载荷"),
    "oriental-ink": ("远景写山和鸟，反衬空旷", "落笔到小路，强调人迹罕至", "镜头收向孤舟与独钓之人"),
    "vibrant-workshop": ("圈出已知量和未知量", "向同伴解释每一步的依据", "选一个关系用箭头表示"),
    "ink-notes": ("从档案找到人物的时间与地点", "把当时的选择与可见证据连起来", "把事件影响放回其发生年代"),
    "photo-editorial": ("观察上游裸露岩壁和河道坡度", "在弯道两岸寻找不同的地貌", "从细沙堆积推测水流变化"),
    "data-journalism": ("在相同时间段记录各区用水", "区分固定用水和活动高峰", "核对异常记录后再比较"),
    "paper-cut": ("先在纸上勾出远山与树冠的剪影", "前景纸片叠在中景的边缘", "让留白形成林间小径"),
    "memphis": ("把胜利条件写成一条短句", "每组试玩一轮，记录争议", "解决冲突，再说明规则改动"),
    "sketch-notes": ("圈出作者提出的第一个问题", "用箭头标出各段的回答", "合上书，用一句话复述"),
    "vintage-poster": ("询问物件来自哪条街巷", "用照片和访谈互相印证", "把物件和一句证词摆在一起"),
    "glassmorphism": ("记录已种下的幼苗总数", "复查根系与叶片生长状态", "把未成活区域列入下次维护"),
    "dark-tech": ("改变光照并测量传感器电信号", "将连续信号转成可比较的数值", "达到设定阈值时触发提示"),
    "soft-rounded": ("把方片平均分成十小格", "取一格并比较它与整块的大小", "读作十分之一，写作 0.1"),
}

PREVIEW_DATA = {
    "swiss-academic": ("降水量的月度变化", "毫米", (32, 25, 18)),
    "data-journalism": ("三个区域的用水量", "立方米", (25, 32, 18)),
    "glassmorphism": ("幼苗种植统计", "株", (36, 28, 8)),
}


def _bars_preview(template, labels):
    title, unit, values = PREVIEW_DATA[template["id"]]
    c = _palette(template)
    scene = FallbackScene(c["paper"])
    _theme_motif(scene, c, template["styleGuide"]["motif"])
    scene.text((LEFT, 76, 1034, 84), title, 50, c["ink"], bold=True)
    scene.text((LEFT, 202, 210, 48), f"示例数据 · {unit}", 20, c["sub"])
    scale = 18
    for tick in range(0, 41, 10):
        x = 318 + tick*scale
        scene.line((x, 246), (x, 567), c["line"])
        scene.text((x-24, 578, 48, 35), str(tick), 18, c["sub"], center=True)
    for index, (label, value) in enumerate(zip(labels, values)):
        y = 264 + index*102
        scene.text((LEFT, y+5, 219, 48), label, 27, c["ink"], bold=True)
        scene.rectangle((318, y, value*scale, 50), c["accent"] if index == 0 else c["accent2"])
        scene.text((330+value*scale, y+3, 92, 42), str(value), 27, c["ink"], bold=True)
    return _shape_svg(scene)


def template_previews(template: dict) -> list[str]:
    key = template["id"]
    title, focus, content_layout, diagram_layout, labels = PREVIEW_LESSONS[key]
    example = PREVIEW_EXAMPLES[key]
    cover = fallback_svg(template, Slide(title=title, focus=focus, layout="cover"))
    cards = [SlideCard(heading=label, body=body) for label, body in zip(labels, example)]
    content = fallback_svg(template, Slide(
        title=focus, role="讲解", layout=content_layout, cards=cards, labels=list(labels[:2]),
        points=list(example[:2]) if content_layout != "compare" else [example[0]],
        tasks=[example[1], example[2]] if content_layout == "compare" else [],
        table=SlideTable(headers=["观察项目", "记录", "比较"], rows=[
            [labels[0], "初次观察", "保持条件"], [labels[1], "再次观察", "记录变化"],
        ]) if content_layout == "experiment" else None,
    ))
    diagram = (_bars_preview(template, labels) if diagram_layout == "bars" else
               fallback_svg(template, Slide(title="把发现连起来", role="小结", layout=diagram_layout,
                                           focus=title, cards=[SlideCard(heading=label) for label in labels])))
    return [cover, content, diagram]
