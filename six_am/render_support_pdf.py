"""Typeset the saved v0.6 profile in the Chloe student support report format."""

import re
from io import BytesIO
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfgen import canvas
from reportlab.platypus import (HRFlowable, KeepTogether, PageBreak, Paragraph,
                                SimpleDocTemplate, Spacer, Table, TableStyle)

from growth_talk.report_pdf import FONT_NAME, _ensure_font
from .action_guidance import guidance_for
from .model import load_model
from .render_pdf import REPORT_TITLE

INK = colors.HexColor("#25282C")
MUTED = colors.HexColor("#515458")
GOLD = colors.HexColor("#78591F")
LINE = colors.HexColor("#D7D0C4")
PAPER = colors.HexColor("#F6F2E9")
CAUTION = colors.HexColor("#F7EDEF")
PLUM = colors.HexColor("#773D4A")
LEVEL_COLOR = {"关注": GOLD, "风险": PLUM, "阻塞": PLUM}
MARGIN = 48
WIDTH = A4[0] - 2 * MARGIN
LEVEL_STATE = {"关注": "Watch", "风险": "At-Risk", "阻塞": "Blocked"}
TALK_LABELS = {"confirm": "证实", "deny": "否定", "set": "调整状态"}


def _evidence(dim, record):
    lines = []
    for part in dim.get("parts", []):
        result = (record.get("parts") or {}).get(part["id"], {})
        level = result.get("level")
        node = (result.get("nodes") or {}).get(level) or {}
        if not node.get("ok"):
            continue
        label = part.get("name")
        for fact in node.get("facts") or []:
            value = fact.get("value")
            line = f"{fact.get('label')}：{'' if value is None else value}"
            details = [str(fact["raw"])] if fact.get("raw") is not None else []
            if fact.get("norm") is not None:
                details.append(f"常模 {fact['norm']}")
            if details:
                line += "（" + " / ".join(details) + "）"
            lines.append(f"{label} · {line}" if label else line)
    return list(dict.fromkeys(lines))


def _support_dimensions(item):
    reasons = item.get("why") or []
    return {match.group(0) for reason in reasons
            if (match := re.match(r"^A[1-5](?=\s|$)", reason))}


def _problem_types(definition, record):
    types = list(record.get("types") or [])
    for part in (record.get("parts") or {}).values():
        types.extend(part.get("types") or [])
    picked = {cause["id"] for cause in record.get("causes") or [] if cause.get("picked")}
    types.extend(cause["name"] for cause in (definition.get("blocked") or {}).get("causes", [])
                 if cause["id"] in picked)
    return list(dict.fromkeys(types))


class _ReportCanvas(canvas.Canvas):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._pages = []

    def showPage(self):
        self._pages.append(self.__dict__.copy())
        self._startPage()

    def save(self):
        total = len(self._pages)
        for number, page in enumerate(self._pages, 1):
            self.__dict__.update(page)
            right = A4[0] - MARGIN
            self.setStrokeColor(LINE)
            self.setLineWidth(0.6)
            self.line(MARGIN, 35, right, 35)
            self.setFillColor(MUTED)
            self.setFont(FONT_NAME, 7.5)
            self.drawString(MARGIN, 24, "APP·ARK · 内部工作资料")
            self.drawRightString(right, 24, f"{number:02d} / {total:02d}")
            super().showPage()
        super().save()


def build_support_pdf(profile, *, student, version):
    _ensure_font()
    model = load_model()
    dims = profile["dims"]
    definitions = {item["id"]: item for item in model["dims"]}
    order = [dim for dim in (profile.get("order") or definitions) if dim in definitions and dim in dims]
    priority = [dim for dim in order if dims[dim].get("level") in LEVEL_STATE]
    strengths = [dim for dim in order if dims[dim].get("level") == "稳固"]
    missing = [dim for dim in order if not dims[dim].get("level")]
    a6 = profile.get("a6") or {}
    ranked = a6.get("ranked") or []
    support_notes = {item["id"]: item["note"] for item in model["a6"]["items"] if item.get("note")}
    talks = (profile.get("inputs") or {}).get("talks") or {}
    student_name = student.get("name") or "学生"
    model_version = profile.get("model_version") or model["version"]

    def name(dim):
        return f"{dim} {definitions[dim]['name']}"

    def style(label, size, leading, color=INK, **kwargs):
        return ParagraphStyle(label, fontName=FONT_NAME, fontSize=size, leading=leading,
                              textColor=color, wordWrap="CJK", **kwargs)

    kicker = style("kicker", 9, 15, GOLD)
    title = style("title", 31, 35)
    student_style = style("student", 14, 20)
    meta = style("meta", 10, 16, MUTED)
    section = style("section", 17, 23)
    heading = style("heading", 11.5, 17)
    subheading = style("subheading", 10, 15, GOLD, spaceAfter=4)
    status = style("status", 9, 14)
    label = style("label", 8.3, 13, MUTED, alignment=TA_RIGHT)
    right_status = style("right status", 9, 14, alignment=TA_RIGHT)
    body = style("body", 10.5, 16.5)
    small = style("detail", 10, 15.5, MUTED)
    basis = style("source", 8.5, 13, MUTED)
    story = []

    def text(value, fmt=body):
        return Paragraph(escape(str(value)).replace("\n", "<br/>"), fmt)

    def level_label(value, suffix="", fmt=status):
        color = LEVEL_COLOR.get(value, MUTED)
        return marked(value, suffix, fmt, color)

    def marked(prefix, value, fmt=body, color=GOLD):
        return Paragraph(f'<font color="{color.hexval()}">{escape(prefix)}</font> ' +
                         escape(str(value)).replace("\n", "<br/>"), fmt)

    def row(cells, widths, *, padding=(0, 0), rules=(), keep=False):
        table = Table([cells], colWidths=widths, splitInRow=1)
        table.setStyle(TableStyle([
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("LEFTPADDING", (0, 0), (-1, -1), padding[0]),
            ("RIGHTPADDING", (0, 0), (-1, -1), padding[0]),
            ("TOPPADDING", (0, 0), (-1, -1), padding[1]),
            ("BOTTOMPADDING", (0, 0), (-1, -1), padding[1]),
            *rules,
        ]))
        table.keepWithNext = keep
        return table

    def header(left, right="", *, rule=INK):
        return row([left, right], [WIDTH * .76, WIDTH * .24], padding=(0, 5),
                   rules=[("LINEBELOW", (0, 0), (-1, -1), .8, rule)], keep=True)

    def panel(content, background=PAPER):
        return row([content], [WIDTH], padding=(15, 11),
                   rules=[("BACKGROUND", (0, 0), (0, 0), background)])

    def divider():
        return HRFlowable(width="100%", thickness=.5, color=LINE,
                          spaceBefore=10, spaceAfter=8)

    def support_names(dim):
        return "、".join(item["name"] for item in ranked if dim in _support_dimensions(item)
                        and item.get("fit_label") != "慎用" and item.get("name"))

    evidence = {dim: _evidence(definitions[dim], dims[dim]) for dim in order}
    types = {dim: _problem_types(definitions[dim], dims[dim]) for dim in order}
    identity = [student.get("grade"), f"档案 v{version}" if version else None,
                str(profile.get("generated_at") or "").replace("T", " ")]
    summary = ("优先支持" + name(priority[0]) + "。" if priority else
               "现有资料中暂无需要优先支持的维度。")
    if priority[1:]:
        summary += "其余支持顺序为" + " → ".join(name(dim) for dim in priority[1:]) + "。"
    if missing:
        summary += "资料不足的维度有" + "、".join(name(dim) for dim in missing) + "。"
    if priority:
        first = support_names(priority[0])
        if first:
            summary += "首个维度可从" + first.split("、")[0] + "着手。"

    story.extend([
        Spacer(1, 14), text("学生支持", kicker),
        Spacer(1, 5), text(REPORT_TITLE, title),
        Spacer(1, 8), text(student_name, student_style),
        Spacer(1, 1), text(" · ".join(str(item) for item in identity if item), meta),
        Spacer(1, 17), panel([text("整体判断", subheading), text(summary)]),
        Spacer(1, 16), header(text("需要支持的维度", section),
                             text("INITIAL FORMULATION", label), rule=LINE),
    ])
    for index, dim in enumerate(priority):
        description = "、".join(types[dim]) or (evidence[dim][0] if evidence[dim] else "结合现有资料逐步核对。")
        support = support_names(dim)
        detail = [text(description)]
        if types[dim] and evidence[dim]:
            detail.append(text(evidence[dim][0], small))
        if support:
            detail.append(text("可用支持：" + support, small))
        story.append(row(
            [[text(name(dim), heading),
              level_label(dims[dim]["level"], "· 核心" if index == 0 else "· 初步")],
             detail],
            [111, WIDTH - 111], padding=(1, 9),
            rules=[("LINEBELOW", (0, 0), (-1, -1), .5, LINE)],
        ))
    if not priority:
        story.append(text("当前档案暂无优先支持维度。", small))

    flags = profile.get("flags") or {}
    boundary = ["初步判读需结合后续会谈与实际表现复核。"]
    if flags.get("safety"):
        boundary.append("测评有需关注的信号，请核对原始资料与会谈。")
    if flags.get("answer_state"):
        boundary.append("有答题状态提示，需结合会谈复核。")
    if missing:
        boundary.append("资料不足的维度暂未判定。")

    strength_notes = [name(dim) + " · 稳固" for dim in strengths]
    if len(strength_notes) > 2:
        strength_notes = ["、".join(strength_notes[:2]), "、".join(strength_notes[2:])]
    story.extend([
        Spacer(1, 15),
        row([[text("可以依托的积极基础", heading),
              *[text(line, small) for line in strength_notes or ["当前档案暂无稳固维度记录。"]]],
             "", [text("判读边界", heading), *[text(line, small) for line in boundary]]],
            [(WIDTH - 12) / 2, 12, (WIDTH - 12) / 2], padding=(12, 10),
            rules=[("BACKGROUND", (0, 0), (0, 0), PAPER),
                   ("BACKGROUND", (2, 0), (2, 0), PAPER)]),
        Spacer(1, 10),
        text(f"资料依据：Y4 报告 #{profile.get('report_id') or '—'} · 6AM 模型 {model_version}。", basis),
        PageBreak(),
    ])

    linked = set()
    for index, dim in enumerate(priority + [dim for dim in order if dim not in priority and dim in talks]):
        if index and index % 2 == 0:
            story.append(PageBreak())
        record = dims[dim]
        level = record.get("level") or "资料不足"
        category = "· 核心支持" if index == 0 and dim in priority else ""
        evidence_lines = list(evidence[dim])
        talk = talks.get(dim) or {}
        if talk:
            details = (TALK_LABELS.get(talk.get("result")), talk.get("at"), talk.get("note"))
            desc = " · ".join(str(field) for field in details if field)
            if desc:
                evidence_lines.append("会谈记录：" + desc)
        explanation = "当前判读为" + level + "。"
        if types[dim]:
            explanation += "已记录的线索有" + "、".join(types[dim]) + "。"
        if record.get("set_by_talk") and record.get("model_level"):
            explanation += "会谈补充前的测评判读为" + record["model_level"] + "。"
        story.extend([
            header(marked(dim, definitions[dim]["name"], section),
                   level_label(level, category, right_status)),
            Spacer(1, 10),
            row([[text("判断依据", subheading), *[text(line, small) for line in evidence_lines
                                                  or ["档案尚无可展示的详细依据。"]]],
                 "", [text("问题解释", subheading), text(explanation, small)]],
                [(WIDTH - 26) / 2, 26, (WIDTH - 26) / 2]),
        ])
        eligible = [item for item in ranked if dim in _support_dimensions(item)]
        next_actions = guidance_for(dim, {"state": LEVEL_STATE[level]}, {})["next_actions"] if level in LEVEL_STATE else []
        positive = [item for item in eligible if item.get("fit_label") != "慎用"]
        for position, item in enumerate(positive):
            linked.add(item.get("id") or item.get("name"))
            first = position == 0
            role = "首选 A6" if first else "配合 A6"
            details = [text(item.get("name") or "", heading),
                       marked("为什么适合：", "；".join(item.get("why") or []), small)]
            if first and next_actions:
                details.append(marked("具体方法：", "；".join(next_actions), body))
            note = support_notes.get(item.get("id"))
            if note:
                details.append(marked("支持边界：", note, small, PLUM))
            story.extend([divider(), row(
                [text(role, kicker), details], [83, WIDTH - 83], padding=(0, 2))])
        if not positive and next_actions:
            story.extend([divider(), marked("具体方法：", "；".join(next_actions), body)])
        cautions = [item for item in eligible if item.get("fit_label") == "慎用"]
        if cautions:
            linked.update(item.get("id") or item.get("name") for item in cautions)
            story.extend([Spacer(1, 8), panel([
                marked("慎用与避免：", "；".join(f"{item.get('name')}（{'；'.join(item.get('why') or [])}）"
                                                  for item in cautions), small, PLUM),
            ], CAUTION)])
        story.append(Spacer(1, 18))

    story.extend([
        header(text("支持方式之间的关系", section), text("SUPPORT LOGIC", label)),
        Spacer(1, 7),
        text("按档案所列的维度顺序安排支持，结合学生的实际反应复核。", small),
    ])
    support_dims = [dim for dim in priority if support_names(dim)]
    for start in range(0, len(support_dims), 4):
        group = support_dims[start:start + 4]
        cells, widths = [], []
        for dim in group:
            cells.extend([[text(name(dim), subheading), text(support_names(dim), small)], ""])
            widths.extend([(WIDTH - 8 * (len(group) - 1)) / len(group), 8])
        story.extend([Spacer(1, 8),
                      row(cells[:-1], widths[:-1], padding=(8, 8),
                          rules=[("BACKGROUND", (i, 0), (i, 0), PAPER)
                                 for i in range(0, len(cells) - 1, 2)])])
    for item in ranked:
        if (item.get("id") or item.get("name")) in linked:
            continue
        rank = item.get("fit_label") or "可考虑"
        note = "；".join(item.get("why") or [])
        story.extend([Spacer(1, 5), marked(rank + " ·", f"{item.get('name')}：{note}", small)])
    avoid = a6.get("avoid") or []
    story.append(KeepTogether([Spacer(1, 8), panel([
        marked("共同边界：", "；".join(f"{item.get('name')}（{item.get('why') or '档案标记为避免'}）"
                                      for item in avoid)
               if avoid else "根据会谈反馈复核支持方式及其适用范围。", small, PLUM),
    ], CAUTION), Spacer(1, 8),
        text("本报告用于学习支持讨论。初步判读需结合会谈与实际表现复核。", basis)]))

    def stamp(pdf: canvas.Canvas, doc):
        width, height = A4
        pdf.saveState()
        pdf.setFont("Helvetica-Bold", 8)
        pdf.setFillColor(INK)
        pdf.drawString(MARGIN, height - 46, "6 A.M. · STUDENT SUPPORT")
        pdf.setFont(FONT_NAME, 7.5)
        pdf.setFillColor(MUTED)
        pdf.drawRightString(width - MARGIN, height - 46, "内部报告" if doc.page == 1 else "判断依据 · 支持建议")
        pdf.setStrokeColor(INK)
        pdf.setLineWidth(.9)
        pdf.line(MARGIN, height - 56, width - MARGIN, height - 56)
        pdf.restoreState()

    output = BytesIO()
    doc = SimpleDocTemplate(output, pagesize=A4, leftMargin=MARGIN - 6, rightMargin=MARGIN - 6,
                            topMargin=62, bottomMargin=45, title=f"{REPORT_TITLE} · {student_name}",
                            author="凭远教育", invariant=1)
    doc.build(story, onFirstPage=stamp, onLaterPages=stamp, canvasmaker=_ReportCanvas)
    return output.getvalue()
