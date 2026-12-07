#!/usr/bin/env python3
"""Extract text, headings, tables, and notes from 01_raw_materials/ (.md/.txt/.docx/.pptx/.pdf)."""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import re
import sys
from pathlib import Path

import pymupdf
from docx import Document
from docx.document import Document as DocxDocument
from docx.oxml.table import CT_Tbl
from docx.oxml.text.paragraph import CT_P
from docx.table import Table
from docx.text.paragraph import Paragraph
from PIL import Image, UnidentifiedImageError
from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE

for _stream in (sys.stdout, sys.stderr):
    if _stream is not None and hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")

STUDIO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_INPUT_DIR = STUDIO_ROOT / "01_raw_materials"
DEFAULT_OUTPUT_DIR = STUDIO_ROOT / "02_career_base" / "_extracted"
DEFAULT_INDEX_FILE = STUDIO_ROOT / "02_career_base" / "_extracted_index.md"
DEFAULT_IMAGES_DIR = STUDIO_ROOT / "02_career_base" / "_extracted_images"
MANIFEST_FILENAME = ".manifest.json"

SUPPORTED_EXTS = {".md", ".txt", ".docx", ".pptx", ".pdf"}
UNSUPPORTED_WARN_EXTS = {".doc", ".ppt"}
DRAWINGML_T = "{http://schemas.openxmlformats.org/drawingml/2006/main}t"


def natural_sort_key(text: str) -> list[object]:
    """Return a natural sorting key splitting digits and text."""
    return [int(part) if part.isdigit() else part.lower() for part in re.split(r"(\d+)", text)]


def _read_text_with_fallback(path: Path) -> str:
    raw = path.read_bytes()
    for enc in ("utf-8", "utf-8-sig", "gb18030"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def _escape_md_cell(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().replace("|", "\\|")


def _table_rows_to_markdown(rows: list[list[str]]) -> str:
    if not rows:
        return ""
    col_count = max(len(r) for r in rows)
    if col_count == 0:
        return ""
    norm_rows = [
        [_escape_md_cell(r[i] if i < len(r) else "") for i in range(col_count)]
        for r in rows
    ]
    header = "| " + " | ".join(norm_rows[0]) + " |"
    sep = "| " + " | ".join(["---"] * col_count) + " |"
    body = ["| " + " | ".join(row) + " |" for row in norm_rows[1:]]
    return "\n".join([header, sep, *body])


def _maybe_save_image(
    img_bytes: bytes,
    ext_hint: str,
    *,
    dump_images_dir: Path | None,
    min_image_px: int,
    seen_hashes: set[str],
    source_rel: str,
    location_label: str,
    exported_images: list[dict[str, object]],
) -> None:
    """Filter out small icons/logos, deduplicate by content hash, and save large images."""
    if dump_images_dir is None or not img_bytes:
        return
    try:
        with Image.open(io.BytesIO(img_bytes)) as im:
            width, height = im.size
            fmt = (im.format or ext_hint or "png").lower()
    except (UnidentifiedImageError, OSError, ValueError):
        return

    if max(width, height) < min_image_px or min(width, height) < 80:
        return

    digest = hashlib.sha256(img_bytes).hexdigest()[:12]
    if digest in seen_hashes:
        return
    seen_hashes.add(digest)

    ext = re.sub(r"[^a-z0-9]", "", fmt) or "png"
    if ext == "jpeg":
        ext = "jpg"
    safe_stem = re.sub(r"[^0-9A-Za-z\u4e00-\u9fff_-]+", "_", Path(source_rel).stem).strip("_") or "doc"
    dump_images_dir.mkdir(parents=True, exist_ok=True)
    img_name = f"{safe_stem}_{len(exported_images) + 1:03d}_{digest}.{ext}"
    out_path = dump_images_dir / img_name
    out_path.write_bytes(img_bytes)

    exported_images.append({
        "filename": img_name,
        "path": str(out_path),
        "source": source_rel,
        "location": location_label,
        "width": width,
        "height": height,
    })


def extract_docx_text(
    path: Path,
    *,
    dump_images_dir: Path | None = None,
    min_image_px: int = 200,
    seen_hashes: set[str] | None = None,
    source_rel: str = "",
    exported_images: list[dict[str, object]] | None = None,
) -> str:
    """Extract paragraphs (with heading levels) and tables in document order."""
    doc: DocxDocument = Document(str(path))
    blocks: list[str] = []

    for child in doc.element.body:
        if isinstance(child, CT_P):
            para = Paragraph(child, doc)
            text = para.text.strip()
            if not text:
                continue
            style_name = (para.style.name if para.style is not None else "") or ""
            heading_match = re.match(r"^(?:Heading|标题)\s*(\d+)$", style_name, re.IGNORECASE)
            if heading_match:
                level = min(max(int(heading_match.group(1)), 1), 6)
                blocks.append(f"{'#' * level} {text}")
            else:
                blocks.append(text)
        elif isinstance(child, CT_Tbl):
            tbl = Table(child, doc)
            rows = [[cell.text for cell in row.cells] for row in tbl.rows]
            md_tbl = _table_rows_to_markdown(rows)
            if md_tbl:
                blocks.append(md_tbl)

    if dump_images_dir is not None and seen_hashes is not None and exported_images is not None:
        for part in doc.part.related_parts.values():
            ctype = getattr(part, "content_type", "") or ""
            if not ctype.startswith("image/"):
                continue
            ext_hint = ctype.split("/", 1)[-1]
            _maybe_save_image(
                part.blob,
                ext_hint,
                dump_images_dir=dump_images_dir,
                min_image_px=min_image_px,
                seen_hashes=seen_hashes,
                source_rel=source_rel or path.name,
                location_label="DOCX 嵌入图片",
                exported_images=exported_images,
            )

    return "\n\n".join(blocks).strip()


def _extract_xml_a_t_text(element: object) -> str:
    """Fallback text extraction for SmartArt, charts, and non-textframe GraphicFrames."""
    runs = [
        (node.text or "").strip()
        for node in element.iter(DRAWINGML_T)
        if node.text and node.text.strip()
    ]
    return " ".join(runs).strip()


def _collect_pptx_shapes(
    shapes: object,
    *,
    title_shape_id: int | None,
    title_text: str,
    lines: list[str],
    seen_texts: set[str],
    dump_images_dir: Path | None,
    min_image_px: int,
    seen_hashes: set[str] | None,
    source_rel: str,
    slide_idx: int,
    exported_images: list[dict[str, object]] | None,
) -> None:
    """Recursively extract PPTX shapes in top-to-bottom, left-to-right visual order."""
    ordered = sorted(
        list(shapes),
        key=lambda s: (getattr(s, "top", 0) or 0, getattr(s, "left", 0) or 0),
    )
    for shape in ordered:
        if shape.shape_type == MSO_SHAPE_TYPE.GROUP:
            _collect_pptx_shapes(
                shape.shapes,
                title_shape_id=title_shape_id,
                title_text=title_text,
                lines=lines,
                seen_texts=seen_texts,
                dump_images_dir=dump_images_dir,
                min_image_px=min_image_px,
                seen_hashes=seen_hashes,
                source_rel=source_rel,
                slide_idx=slide_idx,
                exported_images=exported_images,
            )
            continue

        if shape.shape_type == MSO_SHAPE_TYPE.PICTURE:
            if dump_images_dir is not None and seen_hashes is not None and exported_images is not None:
                try:
                    img = shape.image
                    _maybe_save_image(
                        img.blob,
                        img.ext,
                        dump_images_dir=dump_images_dir,
                        min_image_px=min_image_px,
                        seen_hashes=seen_hashes,
                        source_rel=source_rel,
                        location_label=f"Slide {slide_idx}",
                        exported_images=exported_images,
                    )
                except (ValueError, AttributeError):
                    pass
            continue

        if title_shape_id is not None and shape.shape_id == title_shape_id:
            continue

        if shape.has_table:
            rows = [[cell.text for cell in row.cells] for row in shape.table.rows]
            md_tbl = _table_rows_to_markdown(rows)
            if md_tbl and md_tbl not in seen_texts:
                seen_texts.add(md_tbl)
                lines.append(md_tbl)
            continue

        if shape.has_text_frame:
            txt = shape.text_frame.text.strip()
            if txt and txt != title_text and txt not in seen_texts:
                seen_texts.add(txt)
                lines.append(txt)
            continue

        # Fallback for SmartArt / GraphicFrame / Charts
        xml_txt = _extract_xml_a_t_text(shape._element)
        if xml_txt and xml_txt != title_text and xml_txt not in seen_texts:
            seen_texts.add(xml_txt)
            lines.append(xml_txt)


def extract_pptx_text(
    path: Path,
    *,
    dump_images_dir: Path | None = None,
    min_image_px: int = 200,
    seen_hashes: set[str] | None = None,
    source_rel: str = "",
    exported_images: list[dict[str, object]] | None = None,
) -> str:
    """Extract slide titles, grouped shapes, tables, SmartArt XML text, and speaker notes."""
    prs = Presentation(str(path))
    slide_blocks: list[str] = []

    for idx, slide in enumerate(prs.slides, start=1):
        lines: list[str] = [f"### Slide {idx}"]
        seen_texts: set[str] = set()
        title_shape = slide.shapes.title
        title_shape_id = title_shape.shape_id if title_shape is not None else None
        title_text = ""
        if title_shape is not None and title_shape.has_text_frame:
            title_text = title_shape.text_frame.text.strip()
            if title_text:
                lines.append(f"**标题**：{title_text}")
                seen_texts.add(title_text)

        _collect_pptx_shapes(
            slide.shapes,
            title_shape_id=title_shape_id,
            title_text=title_text,
            lines=lines,
            seen_texts=seen_texts,
            dump_images_dir=dump_images_dir,
            min_image_px=min_image_px,
            seen_hashes=seen_hashes,
            source_rel=source_rel or path.name,
            slide_idx=idx,
            exported_images=exported_images,
        )

        if slide.has_notes_slide and slide.notes_slide.notes_text_frame is not None:
            notes = slide.notes_slide.notes_text_frame.text.strip()
            if notes:
                lines.append(f"> 演讲备注：{notes}")

        if len(lines) > 1:
            slide_blocks.append("\n\n".join(lines))

    return "\n\n".join(slide_blocks).strip()


def extract_pdf_text(
    path: Path,
    *,
    dump_images_dir: Path | None = None,
    min_image_px: int = 200,
    seen_hashes: set[str] | None = None,
    source_rel: str = "",
    exported_images: list[dict[str, object]] | None = None,
) -> tuple[str, list[int]]:
    """Extract PDF text and tables per page, marking image-only/scanned pages."""
    page_blocks: list[str] = []
    scanned_pages: list[int] = []

    with pymupdf.open(str(path)) as doc:
        for page_num, page in enumerate(doc, start=1):
            lines: list[str] = [f"### 第 {page_num} 页"]
            text = (page.get_text("text", sort=True) or "").strip()

            table_blocks: list[str] = []
            try:
                finder = page.find_tables()
                tables = getattr(finder, "tables", None) or []
            except (AttributeError, RuntimeError, ValueError):
                tables = []

            for tbl in tables:
                try:
                    raw_rows = tbl.extract() or []
                except (AttributeError, RuntimeError, ValueError):
                    continue
                if len(raw_rows) >= 2 and max(len(r) for r in raw_rows) >= 2:
                    str_rows = [[str(cell or "") for cell in row] for row in raw_rows]
                    md_tbl = _table_rows_to_markdown(str_rows)
                    if md_tbl:
                        table_blocks.append(md_tbl)

            if text:
                lines.append(text)
            if table_blocks:
                lines.append("#### 表格\n\n" + "\n\n".join(table_blocks))

            if not text and not table_blocks:
                scanned_pages.append(page_num)
                lines.append(f"> _（第 {page_num} 页无可选中文本，可能为纯图片/扫描页）_")

            if dump_images_dir is not None and seen_hashes is not None and exported_images is not None:
                for img_info in page.get_images(full=True):
                    xref = img_info[0]
                    try:
                        extracted = doc.extract_image(xref)
                    except (RuntimeError, ValueError):
                        continue
                    if not extracted or not extracted.get("image"):
                        continue
                    _maybe_save_image(
                        extracted["image"],
                        str(extracted.get("ext") or "png"),
                        dump_images_dir=dump_images_dir,
                        min_image_px=min_image_px,
                        seen_hashes=seen_hashes,
                        source_rel=source_rel or path.name,
                        location_label=f"第 {page_num} 页",
                        exported_images=exported_images,
                    )

            page_blocks.append("\n\n".join(lines))

    return "\n\n".join(page_blocks).strip(), scanned_pages


def _compute_sha256(path: Path) -> str:
    """Compute SHA-256 digest of a file in chunks."""
    hasher = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(65536)
            if not chunk:
                break
            hasher.update(chunk)
    return hasher.hexdigest()


def _mirror_output_rel(source_rel: str) -> str:
    """Map source relative path to 1:1 mirror Markdown path without same-stem collisions."""
    p = Path(source_rel)
    if p.suffix.lower() == ".md":
        return p.as_posix()
    return f"{p.as_posix()}.md"


def _extract_headings(markdown_text: str, max_headings: int = 6) -> list[str]:
    """Extract top-level headings (# / ##, fallback ###) outside fenced code blocks."""
    h12: list[str] = []
    h3: list[str] = []
    in_fence = False
    for raw_line in markdown_text.splitlines():
        stripped = raw_line.strip()
        if stripped.startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        m12 = re.match(r"^#{1,2}\s+(.+?)\s*#*\s*$", stripped)
        if m12:
            title = m12.group(1).strip()
            if title and title not in h12:
                h12.append(title)
            continue
        m3 = re.match(r"^###\s+(.+?)\s*#*\s*$", stripped)
        if m3:
            title = m3.group(1).strip()
            if title and title not in h3:
                h3.append(title)
    chosen = h12 if h12 else h3
    return chosen[:max_headings]


def _prune_empty_dirs(root_dir: Path, start_dir: Path) -> None:
    """Remove empty parent directories starting at start_dir up to root_dir (exclusive)."""
    cur = start_dir
    root_resolved = root_dir.resolve()
    while cur.resolve() != root_resolved:
        try:
            cur.rmdir()
        except OSError:
            break
        cur = cur.parent


def _load_manifest(manifest_path: Path) -> dict[str, dict[str, object]]:
    """Load previous mirror manifest, returning an empty mapping if missing or corrupt."""
    if not manifest_path.is_file():
        return {}
    try:
        payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return {}
    files = payload.get("files") if isinstance(payload, dict) else None
    if not isinstance(files, dict):
        return {}
    return {str(k): v for k, v in files.items() if isinstance(v, dict)}


def _save_manifest(manifest_path: Path, files_map: dict[str, dict[str, object]]) -> None:
    """Persist mirror manifest atomically as UTF-8 JSON."""
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {"version": 2, "files": files_map}
    manifest_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def _format_size_stat(char_count: int, line_count: int) -> str:
    char_label = f"{char_count / 1000:.1f}K" if char_count >= 1000 else f"{char_count}字"
    return f"{char_label} / {line_count}行"


def extract_materials(
    input_dir: Path,
    output_dir: Path = DEFAULT_OUTPUT_DIR,
    *,
    index_file: Path | None = None,
    force: bool = False,
    dump_images: bool = False,
    images_dir: Path | None = None,
    min_image_px: int = 200,
    single_output: Path | None = None,
) -> dict[str, object]:
    """Scan input_dir, incrementally sync 1:1 Markdown mirrors to output_dir, and write index_file."""
    input_dir = Path(input_dir)
    output_dir = Path(output_dir)
    resolved_index_file = Path(index_file) if index_file is not None else output_dir.parent / "_extracted_index.md"
    resolved_images_dir = (
        Path(images_dir) if images_dir is not None else output_dir.parent / "_extracted_images"
    ) if dump_images else None

    if not input_dir.exists():
        raise FileNotFoundError(f"输入目录不存在: {input_dir}")

    output_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = output_dir / MANIFEST_FILENAME
    prev_manifest = _load_manifest(manifest_path)

    all_files = [
        p
        for p in input_dir.rglob("*")
        if p.is_file()
        and not p.name.startswith("~$")
        and not p.name.startswith(".")
        and p.name != ".gitkeep"
    ]
    all_files.sort(key=lambda p: natural_sort_key(p.relative_to(input_dir).as_posix()))

    added: list[str] = []
    updated: list[str] = []
    unchanged: list[str] = []
    removed: list[str] = []
    processed: list[str] = []
    unsupported: list[str] = []
    failed: list[tuple[str, str]] = []
    scanned_pdf_pages: dict[str, list[int]] = {}
    exported_images: list[dict[str, object]] = []
    new_manifest: dict[str, dict[str, object]] = {}
    status_by_rel: dict[str, str] = {}
    seen_hashes: set[str] = set()

    for file_path in all_files:
        rel_path = file_path.relative_to(input_dir).as_posix()
        ext = file_path.suffix.lower()

        if ext in UNSUPPORTED_WARN_EXTS:
            unsupported.append(rel_path)
            continue
        if ext not in SUPPORTED_EXTS:
            continue

        sha256 = _compute_sha256(file_path)
        output_rel = _mirror_output_rel(rel_path)
        mirror_path = output_dir / output_rel
        prev = prev_manifest.get(rel_path)

        prev_images_raw = prev.get("exported_images", []) if prev else []
        prev_images = [img for img in prev_images_raw if isinstance(img, dict)] if isinstance(prev_images_raw, list) else []
        images_intact = (
            bool(prev.get("dumped_images"))
            and all(img.get("path") and Path(str(img["path"])).is_file() for img in prev_images)
        ) if prev else False

        cache_hit = (
            not force
            and prev is not None
            and prev.get("sha256") == sha256
            and prev.get("output_rel") == output_rel
            and mirror_path.is_file()
            and (not dump_images or images_intact)
        )

        if cache_hit and prev is not None:
            processed.append(rel_path)
            unchanged.append(rel_path)
            status_by_rel[rel_path] = "UNCHANGED"
            scanned_raw = prev.get("scanned_pages") or []
            scanned = [int(x) for x in scanned_raw] if isinstance(scanned_raw, list) else []
            if scanned:
                scanned_pdf_pages[rel_path] = scanned
            if dump_images and prev_images:
                exported_images.extend(prev_images)
                for img in prev_images:
                    fname = str(img.get("filename") or "")
                    if "_" in fname:
                        seen_hashes.add(fname.rsplit("_", 1)[-1].split(".")[0])
            new_manifest[rel_path] = prev
            continue

        file_images: list[dict[str, object]] = []
        scanned_pages: list[int] = []
        try:
            if ext in (".md", ".txt"):
                content = _read_text_with_fallback(file_path).strip()
            elif ext == ".docx":
                content = extract_docx_text(
                    file_path,
                    dump_images_dir=resolved_images_dir,
                    min_image_px=min_image_px,
                    seen_hashes=seen_hashes,
                    source_rel=rel_path,
                    exported_images=file_images,
                )
            elif ext == ".pptx":
                content = extract_pptx_text(
                    file_path,
                    dump_images_dir=resolved_images_dir,
                    min_image_px=min_image_px,
                    seen_hashes=seen_hashes,
                    source_rel=rel_path,
                    exported_images=file_images,
                )
            elif ext == ".pdf":
                content, scanned_pages = extract_pdf_text(
                    file_path,
                    dump_images_dir=resolved_images_dir,
                    min_image_px=min_image_px,
                    seen_hashes=seen_hashes,
                    source_rel=rel_path,
                    exported_images=file_images,
                )
                if scanned_pages:
                    scanned_pdf_pages[rel_path] = scanned_pages
            else:
                content = ""
        except (OSError, ValueError, KeyError, RuntimeError) as exc:
            failed.append((rel_path, str(exc)))
            continue

        body = content if content else "_（文件内容为空）_"
        mirror_text = body + "\n"
        mirror_path.parent.mkdir(parents=True, exist_ok=True)
        mirror_path.write_text(mirror_text, encoding="utf-8")

        stat = file_path.stat()
        headings = _extract_headings(mirror_text)
        char_count = len(mirror_text)
        line_count = len(mirror_text.splitlines())

        if prev is not None:
            old_out_rel = str(prev.get("output_rel") or "")
            if old_out_rel and old_out_rel != output_rel:
                old_mirror_path = output_dir / old_out_rel
                if old_mirror_path.is_file():
                    old_mirror_path.unlink()
                    _prune_empty_dirs(output_dir, old_mirror_path.parent)
            updated.append(rel_path)
            status_by_rel[rel_path] = "UPDATED"
        else:
            added.append(rel_path)
            status_by_rel[rel_path] = "ADDED"

        processed.append(rel_path)
        if dump_images and file_images:
            exported_images.extend(file_images)

        new_manifest[rel_path] = {
            "sha256": sha256,
            "size": stat.st_size,
            "mtime_ns": stat.st_mtime_ns,
            "output_rel": output_rel,
            "char_count": char_count,
            "line_count": line_count,
            "headings": headings,
            "scanned_pages": scanned_pages,
            "dumped_images": bool(dump_images),
            "exported_images": file_images if dump_images else [],
        }

    for old_rel, old_meta in prev_manifest.items():
        if old_rel in new_manifest:
            continue
        if any(f_rel == old_rel for f_rel, _ in failed):
            new_manifest[old_rel] = old_meta
            continue
        old_out_rel = str(old_meta.get("output_rel") or "")
        if old_out_rel:
            old_mirror_path = output_dir / old_out_rel
            if old_mirror_path.is_file():
                old_mirror_path.unlink()
                _prune_empty_dirs(output_dir, old_mirror_path.parent)
        removed.append(old_rel)

    _save_manifest(manifest_path, new_manifest)

    mirror_root_label = output_dir.name
    index_lines = [
        f"# 原始工作材料镜像索引（{resolved_index_file.name}）",
        "",
        f"> 扫描目录：`{input_dir}`",
        f"> 镜像目录：`{output_dir}`",
        (
            f"> 同步结果：新增 {len(added)} | 更新 {len(updated)} | 未变跳过 {len(unchanged)} | "
            f"已清理 {len(removed)} | 待转换旧格式 {len(unsupported)} | 失败 {len(failed)} | "
            f"导出大图 {len(exported_images)} 张"
        ),
        "",
        "## 本次同步变更摘要",
        "",
    ]
    if added or updated or removed:
        if added:
            index_lines.append("### 新增（ADDED）")
            for rel in added:
                out_rel = new_manifest[rel]["output_rel"]
                index_lines.append(f"- `{rel}` -> `{mirror_root_label}/{out_rel}`")
            index_lines.append("")
        if updated:
            index_lines.append("### 更新（UPDATED）")
            for rel in updated:
                out_rel = new_manifest[rel]["output_rel"]
                index_lines.append(f"- `{rel}` -> `{mirror_root_label}/{out_rel}`")
            index_lines.append("")
        if removed:
            index_lines.append("### 已清理过期镜像（REMOVED）")
            for rel in removed:
                index_lines.append(f"- `{rel}`")
            index_lines.append("")
    else:
        index_lines.append("- 本次无新增、修改或删除文件，所有镜像均为最新状态（`UNCHANGED`）。")
        index_lines.append("")

    index_lines.extend([
        "## 全量镜像文件目录",
        "",
        "| 源文件 | 镜像文件 | 状态 | 字数 / 行数 | 标题目录摘录 | 提示 |",
        "| :--- | :--- | :---: | :---: | :--- | :--- |",
    ])
    for rel in processed:
        meta = new_manifest[rel]
        out_rel = str(meta.get("output_rel") or "")
        sync_status = status_by_rel.get(rel, "UNCHANGED")
        size_stat = _format_size_stat(int(meta.get("char_count") or 0), int(meta.get("line_count") or 0))
        headings_list = [str(h) for h in (meta.get("headings") or [])]
        headings_str = " ; ".join(headings_list) if headings_list else "-"
        scanned = meta.get("scanned_pages") or []
        hint_str = f"第 {', '.join(str(p) for p in scanned)} 页无文本" if scanned else "-"
        index_lines.append(
            f"| `{_escape_md_cell(rel)}` | `{_escape_md_cell(mirror_root_label + '/' + out_rel)}` | "
            f"`{sync_status}` | `{size_stat}` | {_escape_md_cell(headings_str)} | {_escape_md_cell(hint_str)} |"
        )
    index_lines.append("")

    if unsupported:
        index_lines.append("## 待手动另存为新版格式的文件")
        for rel in unsupported:
            index_lines.append(f"- `{rel}`（请在 Word / PowerPoint / WPS 中另存为 `.docx` 或 `.pptx` 后重新抽取）")
        index_lines.append("")

    if scanned_pdf_pages:
        index_lines.append("## 检测到纯图片 / 扫描页的 PDF")
        for rel, pages in scanned_pdf_pages.items():
            page_str = ", ".join(str(p) for p in pages)
            index_lines.append(f"- `{rel}`：第 {page_str} 页无可选中文本（如需提取其中图表数据，可按需人工查看或针对该页视觉读取）")
        index_lines.append("")

    if failed:
        index_lines.append("## 解析失败文件")
        for rel, err in failed:
            index_lines.append(f"- `{rel}`：{err}")
        index_lines.append("")

    if dump_images and exported_images:
        index_lines.append("## 导出的大图清单（按需挑选识别）")
        index_lines.append("")
        index_lines.append("| 图片文件 | 来源文档 | 位置 | 尺寸(px) |")
        index_lines.append("| --- | --- | --- | --- |")
        for img in exported_images:
            index_lines.append(
                f"| `{img['filename']}` | `{img['source']}` | {img['location']} | {img['width']}x{img['height']} |"
            )
        index_lines.append("")

    resolved_index_file.parent.mkdir(parents=True, exist_ok=True)
    resolved_index_file.write_text("\n".join(index_lines), encoding="utf-8")

    resolved_single_output: Path | None = None
    if single_output is not None:
        resolved_single_output = Path(single_output)
        sections: list[str] = []
        for rel in processed:
            out_rel = str(new_manifest[rel]["output_rel"])
            mirror_text = (output_dir / out_rel).read_text(encoding="utf-8").strip()
            sections.append(f"## 来源文件：{rel}\n\n{mirror_text}")
        combined_lines = [
            f"# 原始工作材料单文件汇总（{resolved_single_output.name}）",
            "",
            f"> 扫描目录：`{input_dir}` | 共 {len(processed)} 个文件",
            "",
        ]
        if sections:
            combined_lines.extend(["---", "", "\n\n---\n\n".join(sections), ""])
        resolved_single_output.parent.mkdir(parents=True, exist_ok=True)
        resolved_single_output.write_text("\n".join(combined_lines), encoding="utf-8")

    return {
        "input_dir": str(input_dir),
        "output_dir": str(output_dir),
        "index_file": str(resolved_index_file),
        "added": added,
        "updated": updated,
        "unchanged": unchanged,
        "removed": removed,
        "processed": processed,
        "unsupported": unsupported,
        "failed": failed,
        "scanned_pdf_pages": scanned_pdf_pages,
        "exported_images": exported_images,
        "single_output": str(resolved_single_output) if resolved_single_output else None,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="将 01_raw_materials 增量镜像为 1:1 纯文本 Markdown 目录与索引。")
    parser.add_argument("--input-dir", default=str(DEFAULT_INPUT_DIR), help="原始材料目录")
    parser.add_argument("--output-dir", default=str(DEFAULT_OUTPUT_DIR), help="1:1 镜像输出目录")
    parser.add_argument("--index-file", default=None, help="目录索引 Markdown 路径（默认与镜像目录同级的 _extracted_index.md）")
    parser.add_argument("--force", action="store_true", help="忽略增量缓存，强制全量重新解析所有文件")
    parser.add_argument("--single-output", default=None, help="可选：额外导出兼容单文件汇总 Markdown 路径")
    parser.add_argument("--dump-images", action="store_true", help="可选：导出过滤小图标后的大尺寸图片供按需视觉查看")
    parser.add_argument("--images-dir", default=None, help="大图导出目录（默认输出到镜像目录同级的 _extracted_images）")
    parser.add_argument("--min-image-px", type=int, default=200, help="过滤小图标的长边最小像素阈值（默认 200）")
    args = parser.parse_args(argv)

    try:
        summary = extract_materials(
            Path(args.input_dir),
            Path(args.output_dir),
            index_file=Path(args.index_file) if args.index_file else None,
            force=args.force,
            dump_images=args.dump_images,
            images_dir=Path(args.images_dir) if args.images_dir else None,
            min_image_px=args.min_image_px,
            single_output=Path(args.single_output) if args.single_output else None,
        )
    except FileNotFoundError as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 1

    print(
        f"镜像同步完成: 新增 {len(summary['added'])}, "
        f"更新 {len(summary['updated'])}, "
        f"未变 {len(summary['unchanged'])}, "
        f"清理 {len(summary['removed'])}, "
        f"待转换 {len(summary['unsupported'])}, "
        f"失败 {len(summary['failed'])}, "
        f"导出大图 {len(summary['exported_images'])} 张 -> {summary['index_file']}"
    )
    for rel in summary["unsupported"]:
        print(f"  [WARN] 暂不支持直接解析旧二进制格式，请另存为 .docx/.pptx: {rel}")
    for rel, pages in summary["scanned_pdf_pages"].items():
        print(f"  [INFO] PDF 扫描/纯图页提示 {rel}: 第 {pages} 页无可选中文本")
    for rel, err in summary["failed"]:
        print(f"  [ERROR] 解析失败 {rel}: {err}", file=sys.stderr)

    return 0


if __name__ == "__main__":
    sys.exit(main())
