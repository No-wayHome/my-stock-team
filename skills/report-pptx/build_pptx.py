"""report-pptx — reports/{종목명}.md 를 읽어 디자인된 PPTX 리포트로 변환합니다.

사용법:
    python .claude/skills/report-pptx/build_pptx.py "reports/삼성전자.md"
출력:
    같은 경로의 .pptx (reports/삼성전자.pptx)

입력 .md 형식(섹션 제목은 키워드로 인식 — 정확히 일치할 필요 없음):
    ---
    종목명: 삼성전자
    종목코드: 005930
    작성일: 2026-06-11
    ---
    ## 종목 개요        (개요)
    ## 재무 요약        (재무)  ← 마크다운 표 + (출처/기준일)
    ## 가격/추세        (가격·추세·차트)  ← 표 또는 ```chart 블록
    ## 뉴스·심리        (뉴스·심리·센티)
    ## 리스크           (리스크·위험)
    ## 종합             (종합·결론)  ← 한 줄 종합

차트 블록 예:
    ```chart
    제목: 최근 6개월 종가
    2026-03-10, 187900
    2026-04-01, 200000
    ```
"""
from __future__ import annotations

import datetime as _dt
import re
import sys
from pathlib import Path

from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.dml.color import RGBColor
from pptx.enum.chart import XL_CHART_TYPE, XL_LEGEND_POSITION
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.oxml.ns import qn
from pptx.util import Emu, Inches, Pt

# ─── 디자인 상수 ────────────────────────────────────────────────
KB_YELLOW = RGBColor(0xFF, 0xBC, 0x00)   # 포인트색
INK = RGBColor(0x33, 0x33, 0x33)         # 본문 그레이
MUTED = RGBColor(0x88, 0x88, 0x88)       # 보조 텍스트
WHITE = RGBColor(0xFF, 0xFF, 0xFF)
ROW_ALT = RGBColor(0xF5, 0xF3, 0xEC)     # 표 교차행(연한 톤)
HEADER_INK = RGBColor(0x22, 0x22, 0x22)
FONT = "맑은 고딕"                        # 한글 폰트 고정(글자 깨짐 방지)

SLIDE_W = Inches(13.333)
SLIDE_H = Inches(7.5)
CONTENT_LEFT = Inches(0.7)
CONTENT_TOP = Inches(1.55)
CONTENT_W = Inches(13.333 - 1.4)
CONTENT_BOTTOM = Inches(6.75)            # 푸터 위 한계선
ROW_H = Inches(0.42)

DISCLAIMER = "학습용 분석 자료 · 투자 권유가 아니며 최종 판단은 독자에게 있습니다."
BANNED = ["목표가", "매수의견", "매도의견", "매수 의견", "매도 의견",
          "사야 합니다", "팔아야 합니다", "비중확대", "비중축소"]


# ─── 폰트 적용(한글 ea/cs 까지 강제) ────────────────────────────
def set_font(run, size=None, bold=False, color=INK, name=FONT):
    run.font.name = name
    if size is not None:
        run.font.size = Pt(size)
    run.font.bold = bold
    if color is not None:
        run.font.color.rgb = color
    rPr = run._r.get_or_add_rPr()
    latin = rPr.find(qn("a:latin"))
    if latin is None:
        latin = rPr.makeelement(qn("a:latin"), {})
        rPr.append(latin)
    latin.set("typeface", name)
    # latin 뒤에 ea, cs 순으로 삽입(스키마 순서 준수) — 한글 폴백 방지
    for tag in ("a:cs", "a:ea"):          # addnext 라 역순 삽입
        old = rPr.find(qn(tag))
        if old is not None:
            rPr.remove(old)
        el = rPr.makeelement(qn(tag), {})
        el.set("typeface", name)
        latin.addnext(el)


def clean(text: str) -> str:
    """마크다운 강조/리스트 마커 제거."""
    text = re.sub(r"\*\*(.+?)\*\*", r"\1", text)
    text = re.sub(r"\*(.+?)\*", r"\1", text)
    text = text.replace("`", "")
    return text.strip()


# ─── 입력 파싱 ──────────────────────────────────────────────────
def parse_report(md: str):
    meta = {}
    body = md
    m = re.match(r"^---\s*\n(.*?)\n---\s*\n", md, re.DOTALL)
    if m:
        for line in m.group(1).splitlines():
            if ":" in line:
                k, v = line.split(":", 1)
                meta[k.strip()] = v.strip()
        body = md[m.end():]

    sections = {}
    cur_key = None
    buf: list[str] = []

    def flush():
        if cur_key is not None:
            sections.setdefault(cur_key, []).extend(buf)

    for line in body.splitlines():
        h = re.match(r"^#{1,3}\s+(.*)$", line)
        if h:
            flush()
            buf = []
            cur_key = _section_key(h.group(1))
        else:
            buf.append(line)
    flush()
    return meta, sections


def _section_key(title: str) -> str:
    t = clean(title)
    if "개요" in t:
        return "overview"
    if "재무" in t:
        return "financials"
    if any(w in t for w in ("가격", "추세", "차트")):
        return "price"
    if any(w in t for w in ("뉴스", "심리", "센티")):
        return "news"
    if any(w in t for w in ("리스크", "위험")):
        return "risk"
    if any(w in t for w in ("종합", "결론")):
        return "summary"
    return "_" + t


def parse_blocks(lines: list[str]):
    """섹션 본문을 (kind, payload) 블록 리스트로 분해. 순서 보존."""
    blocks = []
    i, n = 0, len(lines)
    while i < n:
        line = lines[i]
        # 차트 펜스
        if line.strip().startswith("```chart"):
            j = i + 1
            title, cats, vals = "", [], []
            while j < n and not lines[j].strip().startswith("```"):
                row = lines[j].strip()
                if row.startswith("제목:"):
                    title = row.split(":", 1)[1].strip()
                elif "," in row:
                    c, v = row.rsplit(",", 1)
                    try:
                        vals.append(float(v.strip().replace(",", "")))
                        cats.append(c.strip())
                    except ValueError:
                        pass
                j += 1
            if cats:
                blocks.append(("chart", (title, cats, vals)))
            i = j + 1
            continue
        # 표
        if line.lstrip().startswith("|"):
            rows = []
            while i < n and lines[i].lstrip().startswith("|"):
                cells = [clean(c) for c in lines[i].strip().strip("|").split("|")]
                if not re.match(r"^[\s:\-]+$", "".join(cells)):  # 구분선 제외
                    rows.append(cells)
                i += 1
            if rows:
                blocks.append(("table", rows))
            continue
        # 텍스트(불릿/문단) 누적
        if line.strip():
            text_lines = []
            while i < n and lines[i].strip() and not lines[i].lstrip().startswith("|") \
                    and not lines[i].strip().startswith("```"):
                text_lines.append(lines[i])
                i += 1
            blocks.append(("text", text_lines))
        else:
            i += 1
    return blocks


# ─── 슬라이드 그리기 ────────────────────────────────────────────
def add_slide(prs):
    return prs.slides.add_slide(prs.slide_layouts[6])  # blank


def add_textbox(slide, left, top, width, height):
    box = slide.shapes.add_textbox(left, top, width, height)
    tf = box.text_frame
    tf.word_wrap = True
    return box, tf


def header(slide, title, subtitle=None):
    # 좌측 KB 옐로우 악센트 바
    bar = slide.shapes.add_shape(1, Inches(0.0), Inches(0.0), Inches(0.18), SLIDE_H)
    bar.fill.solid()
    bar.fill.fore_color.rgb = KB_YELLOW
    bar.line.fill.background()
    bar.shadow.inherit = False
    # 제목
    _, tf = add_textbox(slide, CONTENT_LEFT, Inches(0.45), CONTENT_W, Inches(0.9))
    p = tf.paragraphs[0]
    r = p.add_run(); r.text = title
    set_font(r, size=26, bold=True, color=HEADER_INK)
    if subtitle:
        p2 = tf.add_paragraph()
        r2 = p2.add_run(); r2.text = subtitle
        set_font(r2, size=12, color=MUTED)
    # 제목 밑 옐로우 라인
    ln = slide.shapes.add_shape(1, CONTENT_LEFT, Inches(1.35), Inches(1.6), Pt(3))
    ln.fill.solid(); ln.fill.fore_color.rgb = KB_YELLOW
    ln.line.fill.background(); ln.shadow.inherit = False


def footer(slide):
    _, tf = add_textbox(slide, CONTENT_LEFT, Inches(7.02), CONTENT_W, Inches(0.35))
    r = tf.paragraphs[0].add_run(); r.text = DISCLAIMER
    set_font(r, size=9, color=MUTED)


def draw_table(slide, rows, top):
    """표 그리기. 슬라이드 밖으로 넘치면 행을 줄이고 생략 표기."""
    avail = CONTENT_BOTTOM - top
    max_rows = max(2, int(avail / ROW_H))
    omitted = 0
    if len(rows) > max_rows:
        omitted = len(rows) - (max_rows - 1)
        rows = rows[: max_rows - 1] + [["…", f"(이하 {omitted}행 생략)"] +
                                       [""] * (len(rows[0]) - 2)]
    n_rows, n_cols = len(rows), len(rows[0])
    height = Emu(int(ROW_H) * n_rows)
    gtable = slide.shapes.add_table(n_rows, n_cols, CONTENT_LEFT, top, CONTENT_W, height)
    table = gtable.table
    table.first_row = False
    table.horz_banding = False
    col_w = int(CONTENT_W / n_cols)
    for c in range(n_cols):
        table.columns[c].width = Emu(col_w)
    for r_idx, row in enumerate(rows):
        table.rows[r_idx].height = Emu(int(ROW_H))
        for c_idx in range(n_cols):
            val = row[c_idx] if c_idx < len(row) else ""
            cell = table.cell(r_idx, c_idx)
            cell.vertical_anchor = MSO_ANCHOR.MIDDLE
            cell.margin_top = Pt(2); cell.margin_bottom = Pt(2)
            cell.margin_left = Pt(6); cell.margin_right = Pt(6)
            cell.fill.solid()
            is_head = (r_idx == 0)
            cell.fill.fore_color.rgb = KB_YELLOW if is_head else (
                WHITE if r_idx % 2 else ROW_ALT)
            tf = cell.text_frame
            tf.word_wrap = True
            tf.clear()
            p = tf.paragraphs[0]
            p.alignment = PP_ALIGN.LEFT if c_idx == 0 else PP_ALIGN.RIGHT
            run = p.add_run(); run.text = val
            set_font(run, size=11, bold=is_head,
                     color=HEADER_INK if is_head else INK)
    return top + height + Inches(0.2)


def draw_text(slide, text_lines, top):
    avail = CONTENT_BOTTOM - top
    line_h = Inches(0.42)
    max_lines = max(1, int(avail / line_h))
    shown = text_lines[:max_lines]
    box, tf = add_textbox(slide, CONTENT_LEFT, top, CONTENT_W, avail)
    first = True
    for raw in shown:
        s = raw.strip()
        p = tf.paragraphs[0] if first else tf.add_paragraph()
        first = False
        p.space_after = Pt(6)
        is_bullet = s.startswith(("-", "*", "•"))
        sub_head = raw.lstrip().startswith("###")
        txt = clean(re.sub(r"^[\-\*•#\s]+", "", s)) if (is_bullet or sub_head) else clean(s)
        if is_bullet:
            r = p.add_run(); r.text = "•  "
            set_font(r, size=12, color=KB_YELLOW, bold=True)
        run = p.add_run(); run.text = txt
        set_font(run, size=12, bold=sub_head, color=INK)
    used = len(shown)
    if len(text_lines) > max_lines:
        p = tf.add_paragraph()
        r = p.add_run(); r.text = f"… (이하 {len(text_lines) - max_lines}항목 생략)"
        set_font(r, size=10, color=MUTED)
        used += 1
    return top + Emu(int(line_h) * used) + Inches(0.15)


def draw_chart(slide, payload, top):
    title, cats, vals = payload
    height = Inches(3.4)
    if top + height > CONTENT_BOTTOM:
        height = CONTENT_BOTTOM - top
    data = CategoryChartData()
    data.categories = cats
    data.add_series("종가", vals)
    gframe = slide.shapes.add_chart(
        XL_CHART_TYPE.LINE, CONTENT_LEFT, top, CONTENT_W, height, data)
    chart = gframe.chart
    chart.has_legend = False
    if title:
        chart.has_title = True
        chart.chart_title.text_frame.text = title
        for r in chart.chart_title.text_frame.paragraphs[0].runs:
            set_font(r, size=12, bold=True, color=HEADER_INK)
    else:
        chart.has_title = False
    try:
        ser = chart.series[0]
        ser.format.line.color.rgb = KB_YELLOW
        ser.format.line.width = Pt(2.5)
    except Exception:
        pass
    return top + height + Inches(0.2)


def render_section(slide, blocks):
    cursor = CONTENT_TOP
    if not blocks:
        _, tf = add_textbox(slide, CONTENT_LEFT, cursor, CONTENT_W, Inches(1))
        r = tf.paragraphs[0].add_run()
        r.text = "해당 섹션 내용이 입력 .md 에 없습니다."
        set_font(r, size=12, color=MUTED)
        return
    for kind, payload in blocks:
        if cursor >= CONTENT_BOTTOM:
            break
        if kind == "table":
            cursor = draw_table(slide, payload, cursor)
        elif kind == "chart":
            cursor = draw_chart(slide, payload, cursor)
        else:
            cursor = draw_text(slide, payload, cursor)


def cover_slide(prs, name, code, date):
    slide = add_slide(prs)
    # 배경 옐로우 띠
    band = slide.shapes.add_shape(1, Inches(0), Inches(2.6), SLIDE_W, Inches(0.12))
    band.fill.solid(); band.fill.fore_color.rgb = KB_YELLOW
    band.line.fill.background(); band.shadow.inherit = False
    _, tf = add_textbox(slide, Inches(0.9), Inches(2.9), Inches(11.5), Inches(2.0))
    r = tf.paragraphs[0].add_run()
    r.text = f"{name}" + (f" ({code})" if code else "")
    set_font(r, size=40, bold=True, color=HEADER_INK)
    p2 = tf.add_paragraph(); r2 = p2.add_run(); r2.text = "주식 리서치 리포트"
    set_font(r2, size=18, color=MUTED)
    p3 = tf.add_paragraph(); r3 = p3.add_run(); r3.text = f"작성일 {date}"
    set_font(r3, size=14, color=INK)
    footer(slide)
    return slide


def content_slide(prs, title, subtitle, blocks):
    slide = add_slide(prs)
    header(slide, title, subtitle)
    render_section(slide, blocks)
    footer(slide)
    return slide


def summary_slide(prs, blocks):
    slide = add_slide(prs)
    header(slide, "한 줄 종합")
    # 종합은 큰 글씨로 강조
    text_lines = []
    for kind, payload in blocks:
        if kind == "text":
            text_lines.extend(payload)
    body = " ".join(clean(re.sub(r"^[\-\*•#\s]+", "", l.strip()))
                    for l in text_lines if l.strip())
    box, tf = add_textbox(slide, CONTENT_LEFT, Inches(2.6), CONTENT_W, Inches(3.0))
    tf.word_wrap = True
    r = tf.paragraphs[0].add_run()
    r.text = body or "종합 내용이 입력 .md 에 없습니다."
    set_font(r, size=20, bold=True, color=HEADER_INK)
    footer(slide)
    return slide


# ─── 가드레일 점검(경고만, 차단 아님) ──────────────────────────
def guardrail_warnings(md: str):
    warns = []
    for term in BANNED:
        if term in md:
            warns.append(f"⚠ 단정·투자권유 의심 표현 발견: '{term}' — 검토 권장")
    if "financials" in md and "출처" not in md:
        pass
    return warns


def main():
    try:  # Windows 콘솔(cp949)에서 한글·기호 출력 깨짐 방지
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    if len(sys.argv) < 2:
        print("사용법: python build_pptx.py <reports/종목명.md>")
        sys.exit(1)
    in_path = Path(sys.argv[1])
    if not in_path.exists():
        print(f"입력 파일을 찾을 수 없습니다: {in_path}")
        sys.exit(1)
    md = in_path.read_text(encoding="utf-8")

    for w in guardrail_warnings(md):
        print(w)

    meta, sections = parse_report(md)
    name = meta.get("종목명") or in_path.stem
    code = meta.get("종목코드", "")
    date = meta.get("작성일") or _dt.date.today().isoformat()

    blk = {k: parse_blocks(v) for k, v in sections.items()}

    prs = Presentation()
    prs.slide_width = SLIDE_W
    prs.slide_height = SLIDE_H

    # 슬라이드 순서 고정
    cover_slide(prs, name, code, date)
    content_slide(prs, "종목 개요", name, blk.get("overview", []))
    content_slide(prs, "재무 요약", "최근 3개년 · 모든 수치 출처/기준일 표기",
                  blk.get("financials", []))
    content_slide(prs, "가격 / 추세", "거래소 시세 기준", blk.get("price", []))
    content_slide(prs, "뉴스 · 심리", None, blk.get("news", []))
    content_slide(prs, "리스크", "하방 위험 · 변동성", blk.get("risk", []))
    summary_slide(prs, blk.get("summary", []))

    out_path = in_path.with_suffix(".pptx")
    prs.save(out_path)
    print(f"✓ 생성 완료: {out_path}  (슬라이드 {len(prs.slides)}장)")


if __name__ == "__main__":
    main()
