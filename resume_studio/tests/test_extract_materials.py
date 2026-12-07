import io
import pathlib
import sys
import tempfile
import unittest

import pymupdf
from docx import Document
from PIL import Image
from pptx import Presentation
from pptx.util import Inches

SCRIPTS_DIR = pathlib.Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import extract_materials as em  # noqa: E402


class ExtractMaterialsTests(unittest.TestCase):
    def _build_sample_raw_dir(self, raw_dir: pathlib.Path) -> None:
        # 1. Markdown & GB18030 txt
        (raw_dir / "10_notes.md").write_text("# 项目复盘\n完成了 Agent 评测集建设。", encoding="utf-8")
        (raw_dir / "2_summary.txt").write_bytes("中文GB18030文本：核心任务可用率 89%。".encode("gb18030"))

        # 2. Word .docx with heading + paragraph + table
        doc = Document()
        doc.add_heading("AI 平台重构", level=1)
        doc.add_paragraph("负责多轮对话路由策略与 Badcase 治理。")
        tbl = doc.add_table(rows=2, cols=2)
        tbl.cell(0, 0).text = "指标"
        tbl.cell(0, 1).text = "结果"
        tbl.cell(1, 0).text = "任务可用率"
        tbl.cell(1, 1).text = "71% -> 89%"
        doc.save(str(raw_dir / "work.docx"))

        # 3. PowerPoint .pptx with title, body, group shape, table, speaker notes, large image & small icon
        prs = Presentation()
        slide = prs.slides.add_slide(prs.slide_layouts[1])
        slide.shapes.title.text = "端侧多模态规划"
        slide.placeholders[1].text = "定义端云协同触发阈值"

        grp = slide.shapes.add_group_shape()
        tb = grp.shapes.add_textbox(Inches(1), Inches(2), Inches(3), Inches(0.8))
        tb.text_frame.text = "组合框内策略文本：动态路由降延迟"

        tbl_shape = slide.shapes.add_table(2, 2, Inches(1), Inches(3), Inches(4), Inches(1.5))
        tbl_shape.table.cell(0, 0).text = "延迟"
        tbl_shape.table.cell(0, 1).text = "优化目标"
        tbl_shape.table.cell(1, 0).text = "首响"
        tbl_shape.table.cell(1, 1).text = "< 400ms"
        slide.notes_slide.notes_text_frame.text = "这是内部评审备注内容"

        large_buf = io.BytesIO()
        Image.new("RGB", (300, 300), color="blue").save(large_buf, format="PNG")
        large_buf.seek(0)
        slide.shapes.add_picture(large_buf, Inches(5), Inches(1))

        icon_buf = io.BytesIO()
        Image.new("RGB", (32, 32), color="green").save(icon_buf, format="PNG")
        icon_buf.seek(0)
        slide.shapes.add_picture(icon_buf, Inches(6), Inches(1))

        prs.save(str(raw_dir / "deck.pptx"))

        # 4. Real 2-page PDF: page 1 with Chinese text, page 2 image-only (scanned page)
        pdf_doc = pymupdf.open()
        p1 = pdf_doc.new_page()
        p1.insert_text((72, 72), "AI PM Summary: 800 eval cases, 89% pass rate", fontsize=12)
        p2 = pdf_doc.new_page()
        scan_buf = io.BytesIO()
        Image.new("RGB", (260, 260), color="red").save(scan_buf, format="PNG")
        p2.insert_image(pymupdf.Rect(72, 72, 300, 300), stream=scan_buf.getvalue())
        pdf_doc.save(str(raw_dir / "report.pdf"))
        pdf_doc.close()

        # 5. Lock file and legacy binary files
        (raw_dir / "~$locked.docx").write_text("temp lock", encoding="utf-8")
        (raw_dir / "legacy.doc").write_text("binary", encoding="utf-8")
        (raw_dir / "legacy.ppt").write_text("binary", encoding="utf-8")

    def test_initial_mirror_extraction_and_index_without_dumping_images(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            raw_dir = root / "01_raw"
            raw_dir.mkdir()
            mirror_dir = root / "02_base" / "_extracted"
            index_md = root / "02_base" / "_extracted_index.md"
            self._build_sample_raw_dir(raw_dir)

            summary = em.extract_materials(raw_dir, mirror_dir, index_file=index_md)
            expected_files = ["2_summary.txt", "10_notes.md", "deck.pptx", "report.pdf", "work.docx"]
            self.assertEqual(summary["processed"], expected_files)
            self.assertEqual(summary["added"], expected_files)
            self.assertEqual(summary["updated"], [])
            self.assertEqual(summary["unchanged"], [])
            self.assertEqual(summary["removed"], [])
            self.assertEqual(summary["unsupported"], ["legacy.doc", "legacy.ppt"])
            self.assertEqual(summary["failed"], [])
            self.assertEqual(summary["scanned_pdf_pages"], {"report.pdf": [2]})
            self.assertEqual(summary["exported_images"], [])
            self.assertFalse((root / "02_base" / "_extracted_images").exists())
            self.assertTrue((mirror_dir / ".manifest.json").is_file())

            notes_text = (mirror_dir / "10_notes.md").read_text(encoding="utf-8")
            txt_text = (mirror_dir / "2_summary.txt.md").read_text(encoding="utf-8")
            docx_text = (mirror_dir / "work.docx.md").read_text(encoding="utf-8")
            pptx_text = (mirror_dir / "deck.pptx.md").read_text(encoding="utf-8")
            pdf_text = (mirror_dir / "report.pdf.md").read_text(encoding="utf-8")

            self.assertIn("项目复盘", notes_text)
            self.assertIn("中文GB18030文本", txt_text)
            self.assertIn("# AI 平台重构", docx_text)
            self.assertIn("| 任务可用率 | 71% -> 89% |", docx_text)
            self.assertIn("**标题**：端侧多模态规划", pptx_text)
            self.assertIn("组合框内策略文本：动态路由降延迟", pptx_text)
            self.assertIn("> 演讲备注：这是内部评审备注内容", pptx_text)
            self.assertIn("AI PM Summary: 800 eval cases", pdf_text)
            self.assertIn("第 2 页无可选中文本", pdf_text)

            index_text = index_md.read_text(encoding="utf-8")
            self.assertIn("新增 5 | 更新 0 | 未变跳过 0 | 已清理 0", index_text)
            self.assertIn("legacy.doc", index_text)
            self.assertIn("第 2 页无可选中文本", index_text)
            self.assertNotIn("temp lock", index_text)

    def test_incremental_sync_unchanged_update_add_remove_and_prune_empty_dirs(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            raw_dir = root / "01_raw"
            raw_dir.mkdir()
            mirror_dir = root / "02_base" / "_extracted"
            index_md = root / "02_base" / "_extracted_index.md"
            self._build_sample_raw_dir(raw_dir)

            # Run 1: initial sync
            em.extract_materials(raw_dir, mirror_dir, index_file=index_md)
            docx_mirror = mirror_dir / "work.docx.md"
            mtime_before = docx_mirror.stat().st_mtime_ns

            # Run 2: no changes -> all unchanged, file not rewritten
            s2 = em.extract_materials(raw_dir, mirror_dir, index_file=index_md)
            self.assertEqual(s2["added"], [])
            self.assertEqual(s2["updated"], [])
            self.assertEqual(len(s2["unchanged"]), 5)
            self.assertEqual(docx_mirror.stat().st_mtime_ns, mtime_before)

            # Run 3: update 10_notes.md, add nested/dir/extra.md, remove 2_summary.txt
            (raw_dir / "10_notes.md").write_text("# 项目复盘\n补充 Prompt 调优。", encoding="utf-8")
            nested_file = raw_dir / "nested" / "dir" / "extra.md"
            nested_file.parent.mkdir(parents=True)
            nested_file.write_text("# 专题补充\nRAG 切片策略。", encoding="utf-8")
            (raw_dir / "2_summary.txt").unlink()

            s3 = em.extract_materials(raw_dir, mirror_dir, index_file=index_md)
            self.assertEqual(s3["added"], ["nested/dir/extra.md"])
            self.assertEqual(s3["updated"], ["10_notes.md"])
            self.assertEqual(s3["unchanged"], ["deck.pptx", "report.pdf", "work.docx"])
            self.assertEqual(s3["removed"], ["2_summary.txt"])
            self.assertFalse((mirror_dir / "2_summary.txt.md").exists())
            self.assertTrue((mirror_dir / "nested" / "dir" / "extra.md").is_file())
            self.assertIn("补充 Prompt 调优", (mirror_dir / "10_notes.md").read_text(encoding="utf-8"))

            # Run 4: remove nested file -> mirror and empty nested dirs cleaned
            nested_file.unlink()
            s4 = em.extract_materials(raw_dir, mirror_dir, index_file=index_md)
            self.assertEqual(s4["removed"], ["nested/dir/extra.md"])
            self.assertFalse((mirror_dir / "nested").exists())

    def test_same_stem_md_and_pdf_do_not_collide_and_force_reextracts(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            raw_dir = root / "01_raw"
            raw_dir.mkdir()
            mirror_dir = root / "02_base" / "_extracted"
            index_md = root / "02_base" / "_extracted_index.md"
            self._build_sample_raw_dir(raw_dir)
            (raw_dir / "report.md").write_text("# 同名 Markdown 报告\nMD 独立内容。", encoding="utf-8")

            em.extract_materials(raw_dir, mirror_dir, index_file=index_md)
            self.assertIn("MD 独立内容", (mirror_dir / "report.md").read_text(encoding="utf-8"))
            self.assertIn("AI PM Summary", (mirror_dir / "report.pdf.md").read_text(encoding="utf-8"))

            forced = em.extract_materials(raw_dir, mirror_dir, index_file=index_md, force=True)
            self.assertEqual(forced["unchanged"], [])
            self.assertEqual(len(forced["updated"]), 6)

    def test_dump_images_after_cached_run_and_single_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            raw_dir = root / "01_raw"
            raw_dir.mkdir()
            mirror_dir = root / "02_base" / "_extracted"
            index_md = root / "02_base" / "_extracted_index.md"
            single_md = root / "02_base" / "_single_debug.md"
            self._build_sample_raw_dir(raw_dir)

            # Cached run first without images
            em.extract_materials(raw_dir, mirror_dir, index_file=index_md)
            # Second run with dump_images=True should not skip image extraction
            summary = em.extract_materials(
                raw_dir,
                mirror_dir,
                index_file=index_md,
                dump_images=True,
                min_image_px=200,
                single_output=single_md,
            )
            exported = summary["exported_images"]
            # deck.pptx 300x300 + report.pdf 260x260 = 2 large images; 32x32 icon filtered out
            self.assertEqual(len(exported), 2)
            dims = sorted((img["width"], img["height"]) for img in exported)
            self.assertEqual(dims, [(260, 260), (300, 300)])
            for img in exported:
                self.assertTrue(pathlib.Path(img["path"]).is_file())

            index_text = index_md.read_text(encoding="utf-8")
            self.assertIn("## 导出的大图清单", index_text)
            self.assertIn("300x300", index_text)
            self.assertIn("260x260", index_text)

            single_text = single_md.read_text(encoding="utf-8")
            self.assertIn("## 来源文件：10_notes.md", single_text)
            self.assertIn("AI PM Summary: 800 eval cases", single_text)


if __name__ == "__main__":
    unittest.main()
