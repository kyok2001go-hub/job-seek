#!/usr/bin/env python3
"""Inject tailored experiences into a Word (.docx) template and export PDF via Word COM."""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from copy import deepcopy
from pathlib import Path
from typing import Any

from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn

for _stream in (sys.stdout, sys.stderr):
    if _stream is not None and hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")

STUDIO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_TEMPLATE = STUDIO_ROOT / "03_prompts" / "resume_template.docx"
DEFAULT_FACTS = STUDIO_ROOT / "02_career_base" / "work_facts.md"

_NAME_EXCLUDE_LABELS = {
    "个人简历",
    "求职简历",
    "工作经历",
    "工作经验",
    "项目经历",
    "教育经历",
    "教育背景",
    "专业技能",
    "技能证书",
    "个人优势",
    "自我评价",
    "求职意向",
    "基本信息",
    "联系方式",
    "产品经理",
    "高级产品经理",
    "本科",
    "硕士",
    "博士",
    "大专",
    "自动化",
    "计算机",
}

PLACEHOLDER_EXPERIENCE_BLOCK = "{{EXPERIENCE_BLOCK}}"
PLACEHOLDER_WORK = "{{WORK_EXPERIENCE}}"
PLACEHOLDER_PROJECT = "{{PROJECT_EXPERIENCE}}"
ALL_PLACEHOLDERS = (
    PLACEHOLDER_EXPERIENCE_BLOCK,
    PLACEHOLDER_WORK,
    PLACEHOLDER_PROJECT,
)

SECTION_STOP_KEYWORDS = (
    "教育经历",
    "教育背景",
    "专业技能",
    "技能证书",
    "校园经历",
    "荣誉奖项",
)

MC_ALTERNATE_CONTENT = "{http://schemas.openxmlformats.org/markup-compatibility/2006}AlternateContent"


def _local_name(tag: str) -> str:
    return tag.split("}", 1)[-1] if "}" in tag else tag


def _is_drawing_run(r_elem: Any) -> bool:
    """Return True if a <w:r> element carries floating/inline drawings or AlternateContent."""
    if _local_name(r_elem.tag) != "r":
        return False
    for child in r_elem:
        if _local_name(child.tag) in ("drawing", "pict", "AlternateContent"):
            return True
    return False


def _paragraph_all_text(p_elem: Any) -> str:
    """Extract all <w:t> text inside a paragraph, including textboxes in AlternateContent."""
    return "".join((t.text or "") for t in p_elem.iter(qn("w:t")))


def _paragraph_plain_text(p_elem: Any) -> str:
    """Extract <w:t> text only from non-drawing runs."""
    parts: list[str] = []
    for child in p_elem:
        if _local_name(child.tag) == "r" and not _is_drawing_run(child):
            for t in child.iter(qn("w:t")):
                parts.append(t.text or "")
    return "".join(parts)


def _extract_drawing_runs(p_elem: Any) -> list[Any]:
    return [deepcopy(r) for r in p_elem.findall(qn("w:r")) if _is_drawing_run(r)]


def _iter_all_paragraphs(container: Any):
    """Yield every <w:p> element in body and nested tables."""
    for child in container:
        lname = _local_name(child.tag)
        if lname == "p":
            yield child
        elif lname == "tbl":
            for tr in child.findall(qn("w:tr")):
                for tc in tr.findall(qn("w:tc")):
                    yield from _iter_all_paragraphs(tc)


def _strip_drawing_and_content(p_elem: Any) -> Any:
    """Deep-copy a paragraph preserving pPr only (all runs/bookmarks removed)."""
    cloned = deepcopy(p_elem)
    for child in list(cloned):
        if _local_name(child.tag) != "pPr":
            cloned.remove(child)
    return cloned


def _first_text_run_rpr(p_elem: Any) -> Any | None:
    """Return a deep copy of the first non-drawing text run's rPr, or pPr/rPr."""
    for r in p_elem.findall(qn("w:r")):
        if _is_drawing_run(r):
            continue
        if r.find(qn("w:t")) is not None or r.find(qn("w:tab")) is not None:
            rpr = r.find(qn("w:rPr"))
            if rpr is not None:
                return deepcopy(rpr)
    ppr = p_elem.find(qn("w:pPr"))
    if ppr is not None:
        rpr = ppr.find(qn("w:rPr"))
        if rpr is not None:
            return deepcopy(rpr)
    return None


def _ensure_keep_next(p_elem: Any) -> None:
    """Ensure <w:keepNext/> is set inside <w:pPr> so headings stay attached to body lines."""
    ppr = p_elem.find(qn("w:pPr"))
    if ppr is None:
        ppr = OxmlElement("w:pPr")
        p_elem.insert(0, ppr)
    if ppr.find(qn("w:keepNext")) is not None:
        return
    p_style = ppr.find(qn("w:pStyle"))
    insert_idx = list(ppr).index(p_style) + 1 if p_style is not None else 0
    ppr.insert(insert_idx, OxmlElement("w:keepNext"))


def _compute_header_tabs(doc: Document | None, header_p: Any | None = None) -> tuple[int, int]:
    """Compute left/right tab stops from page content width and header paragraph right indent."""
    content_width = 10998
    if doc is not None and doc.sections:
        sec = doc.sections[0]
        if sec.page_width is not None and sec.left_margin is not None and sec.right_margin is not None:
            pw = int(sec.page_width.twips)
            ml = int(sec.left_margin.twips)
            mr = int(sec.right_margin.twips)
            if pw - ml - mr >= 4000:
                content_width = pw - ml - mr

    right_indent = 0
    if header_p is not None:
        ppr = header_p.find(qn("w:pPr"))
        if ppr is not None:
            ind = ppr.find(qn("w:ind"))
            if ind is not None:
                raw_right = ind.get(qn("w:right"))
                if raw_right and str(raw_right).lstrip("-").isdigit():
                    right_indent = max(0, int(raw_right))

    usable_width = max(5500, content_width - right_indent)
    left_tab = max(2400, min(3300, int(usable_width * 0.27)))
    right_tab = max(left_tab + 3000, usable_width)
    return left_tab, right_tab


def _ensure_header_tabs(p_elem: Any, tab_positions: tuple[int, int] = (2700, 10650)) -> None:
    """Configure clean left/right tab stops on a cloned header paragraph."""
    ppr = p_elem.find(qn("w:pPr"))
    if ppr is None:
        ppr = OxmlElement("w:pPr")
        p_elem.insert(0, ppr)
    old_tabs = ppr.find(qn("w:tabs"))
    if old_tabs is not None:
        ppr.remove(old_tabs)
    tabs = OxmlElement("w:tabs")
    left_tab = OxmlElement("w:tab")
    left_tab.set(qn("w:val"), "left")
    left_tab.set(qn("w:pos"), str(tab_positions[0]))
    right_tab = OxmlElement("w:tab")
    right_tab.set(qn("w:val"), "right")
    right_tab.set(qn("w:pos"), str(tab_positions[1]))
    tabs.append(left_tab)
    tabs.append(right_tab)
    ppr.append(tabs)


def _make_run_with_rpr(
    text: str,
    base_rpr: Any | None,
    *,
    bold: bool | None = None,
    tab: bool = False,
    bold_color: str = "000000",
    color: str | None = None,
) -> Any:
    r = OxmlElement("w:r")
    if base_rpr is not None or bold is not None or color is not None:
        rpr = deepcopy(base_rpr) if base_rpr is not None else OxmlElement("w:rPr")
        target_color = color if color is not None else (bold_color if bold is True and bold_color else None)
        if bold is True:
            if rpr.find(qn("w:b")) is None:
                rpr.append(OxmlElement("w:b"))
        elif bold is False:
            b_el = rpr.find(qn("w:b"))
            if b_el is not None:
                rpr.remove(b_el)
        if target_color:
            col = rpr.find(qn("w:color"))
            if col is None:
                col = OxmlElement("w:color")
                rpr.append(col)
            col.set(qn("w:val"), target_color)
            for attr in (qn("w:themeColor"), qn("w:themeTint"), qn("w:themeShade")):
                if attr in col.attrib:
                    del col.attrib[attr]
        r.append(rpr)

    if tab:
        r.append(OxmlElement("w:tab"))
    else:
        t = OxmlElement("w:t")
        if text.startswith(" ") or text.endswith(" "):
            t.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
        t.text = text
        r.append(t)
    return r


def split_bullet_runs(text: str) -> list[tuple[str, bool]]:
    """Split markdown **bold** segments into [(text, is_bold), ...] without leaking asterisks."""
    cleaned = text.strip()
    if not cleaned:
        return []
    tokens = re.split(r"(\*\*[^*]+\*\*)", cleaned)
    result: list[tuple[str, bool]] = []
    for tok in tokens:
        if not tok:
            continue
        if tok.startswith("**") and tok.endswith("**") and len(tok) > 4:
            result.append((tok[2:-2], True))
        else:
            result.append((tok, False))
    return result


def parse_markdown_experience(md_text: str) -> dict[str, Any]:
    """Parse structured tailored_experience.md into the canonical dict schema."""
    work_experiences: list[dict[str, Any]] = []
    project_experiences: list[dict[str, Any]] = []

    current_section = "work"
    current_item: dict[str, Any] | None = None

    def _flush() -> None:
        nonlocal current_item
        if current_item is None:
            return
        if current_section == "project":
            project_experiences.append(current_item)
        else:
            work_experiences.append(current_item)
        current_item = None

    for raw_line in md_text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith("## "):
            _flush()
            sec_title = line[3:].strip()
            if "项目" in sec_title:
                current_section = "project"
            else:
                current_section = "work"
            continue
        if line.startswith("### "):
            _flush()
            parts = [p.strip() for p in line[4:].split("|")]
            title_val = parts[0] if len(parts) > 0 else ""
            period_val = parts[1] if len(parts) > 1 else ""
            role_val = parts[2] if len(parts) > 2 else ""
            if current_section == "project":
                current_item = {
                    "name": title_val,
                    "period": period_val,
                    "role": role_val,
                    "summary": "",
                    "bullets": [],
                }
            else:
                current_item = {
                    "company": title_val,
                    "period": period_val,
                    "role": role_val,
                    "summary": "",
                    "bullets": [],
                }
            continue
        if current_item is None:
            continue
        if line.startswith("- ") or line.startswith("* "):
            bullet_text = line[2:].strip()
            if bullet_text:
                current_item["bullets"].append(bullet_text)
        elif not line.startswith("#"):
            summary_line = line.lstrip("> ").strip()
            if current_item["summary"]:
                current_item["summary"] += " " + summary_line
            else:
                current_item["summary"] = summary_line

    _flush()
    return {
        "work_experiences": work_experiences,
        "project_experiences": project_experiences,
    }


def load_tailored_input(input_path: Path) -> dict[str, Any]:
    """Load tailored experiences from JSON or structured Markdown."""
    input_path = Path(input_path)
    if not input_path.is_file():
        raise FileNotFoundError(f"输入经历文件不存在: {input_path}")
    text = input_path.read_text(encoding="utf-8")
    if input_path.suffix.lower() == ".json":
        data = json.loads(text)
        if not isinstance(data, dict):
            raise ValueError("tailored_experience.json 顶层必须是 JSON 对象")
        return {
            "job_id": str(data.get("job_id") or ""),
            "target_role": str(data.get("target_role") or ""),
            "header_tagline": str(data.get("header_tagline") or "").strip(),
            "work_experiences": list(data.get("work_experiences") or []),
            "project_experiences": list(data.get("project_experiences") or []),
        }
    return parse_markdown_experience(text)


def _create_fallback_bullet_p(base_p: Any) -> tuple[Any, Any | None, str]:
    """Build a fallback bullet paragraph prototype if template has no numPr sample."""
    p = _strip_drawing_and_content(base_p)
    ppr = p.find(qn("w:pPr"))
    if ppr is None:
        ppr = OxmlElement("w:pPr")
        p.insert(0, ppr)
    ind = ppr.find(qn("w:ind"))
    if ind is None:
        ind = OxmlElement("w:ind")
        ppr.append(ind)
    ind.set(qn("w:left"), "360")
    ind.set(qn("w:hanging"), "220")
    rpr = _first_text_run_rpr(base_p)
    return p, rpr, "• "


def _sample_styles_from_paragraphs(
    paragraphs: list[Any],
    doc: Document | None = None,
) -> dict[str, Any]:
    """Sample header, summary, bullet, and spacer paragraph templates from existing paragraphs."""
    header_p = None
    header_rpr = None
    summary_p = None
    summary_rpr = None
    bullet_p = None
    bullet_rpr = None
    spacer_p = None

    for p in paragraphs:
        plain = _paragraph_plain_text(p).strip()
        ppr = p.find(qn("w:pPr"))
        has_num = ppr is not None and ppr.find(qn("w:numPr")) is not None
        has_tab = p.find(f".//{qn('w:tab')}") is not None
        rpr = _first_text_run_rpr(p)
        is_bold = rpr is not None and rpr.find(qn("w:b")) is not None

        if header_p is None and plain and (has_tab or is_bold):
            header_p = _strip_drawing_and_content(p)
            _ensure_header_tabs(header_p, _compute_header_tabs(doc, header_p))
            header_rpr = rpr
            continue
        if has_num and plain and bullet_p is None:
            bullet_p = _strip_drawing_and_content(p)
            bullet_rpr = rpr
            continue
        if not has_num and plain and not is_bold and summary_p is None:
            summary_p = _strip_drawing_and_content(p)
            summary_rpr = rpr
            continue
        if not plain and not _extract_drawing_runs(p) and spacer_p is None:
            spacer_p = _strip_drawing_and_content(p)

    anchor_p = next(
        (el for el in (header_p, summary_p, bullet_p) if el is not None),
        paragraphs[0] if paragraphs else OxmlElement("w:p"),
    )
    if header_p is None:
        header_p = _strip_drawing_and_content(anchor_p)
        _ensure_header_tabs(header_p, _compute_header_tabs(doc, header_p))
        header_rpr = _first_text_run_rpr(anchor_p)
    if summary_p is None:
        summary_p = _strip_drawing_and_content(bullet_p if bullet_p is not None else anchor_p)
        ppr = summary_p.find(qn("w:pPr"))
        if ppr is not None and ppr.find(qn("w:numPr")) is not None:
            ppr.remove(ppr.find(qn("w:numPr")))
        summary_rpr = bullet_rpr if bullet_rpr is not None else _first_text_run_rpr(anchor_p)
    bullet_prefix = ""
    if bullet_p is None:
        bullet_p, bullet_rpr, bullet_prefix = _create_fallback_bullet_p(summary_p)
    if spacer_p is None:
        spacer_p = OxmlElement("w:p")

    return {
        "header_p": header_p,
        "header_rpr": header_rpr,
        "summary_p": summary_p,
        "summary_rpr": summary_rpr,
        "bullet_p": bullet_p,
        "bullet_rpr": bullet_rpr,
        "bullet_prefix": bullet_prefix,
        "spacer_p": spacer_p,
    }


def _render_experience_paragraphs(
    items: list[dict[str, Any]],
    styles: dict[str, Any],
    *,
    section_heading: str = "",
    add_trailing_spacer: bool = False,
) -> list[Any]:
    """Render a list of work or project experiences into <w:p> elements."""
    out: list[Any] = []
    if not items:
        return out

    if section_heading:
        sec_p = deepcopy(styles["header_p"])
        _ensure_keep_next(sec_p)
        sec_p.append(_make_run_with_rpr(section_heading, styles["header_rpr"], bold=True))
        out.append(sec_p)

    for idx, item in enumerate(items):
        title_text = str(item.get("company") or item.get("name") or "").strip()
        period_text = str(item.get("period") or "").strip()
        role_text = str(item.get("role") or "").strip()
        summary_text = str(item.get("summary") or "").strip()
        bullets = [str(b).strip() for b in (item.get("bullets") or []) if str(b).strip()]

        if period_text or title_text or role_text:
            hp = deepcopy(styles["header_p"])
            if summary_text or bullets:
                _ensure_keep_next(hp)
            parts = [p for p in (period_text, title_text, role_text) if p]
            if period_text and title_text and role_text:
                hp.append(_make_run_with_rpr(period_text, styles["header_rpr"], bold=True))
                hp.append(_make_run_with_rpr("", styles["header_rpr"], bold=True, tab=True))
                hp.append(_make_run_with_rpr(title_text, styles["header_rpr"], bold=True))
                hp.append(_make_run_with_rpr("", styles["header_rpr"], bold=True, tab=True))
                hp.append(_make_run_with_rpr(role_text, styles["header_rpr"], bold=True))
            else:
                hp.append(_make_run_with_rpr("   ".join(parts), styles["header_rpr"], bold=True))
            out.append(hp)

        if summary_text:
            sp = deepcopy(styles["summary_p"])
            if bullets:
                _ensure_keep_next(sp)
            # 无项目符号短句，沿用正文颜色以保证清晰可读
            for seg_text, is_bold in split_bullet_runs(summary_text):
                sp.append(
                    _make_run_with_rpr(
                        seg_text,
                        styles["summary_rpr"],
                        bold=True if is_bold else False,
                    )
                )
            out.append(sp)

        for b_text in bullets:
            bp = deepcopy(styles["bullet_p"])
            prefix = styles.get("bullet_prefix", "")
            if prefix:
                bp.append(_make_run_with_rpr(prefix, styles["bullet_rpr"], bold=False))
            for seg_text, is_bold in split_bullet_runs(b_text):
                bp.append(
                    _make_run_with_rpr(
                        seg_text,
                        styles["bullet_rpr"],
                        bold=True if is_bold else False,
                    )
                )
            out.append(bp)

        if idx < len(items) - 1 or add_trailing_spacer:
            out.append(deepcopy(styles["spacer_p"]))

    return out


def _attach_drawings_to_first_paragraph(paragraphs: list[Any], drawings: list[Any], fallback_base: Any) -> list[Any]:
    if not drawings:
        return paragraphs
    if not paragraphs:
        anchor = _strip_drawing_and_content(fallback_base)
        paragraphs = [anchor]
    first_p = paragraphs[0]
    insert_pos = 1 if (len(first_p) > 0 and _local_name(first_p[0].tag) == "pPr") else 0
    for offset, dr in enumerate(drawings):
        first_p.insert(insert_pos + offset, dr)
    return paragraphs


def _inject_placeholder_mode(doc: Document, data: dict[str, Any]) -> tuple[bool, str]:
    body = doc.element.body
    all_paras = list(_iter_all_paragraphs(body))
    targets: list[tuple[Any, str]] = []
    for p in all_paras:
        plain = _paragraph_plain_text(p)
        for token in ALL_PLACEHOLDERS:
            if token in plain:
                targets.append((p, token))
                break

    if not targets:
        return False, ""

    doc_styles = _sample_styles_from_paragraphs(all_paras, doc=doc)
    work_items = data.get("work_experiences") or []
    proj_items = data.get("project_experiences") or []

    for p_elem, token in targets:
        parent = p_elem.getparent()
        if parent is None:
            continue
        drawings = _extract_drawing_runs(p_elem)
        local_styles = dict(doc_styles)
        local_rpr = _first_text_run_rpr(p_elem)
        if local_rpr is not None and doc_styles.get("summary_rpr") is None:
            local_styles["summary_rpr"] = local_rpr

        if token == PLACEHOLDER_WORK:
            rendered = _render_experience_paragraphs(work_items, local_styles)
        elif token == PLACEHOLDER_PROJECT:
            rendered = _render_experience_paragraphs(proj_items, local_styles)
        else:
            rendered = _render_experience_paragraphs(
                work_items,
                local_styles,
                add_trailing_spacer=bool(work_items and proj_items),
            )
            if proj_items:
                rendered.extend(
                    _render_experience_paragraphs(
                        proj_items,
                        local_styles,
                        section_heading="核心项目经历" if work_items else "",
                    )
                )

        rendered = _attach_drawings_to_first_paragraph(rendered, drawings, p_elem)
        idx = list(parent).index(p_elem)
        for offset, new_p in enumerate(rendered):
            parent.insert(idx + offset, new_p)
        parent.remove(p_elem)

    return True, "placeholder"


def _max_doc_pr_id(doc: Document) -> int:
    """Return the highest numeric wp:docPr id present in the document body."""
    max_id = 0
    for el in doc.element.body.iter():
        if _local_name(el.tag) == "docPr":
            raw_id = el.get("id")
            if raw_id and str(raw_id).isdigit():
                max_id = max(max_id, int(raw_id))
    return max_id


def _clone_section_banner(banner_p: Any, new_title: str, doc: Document) -> Any:
    """Deep-clone a section banner paragraph, rename its heading text, and assign unique docPr ids."""
    cloned = deepcopy(banner_p)
    replaced = False
    for t_el in cloned.iter(qn("w:t")):
        txt = t_el.text or ""
        if "工作经历" in txt or "工作经验" in txt:
            t_el.text = txt.replace("工作经历", new_title).replace("工作经验", new_title)
            replaced = True
    if not replaced:
        for t_el in cloned.iter(qn("w:t")):
            if (t_el.text or "").strip():
                t_el.text = new_title
                break

    next_id = _max_doc_pr_id(doc) + 1
    for el in cloned.iter():
        if _local_name(el.tag) == "docPr":
            el.set("id", str(next_id))
            next_id += 1
    _ensure_keep_next(cloned)
    return cloned


def _inject_auto_region_mode(doc: Document, data: dict[str, Any]) -> str:
    body = doc.element.body
    children = list(body)

    start_idx = None
    for idx, ch in enumerate(children):
        if _local_name(ch.tag) != "p":
            continue
        all_txt = _paragraph_all_text(ch)
        if "工作经历" in all_txt or "工作经验" in all_txt:
            start_idx = idx
            break

    if start_idx is None:
        raise ValueError("模板中未找到 {{EXPERIENCE_BLOCK}} / {{WORK_EXPERIENCE}} 占位符，也未检测到「工作经历」起始区块。")

    end_idx = len(children)
    for idx in range(start_idx + 1, len(children)):
        ch = children[idx]
        if _local_name(ch.tag) == "sectPr":
            end_idx = idx
            break
        if _local_name(ch.tag) == "p":
            all_txt = _paragraph_all_text(ch)
            if any(kw in all_txt for kw in SECTION_STOP_KEYWORDS):
                end_idx = idx
                break

    start_p = children[start_idx]
    start_plain = _paragraph_plain_text(start_p).strip()
    is_pure_banner = start_plain in ("", "工作经历", "工作经验")

    work_items = data.get("work_experiences") or []
    proj_items = data.get("project_experiences") or []

    if is_pure_banner:
        region_elems = children[start_idx + 1 : end_idx]
        sample_paras = [el for el in region_elems if _local_name(el.tag) == "p"] or [start_p]
        styles = _sample_styles_from_paragraphs(sample_paras, doc=doc)
        preserved_drawings: list[Any] = []
        for p in region_elems:
            if _local_name(p.tag) == "p":
                preserved_drawings.extend(_extract_drawing_runs(p))

        _ensure_keep_next(start_p)
        rendered = _render_experience_paragraphs(
            work_items,
            styles,
            add_trailing_spacer=bool(work_items and proj_items),
        )
        if proj_items:
            proj_banner = _clone_section_banner(start_p, "项目经历", doc)
            rendered.append(proj_banner)
            rendered.extend(_render_experience_paragraphs(proj_items, styles))

        if preserved_drawings:
            rendered = _attach_drawings_to_first_paragraph(rendered, preserved_drawings, sample_paras[0])

        for el in region_elems:
            body.remove(el)
        insert_base = start_idx + 1
        for offset, new_p in enumerate(rendered):
            body.insert(insert_base + offset, new_p)
        return "auto_region"

    region_elems = children[start_idx:end_idx]
    region_paras = [el for el in region_elems if _local_name(el.tag) == "p"]
    styles = _sample_styles_from_paragraphs(region_paras, doc=doc)

    preserved_drawings = []
    for p in region_paras:
        preserved_drawings.extend(_extract_drawing_runs(p))

    rendered = _render_experience_paragraphs(
        work_items,
        styles,
        add_trailing_spacer=bool(work_items and proj_items),
    )
    if proj_items:
        rendered.extend(
            _render_experience_paragraphs(
                proj_items,
                styles,
                section_heading="核心项目经历" if work_items else "",
            )
        )

    rendered = _attach_drawings_to_first_paragraph(rendered, preserved_drawings, region_paras[0])

    for el in region_elems:
        body.remove(el)
    for offset, new_p in enumerate(rendered):
        body.insert(start_idx + offset, new_p)

    return "auto_region"


_HEADER_DEGREE_ONLY = frozenset({"本科", "硕士", "博士", "大专", "研究生", "男", "女"})
_HEADER_CONTACT_RE = re.compile(r"(?:@|1\d{2}[-\s]?\d{4}[-\s]?\d{4}|\d{7,}|电话|手机|邮箱|微信)")


def _visual_cjk_units(text: str) -> float:
    """Estimate line width in CJK-character units (CJK/fullwidth=1.0, ASCII=0.55)."""
    units = 0.0
    for ch in text:
        if ord(ch) > 127:
            units += 1.0
        else:
            units += 0.55
    return units


def _format_header_tagline_lines(tagline: str, *, max_first_line_units: float = 25.0) -> str:
    """Insert a natural line break after Chinese punctuation (，/、/；) so Word won't split words mid-token."""
    clean = str(tagline or "").strip()
    if not clean or "\n" in clean:
        return clean
    if _visual_cjk_units(clean) <= max_first_line_units:
        return clean

    best_idx = -1
    cum = 0.0
    for idx, ch in enumerate(clean):
        cum += 1.0 if ord(ch) > 127 else 0.55
        if ch in ("，", "、", "；", ",", ";") and 6.0 <= cum <= max_first_line_units:
            best_idx = idx + 1

    if best_idx > 0 and best_idx < len(clean):
        head = clean[:best_idx].rstrip()
        tail = clean[best_idx:].lstrip()
        if head and tail:
            return f"{head}\n{tail}"
    return clean


def _replace_span_in_t_nodes(t_nodes: list[Any], span_start: int, span_end: int, replacement: str) -> bool:
    """Replace character range [span_start, span_end) across fragmented <w:t> runs while preserving first run's rPr."""
    pos = 0
    placed = False
    xml_space = "{http://www.w3.org/XML/1998/namespace}space"
    for t_el in t_nodes:
        txt = t_el.text or ""
        n_start = pos
        n_end = pos + len(txt)
        pos = n_end
        if n_end <= span_start or n_start >= span_end:
            continue
        pre = txt[: max(0, span_start - n_start)]
        suf = txt[max(0, span_end - n_start) :]
        if not placed:
            new_val = pre + replacement + suf
            placed = True
            if "\n" in new_val and t_el.getparent() is not None:
                parts = new_val.split("\n")
                t_el.text = parts[0]
                if parts[0].startswith(" ") or parts[0].endswith(" "):
                    t_el.set(xml_space, "preserve")
                parent_r = t_el.getparent()
                insert_pos = list(parent_r).index(t_el) + 1
                for part in parts[1:]:
                    br_el = OxmlElement("w:br")
                    parent_r.insert(insert_pos, br_el)
                    insert_pos += 1
                    nt = OxmlElement("w:t")
                    nt.text = part
                    if part.startswith(" ") or part.endswith(" "):
                        nt.set(xml_space, "preserve")
                    parent_r.insert(insert_pos, nt)
                    insert_pos += 1
                continue
        else:
            new_val = pre + suf
        t_el.text = new_val
        if new_val.startswith(" ") or new_val.endswith(" "):
            t_el.set(xml_space, "preserve")
    return placed


def _inject_header_tagline(doc: Document, header_tagline: str) -> int:
    """Replace the header positioning tagline (right of '|') in body/tables and AlternateContent textboxes."""
    clean_tagline = str(header_tagline or "").strip()
    if not clean_tagline:
        return 0

    stop_markers = (
        "工作经历",
        "工作经验",
        "教育经历",
        "教育背景",
        PLACEHOLDER_EXPERIENCE_BLOCK,
        PLACEHOLDER_WORK,
    )
    candidate_ps: list[Any] = []
    seen_ids: set[int] = set()

    for p in _iter_all_paragraphs(doc.element.body):
        full_txt = _paragraph_all_text(p)
        if any(mk in full_txt for mk in stop_markers):
            break
        if id(p) not in seen_ids:
            seen_ids.add(id(p))
            candidate_ps.append(p)
        for el in p.iter():
            if _local_name(el.tag) == "txbxContent":
                for sub_p in _iter_all_paragraphs(el):
                    if id(sub_p) not in seen_ids:
                        seen_ids.add(id(sub_p))
                        candidate_ps.append(sub_p)

    updated = 0
    for p_el in candidate_ps:
        t_nodes = [
            t
            for r in p_el.findall(qn("w:r"))
            if not _is_drawing_run(r)
            for t in r.findall(qn("w:t"))
        ]
        if not t_nodes:
            continue
        line = "".join((t.text or "") for t in t_nodes)
        if "|" not in line and "｜" not in line:
            continue

        # Split line by pipe while recording exact character offsets
        segments: list[tuple[str, int, int]] = []
        seg_start = 0
        for m in re.finditer(r"[|｜]", line):
            segments.append((line[seg_start : m.start()], seg_start, m.start()))
            seg_start = m.end()
        segments.append((line[seg_start:], seg_start, len(line)))

        target_span: tuple[int, int] | None = None
        for seg_raw, s_lo, _s_hi in segments[1:]:
            stripped = seg_raw.strip()
            if not stripped:
                continue
            if stripped in _HEADER_DEGREE_ONLY or re.fullmatch(r"\d{1,2}岁", stripped):
                continue
            if _HEADER_CONTACT_RE.search(stripped):
                continue
            lead_ws = len(seg_raw) - len(seg_raw.lstrip())
            inner_lo = s_lo + lead_ws
            inner_hi = inner_lo + len(stripped)
            target_span = (inner_lo, inner_hi)
            break

        if target_span is not None:
            formatted_tagline = _format_header_tagline_lines(clean_tagline)
            if _replace_span_in_t_nodes(t_nodes, target_span[0], target_span[1], formatted_tagline):
                updated += 1

    return updated


def assemble_docx(input_path: Path, template_path: Path, output_docx: Path) -> dict[str, Any]:
    """Load tailored experience data, inject into template_path, and save output_docx."""
    template_path = Path(template_path)
    output_docx = Path(output_docx)
    if not template_path.is_file():
        raise FileNotFoundError(f"Word 模板不存在: {template_path}")

    data = load_tailored_input(input_path)
    doc = Document(str(template_path))

    tagline_updates = _inject_header_tagline(doc, data.get("header_tagline", ""))
    matched, mode = _inject_placeholder_mode(doc, data)
    if not matched:
        mode = _inject_auto_region_mode(doc, data)

    output_docx.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(output_docx))
    return {
        "mode": mode,
        "docx_path": str(output_docx.resolve()),
        "work_count": len(data.get("work_experiences") or []),
        "project_count": len(data.get("project_experiences") or []),
        "header_tagline_injected": tagline_updates > 0,
        "header_tagline_updates": tagline_updates,
    }


def export_pdf_via_word_com(docx_path: Path, pdf_path: Path) -> int:
    """Export docx to pdf using local Microsoft Word COM and return exact page count."""
    docx_abs = str(Path(docx_path).resolve())
    pdf_abs = str(Path(pdf_path).resolve())
    Path(pdf_abs).parent.mkdir(parents=True, exist_ok=True)

    ps_script = """
$ErrorActionPreference = 'Stop'
$docxPath = $env:RS_DOCX_PATH
$pdfPath = $env:RS_PDF_PATH
$word = $null
$doc = $null
try {
    $word = New-Object -ComObject Word.Application
    $word.Visible = $false
    $word.DisplayAlerts = 0
    $doc = $word.Documents.Open($docxPath, $false, $true)
    $doc.Repaginate()
    $pages = [int]$doc.ComputeStatistics(2)
    $doc.ExportAsFixedFormat($pdfPath, 17)
    Write-Output ("PAGE_COUNT=" + $pages)
} finally {
    if ($doc -ne $null) {
        try { $doc.Close([ref]$false) } catch {}
        [void][System.Runtime.InteropServices.Marshal]::ReleaseComObject($doc)
    }
    if ($word -ne $null) {
        try { $word.Quit() } catch {}
        [void][System.Runtime.InteropServices.Marshal]::ReleaseComObject($word)
    }
    [GC]::Collect()
    [GC]::WaitForPendingFinalizers()
}
""".strip()

    env = dict(os.environ)
    env["RS_DOCX_PATH"] = docx_abs
    env["RS_PDF_PATH"] = pdf_abs

    proc = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", ps_script],
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=90,
        check=False,
    )
    if proc.returncode != 0:
        err_msg = (proc.stderr or proc.stdout or "Word COM 执行失败").strip()
        raise RuntimeError(f"Word COM 导出 PDF 失败: {err_msg}")

    match = re.search(r"PAGE_COUNT=(\d+)", proc.stdout or "")
    if not match:
        raise RuntimeError(f"Word COM 未返回页数: {proc.stdout!r}")
    return int(match.group(1))


def _keyword_variants(kw: str) -> list[str]:
    clean = kw.strip().strip("`").strip()
    if not clean:
        return []
    variants = [clean]
    m = re.match(r"^(.+?)[（(]([^）)]+)[）)]$", clean)
    if m:
        for part in (m.group(1).strip(), m.group(2).strip()):
            if part:
                variants.append(part)
    return list(dict.fromkeys(variants))


def _keyword_in_norm_text(kw: str, raw_text: str, compact_text: str) -> bool:
    for term in _keyword_variants(kw):
        if re.fullmatch(r"[A-Za-z0-9_+.\-/ ]+", term):
            if re.search(rf"(?i)(?<![a-z0-9]){re.escape(term)}(?![a-z0-9])", raw_text):
                return True
        else:
            compact_term = re.sub(r"\s+", "", term).lower()
            if compact_term and compact_term in compact_text:
                return True
    return False


def _collect_source_text(data: dict[str, Any]) -> str:
    parts: list[str] = []
    for sec in ("work_experiences", "project_experiences"):
        for item in data.get(sec) or []:
            if not isinstance(item, dict):
                continue
            if item.get("summary"):
                parts.append(str(item["summary"]).replace("**", ""))
            for b in item.get("bullets") or []:
                parts.append(str(b or "").replace("**", ""))
    return "\n".join(parts)


def verify_pdf_ats_text(
    pdf_path: Path,
    data: dict[str, Any],
    expected_keywords: list[str] | None = None,
) -> dict[str, Any]:
    """Extract PDF text layer via PyMuPDF and verify ATS readability without garbled/broken words."""
    pdf_path = Path(pdf_path)
    if not pdf_path.is_file():
        return {
            "checked": False,
            "ok": True,
            "reason": "pdf_file_missing",
            "page_text_lengths": [],
            "garbled_count": 0,
            "missing_companies": [],
            "missing_keywords_in_pdf": [],
        }

    import pymupdf  # pre-installed in resume_studio/.venv

    page_texts: list[str] = []
    with pymupdf.open(str(pdf_path)) as doc:
        for page in doc:
            page_texts.append(page.get_text("text") or "")

    page_text_lengths = [len(t.strip()) for t in page_texts]
    raw_pdf_text = "\n".join(page_texts)
    # Collapse line breaks inside broken words (keep spaces between ASCII tokens)
    norm_pdf_text = re.sub(r"-\s*\n\s*", "", raw_pdf_text)
    norm_pdf_text = re.sub(r"\s+", " ", norm_pdf_text)
    compact_pdf_text = re.sub(r"\s+", "", raw_pdf_text).lower()
    garbled_count = raw_pdf_text.count("\ufffd")

    missing_companies: list[str] = []
    for exp in data.get("work_experiences") or []:
        if not isinstance(exp, dict):
            continue
        comp = str(exp.get("company") or "").strip()
        if not comp:
            continue
        comp_compact = re.sub(r"[\s()（）]", "", comp).lower()
        pdf_no_paren = re.sub(r"[\s()（）]", "", raw_pdf_text).lower()
        if comp_compact and comp_compact not in pdf_no_paren:
            missing_companies.append(comp)

    missing_keywords_in_pdf: list[str] = []
    source_text = _collect_source_text(data)
    source_compact = re.sub(r"\s+", "", source_text).lower()
    for kw in expected_keywords or []:
        clean_kw = kw.strip().strip("`")
        if not clean_kw:
            continue
        # Only verify keywords that actually appear in the input tailored JSON
        if not _keyword_in_norm_text(clean_kw, source_text, source_compact):
            continue
        if not _keyword_in_norm_text(clean_kw, norm_pdf_text, compact_pdf_text):
            missing_keywords_in_pdf.append(clean_kw)

    ok = (
        len(page_text_lengths) > 0
        and all(n > 0 for n in page_text_lengths)
        and garbled_count == 0
        and not missing_companies
        and not missing_keywords_in_pdf
    )

    return {
        "checked": True,
        "ok": ok,
        "page_text_lengths": page_text_lengths,
        "garbled_count": garbled_count,
        "missing_companies": missing_companies,
        "missing_keywords_in_pdf": missing_keywords_in_pdf,
    }


_WIDOW_BULLET_STARTS = ("⚫", "●", "•", "▪", "·", "-", "–")


def detect_pdf_widow_lines(
    pdf_path: Path,
    *,
    min_tail_chars: int = 4,
) -> list[dict[str, Any]]:
    """Detect wrapped paragraphs whose final visual line has fewer than min_tail_chars visible chars."""
    pdf_path = Path(pdf_path)
    if not pdf_path.is_file():
        return []

    import pymupdf

    widows: list[dict[str, Any]] = []
    with pymupdf.open(str(pdf_path)) as doc:
        for pno, page in enumerate(doc, 1):
            page_width = float(page.rect.width or 595.0)
            wrap_threshold = page_width * 0.76
            raw_lines: list[tuple[float, float, float, float, str]] = []
            for b in page.get_text("dict").get("blocks", []):
                if b.get("type") != 0:
                    continue
                for ln in b.get("lines", []):
                    txt = "".join(sp.get("text", "") for sp in ln.get("spans", "")).strip()
                    if not txt:
                        continue
                    x0, y0, x1, y1 = ln.get("bbox", [0.0, 0.0, 0.0, 0.0])
                    raw_lines.append((float(y0), float(x0), float(x1), float(y1), txt))

            raw_lines.sort(key=lambda t: (round(t[0], 1), t[1]))
            rows: list[dict[str, Any]] = []
            for y0, x0, x1, y1, txt in raw_lines:
                if rows and abs(y0 - rows[-1]["y0"]) <= 3.0:
                    rows[-1]["txt"] += "  " + txt
                    rows[-1]["x1"] = max(rows[-1]["x1"], x1)
                    rows[-1]["y1"] = max(rows[-1]["y1"], y1)
                    rows[-1]["cols"] += 1
                else:
                    rows.append({"y0": y0, "y1": y1, "x0": x0, "x1": x1, "txt": txt, "cols": 1})

            paras: list[list[dict[str, Any]]] = []
            cur: list[dict[str, Any]] = []
            for r in rows:
                txt = r["txt"]
                is_new = False
                if not cur:
                    is_new = True
                elif r["cols"] > 1 or cur[-1]["cols"] > 1:
                    is_new = True
                elif txt.startswith(_WIDOW_BULLET_STARTS):
                    is_new = True
                else:
                    gap = r["y0"] - cur[-1]["y1"]
                    h = max(8.0, cur[-1]["y1"] - cur[-1]["y0"])
                    if gap > h * 0.85 or cur[-1]["x1"] < wrap_threshold:
                        is_new = True
                if is_new and cur:
                    paras.append(cur)
                    cur = []
                cur.append(r)
            if cur:
                paras.append(cur)

            for p in paras:
                if len(p) < 2:
                    continue
                last_txt = p[-1]["txt"].strip()
                core = re.sub(r"[\s。；，、！？,.!?;:：）\)」』】]+$", "", last_txt)
                core = re.sub(r"\s+", "", core)
                if 0 < len(core) < min_tail_chars:
                    widows.append(
                        {
                            "page": pno,
                            "tail_chars": len(core),
                            "last_line": last_txt,
                            "para_head": p[0]["txt"][:32],
                        }
                    )
    return widows


def export_pdf_to_single_image(
    pdf_path: Path,
    output_image: Path,
    *,
    dpi: int = 200,
    seamless: bool = False,
) -> Path:
    """Render all PDF pages via PyMuPDF and stitch vertically into one PNG via Pillow.

    Default (seamless=False): preserves full original page margins with a subtle 1px divider between pages.
    """
    pdf_path = Path(pdf_path)
    output_image = Path(output_image)
    if not pdf_path.is_file():
        raise FileNotFoundError(f"PDF 文件不存在，无法导出图片: {pdf_path}")

    import pymupdf
    from PIL import Image, ImageChops, ImageDraw

    safe_dpi = max(72, min(400, int(dpi or 200)))
    inter_pad = max(10, int(round(safe_dpi * 0.08)))
    bottom_pad = max(36, int(round(safe_dpi * 0.42)))

    page_images: list[Any] = []
    with pymupdf.open(str(pdf_path)) as doc:
        for page in doc:
            pix = page.get_pixmap(dpi=safe_dpi, alpha=False)
            img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
            page_images.append(img)

    if not page_images:
        raise RuntimeError(f"PDF 无可渲染页面: {pdf_path}")

    slices: list[Any] = []
    total_pages = len(page_images)
    for idx, img in enumerate(page_images):
        w, h = img.size
        if not seamless:
            slices.append(img)
            continue
        white_bg = Image.new("RGB", (w, h), (255, 255, 255))
        diff_mask = ImageChops.difference(img, white_bg).convert("L").point(lambda v: 255 if v > 8 else 0)
        bbox = diff_mask.getbbox()
        if bbox is None:
            if total_pages == 1:
                slices.append(img)
            continue
        _left, top_y, _right, bottom_y = bbox
        is_first = idx == 0
        is_last = idx == total_pages - 1
        crop_top = 0 if is_first else max(0, top_y - inter_pad)
        crop_bottom = min(h, bottom_y + (bottom_pad if is_last else inter_pad))
        if crop_bottom > crop_top:
            slices.append(img.crop((0, crop_top, w, crop_bottom)))

    if not slices:
        slices = [page_images[0]]

    divider_h = 2 if (not seamless and len(slices) > 1) else 0
    canvas_w = max(s.width for s in slices)
    canvas_h = sum(s.height for s in slices) + divider_h * max(0, len(slices) - 1)
    canvas = Image.new("RGB", (canvas_w, canvas_h), (255, 255, 255))
    draw = ImageDraw.Draw(canvas) if divider_h > 0 else None
    y_cursor = 0
    for idx, s in enumerate(slices):
        canvas.paste(s, (0, y_cursor))
        y_cursor += s.height
        if divider_h > 0 and idx < len(slices) - 1 and draw is not None:
            margin_x = int(canvas_w * 0.04)
            draw.rectangle(
                [margin_x, y_cursor, canvas_w - margin_x, y_cursor + divider_h - 1],
                fill=(226, 232, 240),
            )
            y_cursor += divider_h

    output_image.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(str(output_image), format="PNG", optimize=True, dpi=(safe_dpi, safe_dpi))
    return output_image


def sanitize_filename_part(text: str) -> str:
    """Sanitize a filename segment by stripping illegal path characters and extra whitespace."""
    cleaned = re.sub(r'[\\/:*?"<>|\r\n]+', "-", str(text or ""))
    cleaned = re.sub(r"\s+", "", cleaned).strip("._-")
    return cleaned


def _extract_name_from_text_tokens(tokens: list[str]) -> str:
    """Pick the first plausible 2-4 CJK character personal name from header tokens."""
    for raw in tokens:
        for seg in re.split(r"[\s|｜/：:，,()（）]+", raw):
            seg = seg.strip()
            if not seg:
                continue
            m = re.match(r"^([\u4e00-\u9fff]{2,4})(?:$|本科|硕士|博士|男|女)", seg)
            if m and m.group(1) not in _NAME_EXCLUDE_LABELS:
                return m.group(1)
    return ""


def extract_candidate_identity(
    template_path: Path,
    facts_path: Path | None = None,
) -> tuple[str, str]:
    """Extract (name, 11-digit phone) dynamically from template header, falling back to work_facts."""
    name = ""
    phone = ""
    tpl = Path(template_path)
    if tpl.is_file():
        doc = Document(str(tpl))
        header_tokens: list[str] = []
        header_chunks: list[str] = []
        for p in _iter_all_paragraphs(doc.element.body):
            full_txt = _paragraph_all_text(p)
            if any(k in full_txt for k in ("工作经历", "工作经验", "教育经历", "教育背景")):
                break
            header_chunks.append(full_txt)
            for t_el in p.iter(qn("w:t")):
                val = (t_el.text or "").strip()
                if val:
                    header_tokens.append(val)

        merged_header = "\n".join(header_chunks)
        m_phone = re.search(r"(?<!\d)(1[3-9]\d)[\s\-]?(\d{4})[\s\-]?(\d{4})(?!\d)", merged_header)
        if m_phone:
            phone = "".join(m_phone.groups())
        name = _extract_name_from_text_tokens(header_tokens)

    if (not name or not phone) and facts_path is not None and Path(facts_path).is_file():
        facts_text = Path(facts_path).read_text(encoding="utf-8")
        if not name:
            m_name = re.search(r"姓名[^：\n]*[：:]\s*([^\s/|｜（(]+)", facts_text)
            if m_name:
                cand = m_name.group(1).strip()
                if re.fullmatch(r"[\u4e00-\u9fff]{2,4}", cand) and cand not in _NAME_EXCLUDE_LABELS:
                    name = cand
        if not phone:
            m_fp = re.search(r"(?<!\d)(1[3-9]\d)[\s\-]?(\d{4})[\s\-]?(\d{4})(?!\d)", facts_text)
            if m_fp:
                phone = "".join(m_fp.groups())

    return name, phone


def truncate_filename_part(text: str, max_len: int = 7) -> str:
    """Sanitize a filename segment and cap its length at max_len chars with trailing '…'."""
    cleaned = sanitize_filename_part(text)
    if len(cleaned) <= max_len:
        return cleaned
    head = cleaned[:max_len].rstrip("（([【-_")
    if not head:
        head = cleaned[:max_len]
    return f"{head}…"


def build_output_stem(
    name: str,
    company: str = "",
    role: str = "",
    *,
    max_part_len: int = 7,
) -> str:
    """Build sanitized '<name>_<company(<=7)>_<role(<=7)>' stem without phone or trailing underscores."""
    name_part = sanitize_filename_part(name)
    comp_part = truncate_filename_part(company, max_len=max_part_len)
    role_part = truncate_filename_part(role, max_len=max_part_len)
    parts = [p for p in (name_part, comp_part, role_part) if p]
    return "_".join(parts) if parts else "resume_tailored"


def _parse_verify_keywords(raw: str | None) -> list[str]:
    if not raw:
        return []
    return list(dict.fromkeys(x.strip() for x in re.split(r"[,，、;；]", raw) if x.strip()))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="将定制工作/项目经历注入 Word 模板并导出 PDF。")
    parser.add_argument("--input", required=True, help="tailored_experience.json 或 .md 路径")
    parser.add_argument("--template", default=str(DEFAULT_TEMPLATE), help="现成 Word 简历模板路径")
    parser.add_argument("--output-docx", default=None, help="显式输出 .docx 路径（省略时配合 --output-dir 自动生成 姓名_公司_岗位.docx）")
    parser.add_argument("--output-dir", default=None, help="输出目录（未传 --output-docx 时按 姓名_公司_岗位 自动命名，公司与岗位最多7字，超出用…）")
    parser.add_argument("--company", default="", help="目标公司名称（用于自动生成输出文件名）")
    parser.add_argument("--role", default="", help="目标岗位名称（用于自动生成输出文件名）")
    parser.add_argument("--facts", default=str(DEFAULT_FACTS), help="事实总库路径（模板缺姓名/手机号时回退读取）")
    parser.add_argument("--output-pdf", default=None, help="输出 .pdf 路径（默认同目录同名 .pdf）")
    parser.add_argument("--output-image", default=None, help="输出单图长图 .png 路径（默认同目录同名 .png）")
    parser.add_argument("--no-pdf", action="store_true", help="仅生成 .docx，不调用 Word 导出 .pdf")
    parser.add_argument("--no-image", action="store_true", help="跳过单图长图 .png 导出")
    parser.add_argument("--image-dpi", type=int, default=200, help="单图长图导出分辨率 DPI（默认 200）")
    parser.add_argument("--max-pages", type=int, default=None, help="目标最大页数，超出则返回告警退出码 2")
    parser.add_argument("--verify-keywords", default=None, help="导出 PDF 后需回抽验证的关键词（逗号/顿号分隔）")
    parser.add_argument("--strict-ats", action="store_true", help="PDF ATS 文本层校验失败时返回退出码 3")
    parser.add_argument("--json-result", action="store_true", help="输出结构化 JSON 结果")
    args = parser.parse_args(argv)

    input_path = Path(args.input)
    template_path = Path(args.template)
    facts_path = Path(args.facts) if args.facts else None

    try:
        data_obj = load_tailored_input(input_path)
    except (FileNotFoundError, ValueError, json.JSONDecodeError, OSError) as exc:
        print(f"[ERROR] 读取输入经历失败: {exc}", file=sys.stderr)
        return 1

    if args.output_docx:
        output_docx = Path(args.output_docx)
    elif args.output_dir:
        cand_name, _ = extract_candidate_identity(template_path, facts_path=facts_path)
        role_val = args.role or str(data_obj.get("target_role") or "")
        stem = build_output_stem(cand_name, args.company, role_val)
        output_docx = Path(args.output_dir) / f"{stem}.docx"
    else:
        print("[ERROR] 必须传入 --output-docx 或 --output-dir。", file=sys.stderr)
        return 1

    output_pdf = Path(args.output_pdf) if args.output_pdf else output_docx.with_suffix(".pdf")
    output_image = Path(args.output_image) if args.output_image else output_pdf.with_suffix(".png")

    try:
        info = assemble_docx(input_path, template_path, output_docx)
    except (FileNotFoundError, ValueError, json.JSONDecodeError, OSError) as exc:
        print(f"[ERROR] 组装 .docx 失败: {exc}", file=sys.stderr)
        return 1

    warnings: list[str] = []
    page_count: int | None = None
    over_page = False
    pdf_result_path = ""
    image_result_path = ""
    widow_lines: list[dict[str, Any]] = []
    ats_check: dict[str, Any] = {
        "checked": False,
        "ok": True,
        "page_text_lengths": [],
        "garbled_count": 0,
        "missing_companies": [],
        "missing_keywords_in_pdf": [],
    }

    if not args.no_pdf:
        try:
            page_count = export_pdf_via_word_com(output_docx, output_pdf)
            pdf_result_path = str(output_pdf.resolve())
            if args.max_pages is not None and page_count > args.max_pages:
                over_page = True
                warnings.append(
                    f"导出 PDF 页数为 {page_count} 页，超出预设上限 {args.max_pages} 页，建议收紧 Bullet 长度或删减边缘经历。"
                )
            ats_check = verify_pdf_ats_text(
                output_pdf,
                data_obj,
                expected_keywords=_parse_verify_keywords(args.verify_keywords),
            )
            if ats_check.get("checked") and not ats_check.get("ok"):
                warnings.append(
                    "PDF ATS 文本层回抽校验异常："
                    f"空页/长度={ats_check['page_text_lengths']}, "
                    f"乱码数={ats_check['garbled_count']}, "
                    f"缺失公司={ats_check['missing_companies']}, "
                    f"缺失关键词={ats_check['missing_keywords_in_pdf']}"
                )
            widow_lines = detect_pdf_widow_lines(output_pdf, min_tail_chars=4)
            for wl in widow_lines:
                warnings.append(
                    f"排版寡行提醒：第 {wl['page']} 页「{wl['para_head']}…」末行仅 {wl['tail_chars']} 字"
                    f"（{wl['last_line']}），建议精简 2–5 字避免末行孤字。"
                )
            if not args.no_image and output_pdf.is_file():
                try:
                    exported_img = export_pdf_to_single_image(
                        output_pdf,
                        output_image,
                        dpi=args.image_dpi,
                        seamless=False,
                    )
                    image_result_path = str(exported_img.resolve())
                except Exception as img_exc:
                    warnings.append(f"单图长图导出失败（不影响 .docx / .pdf 交付）: {img_exc}")
        except (RuntimeError, subprocess.SubprocessError, OSError) as exc:
            warnings.append(f"PDF 导出失败（已保留 .docx 存档，可手动打开另存为 PDF）: {exc}")

    result = {
        "docx_path": info["docx_path"],
        "pdf_path": pdf_result_path,
        "image_path": image_result_path,
        "mode": info["mode"],
        "work_count": info["work_count"],
        "project_count": info["project_count"],
        "page_count": page_count,
        "max_pages": args.max_pages,
        "over_page": over_page,
        "ats_check": ats_check,
        "widow_lines": widow_lines,
        "warnings": warnings,
    }

    if args.json_result:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(f"[OK] 已生成 Word 简历 ({info['mode']}): {result['docx_path']}")
        if pdf_result_path:
            print(f"[OK] 已导出 PDF ({page_count} 页): {pdf_result_path}")
        if image_result_path:
            print(f"[OK] 已导出单图长图: {image_result_path}")
        for w in warnings:
            print(f"[WARN] {w}", file=sys.stderr)

    if over_page:
        return 2
    if args.strict_ats and ats_check.get("checked") and not ats_check.get("ok"):
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
