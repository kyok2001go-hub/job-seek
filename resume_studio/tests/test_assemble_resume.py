import json
import pathlib
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from docx import Document

SCRIPTS_DIR = pathlib.Path(__file__).resolve().parents[1] / "scripts"
PROMPTS_DIR = pathlib.Path(__file__).resolve().parents[1] / "03_prompts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import assemble_resume as ar  # noqa: E402


SAMPLE_PAYLOAD = {
    "job_id": "a444988f8f3f7c6e",
    "target_role": "AI 产品经理",
    "work_experiences": [
        {
            "company": "星辰智能科技有限公司",
            "role": "高级 AI 产品经理",
            "period": "2023.06 - 2026.02",
            "summary": "负责企业级智能体平台从 0 到 1 规划与核心工作流落地。",
            "bullets": [
                "**评测体系建设**：构建覆盖 5 类高频场景的 800 条黄金评测集，推动核心任务可用率由 71% 提升至 89%（内测口径）。",
                "**RAG 检索治理**：联合算法设计切片与重排策略，将长文档问答首答准确率提升至 86%（评测集口径）。",
            ],
        },
        {
            "company": "示例SaaS科技有限公司",
            "role": "产品经理",
            "period": "2020.07 - 2021.07",
            "summary": "负责知识商品与 AI 互动课业务线产品规划与迭代。",
            "bullets": [
                "**AI 互动课探索**：完成互动课场景设计与工具化落地，累计支持 30+ 期每周小迭代优化。",
            ],
        },
    ],
    "project_experiences": [
        {
            "name": "企业内部研发提效 Agent",
            "role": "产品负责人",
            "period": "2025.01 - 2025.10",
            "summary": "",
            "bullets": [
                "**工作流编排**：打通需求评审到单测生成链路，单次用例编写耗时下降 35%（试点团队口径）。",
            ],
        }
    ],
}


class AssembleResumeTests(unittest.TestCase):
    def test_split_bullet_runs_and_markdown_parser(self):
        segs = ar.split_bullet_runs("**评测体系**：构建 **800 条** 黄金评测集。")
        self.assertEqual(
            segs,
            [("评测体系", True), ("：构建 ", False), ("800 条", True), (" 黄金评测集。", False)],
        )

        md = """
## 工作经历
### 测试公司 | 2024.01 - 2025.12 | AI PM
负责智能体产品规划。
- **核心成果**：实现上线闭环。

## 项目经历
### 多模态评测台 | 2025.03 - 2025.09 | 负责人
- **评测集**：覆盖 500 条样本。
"""
        parsed = ar.parse_markdown_experience(md)
        self.assertEqual(len(parsed["work_experiences"]), 1)
        self.assertEqual(parsed["work_experiences"][0]["company"], "测试公司")
        self.assertEqual(parsed["work_experiences"][0]["bullets"], ["**核心成果**：实现上线闭环。"])
        self.assertEqual(len(parsed["project_experiences"]), 1)
        self.assertEqual(parsed["project_experiences"][0]["name"], "多模态评测台")

    def test_placeholder_mode_body_and_table_injection(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            tpl_path = root / "tpl.docx"
            inp_path = root / "exp.json"
            out_path = root / "out.docx"

            doc = Document()
            doc.add_paragraph("姓名：测试候选人 | 电话：13800000000")
            tbl = doc.add_table(rows=1, cols=2)
            tbl.cell(0, 0).text = "工作经历"
            tbl.cell(0, 1).text = "{{WORK_EXPERIENCE}}"
            doc.add_paragraph("项目经历")
            doc.add_paragraph("{{PROJECT_EXPERIENCE}}")
            doc.add_paragraph("教育经历：本科")
            doc.save(str(tpl_path))

            inp_path.write_text(json.dumps(SAMPLE_PAYLOAD, ensure_ascii=False), encoding="utf-8")
            info = ar.assemble_docx(inp_path, tpl_path, out_path)
            self.assertEqual(info["mode"], "placeholder")

            res_doc = Document(str(out_path))
            table_texts = "\n".join(p.text for p in res_doc.tables[0].cell(0, 1).paragraphs)
            body_texts = "\n".join(p.text for p in res_doc.paragraphs)
            self.assertIn("星辰智能科技有限公司", table_texts)
            self.assertNotIn("{{WORK_EXPERIENCE}}", table_texts)
            self.assertIn("企业内部研发提效 Agent", body_texts)
            self.assertNotIn("{{PROJECT_EXPERIENCE}}", body_texts)
            self.assertIn("教育经历：本科", body_texts)
            self.assertNotIn("**", table_texts + body_texts)

    def test_auto_region_mode_preserves_drawings_and_education_in_real_template(self):
        real_tpl = PROMPTS_DIR / "resume_template.docx"
        if not real_tpl.is_file():
            self.skipTest("真实模板 resume_template.docx 尚未就位")

        orig_doc = Document(str(real_tpl))
        orig_header = ar._paragraph_all_text(orig_doc.paragraphs[0]._p).strip()
        orig_drawings = ar._extract_drawing_runs(orig_doc.element.body[0])

        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            inp_path = root / "exp.json"
            out_path = root / "real_out.docx"
            inp_path.write_text(json.dumps(SAMPLE_PAYLOAD, ensure_ascii=False), encoding="utf-8")

            info = ar.assemble_docx(inp_path, real_tpl, out_path)
            self.assertEqual(info["mode"], "auto_region")

            res_doc = Document(str(out_path))
            first_p = res_doc.element.body[0]
            drawings = ar._extract_drawing_runs(first_p)
            self.assertEqual(len(drawings), len(orig_drawings))

            all_xml_text = "".join(ar._paragraph_all_text(p._p) for p in res_doc.paragraphs)
            if orig_header:
                self.assertIn(orig_header[:4], all_xml_text)
            self.assertIn("工作经历", all_xml_text)
            if orig_doc.paragraphs[1]._p is not None and ar._paragraph_plain_text(orig_doc.element.body[1]).strip() in ("", "工作经历", "工作经验"):
                self.assertIn("工作经历", ar._paragraph_all_text(res_doc.element.body[1]))
                self.assertIn("项目经历", all_xml_text)
            self.assertIn("教育经历", all_xml_text)
            self.assertIn("星辰智能科技有限公司", all_xml_text)
            self.assertIn("示例SaaS科技有限公司", all_xml_text)
            self.assertIn("企业内部研发提效 Agent", all_xml_text)
            self.assertNotIn("**", all_xml_text)

            doc_pr_ids = [
                el.get("id")
                for el in res_doc.element.body.iter()
                if ar._local_name(el.tag) == "docPr" and el.get("id") is not None
            ]
            self.assertEqual(len(doc_pr_ids), len(set(doc_pr_ids)))

    def test_cli_over_page_returns_exit_code_2_with_mocked_word_com(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            tpl_path = root / "tpl.docx"
            inp_path = root / "exp.json"
            out_docx = root / "out.docx"

            doc = Document()
            doc.add_paragraph("{{EXPERIENCE_BLOCK}}")
            doc.save(str(tpl_path))
            inp_path.write_text(json.dumps(SAMPLE_PAYLOAD, ensure_ascii=False), encoding="utf-8")

            fake_proc = subprocess.CompletedProcess(args=["powershell"], returncode=0, stdout="PAGE_COUNT=2\n", stderr="")
            with mock.patch.object(ar.subprocess, "run", return_value=fake_proc):
                rc = ar.main([
                    "--input", str(inp_path),
                    "--template", str(tpl_path),
                    "--output-docx", str(out_docx),
                    "--max-pages", "1",
                    "--json-result",
                ])
            self.assertEqual(rc, 2)
            self.assertTrue(out_docx.is_file())

    def test_header_and_summary_have_keep_next_preventing_orphan_headings(self):
        from docx.oxml.ns import qn

        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            tpl_path = root / "tpl.docx"
            inp_path = root / "exp.json"
            out_path = root / "out.docx"

            doc = Document()
            doc.add_paragraph("{{EXPERIENCE_BLOCK}}")
            doc.save(str(tpl_path))
            inp_path.write_text(json.dumps(SAMPLE_PAYLOAD, ensure_ascii=False), encoding="utf-8")

            ar.assemble_docx(inp_path, tpl_path, out_path)
            res_doc = Document(str(out_path))

            header_p = next(p for p in res_doc.paragraphs if "星辰智能科技有限公司" in p.text)
            summary_p = next(p for p in res_doc.paragraphs if "负责企业级智能体平台" in p.text)
            last_bullet_p = next(p for p in res_doc.paragraphs if "单次用例编写耗时下降" in p.text)

            self.assertIsNotNone(header_p._p.find(f"{qn('w:pPr')}/{qn('w:keepNext')}"))
            self.assertIsNotNone(summary_p._p.find(f"{qn('w:pPr')}/{qn('w:keepNext')}"))
            self.assertIsNone(summary_p._p.find(f"{qn('w:pPr')}/{qn('w:numPr')}"))
            self.assertIsNone(last_bullet_p._p.find(f"{qn('w:pPr')}/{qn('w:keepNext')}"))

    def test_detect_pdf_widow_lines_flags_short_tail_and_passes_full_tail(self):
        import pymupdf

        with tempfile.TemporaryDirectory() as tmp:
            pdf_path = pathlib.Path(tmp) / "widow_test.pdf"
            doc = pymupdf.open()
            page = doc.new_page(width=595, height=842)
            # Simulated wrapped bullet whose first line reaches near right margin and tail has only 2 chars
            page.insert_text((30, 80), "A" * 80, fontsize=10.5)
            page.insert_text((40, 96), "40%.", fontsize=10.5)
            # Simulated wrapped paragraph with a healthy tail (>= 4 chars)
            page.insert_text((30, 140), "B" * 80, fontsize=10.5)
            page.insert_text((40, 156), "healthy tail line.", fontsize=10.5)
            doc.save(str(pdf_path))
            doc.close()

            widows = ar.detect_pdf_widow_lines(pdf_path, min_tail_chars=4)
            self.assertEqual(len(widows), 1)
            self.assertEqual(widows[0]["tail_chars"], 3)
            self.assertEqual(widows[0]["last_line"], "40%.")

    def test_format_header_tagline_breaks_at_punctuation_without_splitting_words(self):
        t = "9年AI与互联网产品经验，专注多模态AIGC与Agent交互、用户增长与AI Coding全栈0-1"
        formatted = ar._format_header_tagline_lines(t)
        self.assertIn("\n", formatted)
        line1, line2 = formatted.split("\n", 1)
        self.assertTrue(line1.endswith(("，", "、")))
        self.assertNotIn("交\n互", formatted)
        # Short tagline stays on one line
        short_t = "9年AI产品经验，专注Agent落地"
        self.assertEqual(ar._format_header_tagline_lines(short_t), short_t)

    def test_export_pdf_to_single_image_stitches_seamlessly(self):
        import pymupdf
        from PIL import Image

        with tempfile.TemporaryDirectory() as tmp:
            pdf_path = pathlib.Path(tmp) / "two_page.pdf"
            img_path = pathlib.Path(tmp) / "two_page.png"
            doc = pymupdf.open()
            p1 = doc.new_page(width=595, height=842)
            p1.insert_text((50, 80), "Page 1 Header", fontsize=14)
            p1.insert_text((50, 400), "Page 1 Bottom Content", fontsize=12)
            p2 = doc.new_page(width=595, height=842)
            p2.insert_text((50, 90), "Page 2 Top Content", fontsize=12)
            p2.insert_text((50, 260), "Page 2 End", fontsize=12)
            doc.save(str(pdf_path))
            doc.close()

            out = ar.export_pdf_to_single_image(pdf_path, img_path, dpi=150)
            self.assertTrue(out.is_file())
            with Image.open(out) as stitched:
                w, h = stitched.size
                # Default mode preserves full 2 pages at 150 DPI (~3508px) + 2px subtle divider
                self.assertGreater(w, 1000)
                self.assertGreater(h, 3400)

    def test_verify_pdf_ats_text_passes_on_clean_pdf(self):
        import pymupdf

        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            pdf_path = root / "clean.pdf"
            doc = pymupdf.open()
            page = doc.new_page()
            # Insert ASCII keywords and company-like text (note: default Helvetica only renders ASCII reliably)
            page.insert_text(
                (72, 72),
                "Company: StarTech\nRAG Workflow Agent 800\n",
            )
            doc.save(str(pdf_path))
            doc.close()

            payload = {
                "work_experiences": [
                    {
                        "company": "StarTech",
                        "role": "AI PM",
                        "period": "2023 - 2026",
                        "summary": "",
                        "bullets": ["Built RAG and Workflow Agent with 800 cases."],
                    }
                ],
                "project_experiences": [],
            }
            res = ar.verify_pdf_ats_text(pdf_path, payload, expected_keywords=["RAG", "Workflow", "UnusedTerm"])
            self.assertTrue(res["checked"])
            self.assertTrue(res["ok"])
            self.assertEqual(res["garbled_count"], 0)
            self.assertEqual(res["missing_companies"], [])
            self.assertEqual(res["missing_keywords_in_pdf"], [])

    def test_verify_pdf_ats_text_detects_empty_pdf_and_missing_keywords(self):
        import pymupdf

        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            empty_pdf = root / "empty.pdf"
            doc = pymupdf.open()
            doc.new_page()
            doc.save(str(empty_pdf))
            doc.close()

            res_empty = ar.verify_pdf_ats_text(empty_pdf, SAMPLE_PAYLOAD, expected_keywords=["RAG"])
            self.assertTrue(res_empty["checked"])
            self.assertFalse(res_empty["ok"])
            self.assertEqual(res_empty["page_text_lengths"], [0])

            broken_pdf = root / "broken.pdf"
            doc2 = pymupdf.open()
            p2 = doc2.new_page()
            p2.insert_text((72, 72), "Company: StarTech\nWork flow broken\n")
            doc2.save(str(broken_pdf))
            doc2.close()

            payload = {
                "work_experiences": [
                    {
                        "company": "StarTech",
                        "role": "AI PM",
                        "period": "2023 - 2026",
                        "summary": "",
                        "bullets": ["Built Workflow and RAG pipeline."],
                    }
                ],
                "project_experiences": [],
            }
            res_broken = ar.verify_pdf_ats_text(broken_pdf, payload, expected_keywords=["Workflow", "RAG"])
            self.assertFalse(res_broken["ok"])
            self.assertIn("Workflow", res_broken["missing_keywords_in_pdf"])
            self.assertIn("RAG", res_broken["missing_keywords_in_pdf"])

    def test_cli_strict_ats_returns_exit_code_3_when_ats_check_fails(self):
        import pymupdf

        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            tpl_path = root / "tpl.docx"
            inp_path = root / "exp.json"
            out_docx = root / "out.docx"
            out_pdf = root / "out.pdf"

            doc = Document()
            doc.add_paragraph("{{EXPERIENCE_BLOCK}}")
            doc.save(str(tpl_path))
            inp_path.write_text(json.dumps(SAMPLE_PAYLOAD, ensure_ascii=False), encoding="utf-8")

            # Create an empty PDF to simulate unextractable text layer
            pdf = pymupdf.open()
            pdf.new_page()
            pdf.save(str(out_pdf))
            pdf.close()

            fake_proc = subprocess.CompletedProcess(args=["powershell"], returncode=0, stdout="PAGE_COUNT=1\n", stderr="")
            with mock.patch.object(ar.subprocess, "run", return_value=fake_proc):
                rc3 = ar.main([
                    "--input", str(inp_path),
                    "--template", str(tpl_path),
                    "--output-docx", str(out_docx),
                    "--output-pdf", str(out_pdf),
                    "--max-pages", "2",
                    "--strict-ats",
                    "--json-result",
                ])
            self.assertEqual(rc3, 3)

            # over_page (exit 2) takes precedence over strict-ats (exit 3)
            fake_proc_over = subprocess.CompletedProcess(args=["powershell"], returncode=0, stdout="PAGE_COUNT=3\n", stderr="")
            with mock.patch.object(ar.subprocess, "run", return_value=fake_proc_over):
                rc2 = ar.main([
                    "--input", str(inp_path),
                    "--template", str(tpl_path),
                    "--output-docx", str(out_docx),
                    "--output-pdf", str(out_pdf),
                    "--max-pages", "2",
                    "--strict-ats",
                    "--json-result",
                ])
            self.assertEqual(rc2, 2)

    def test_extract_identity_and_auto_output_filename_cli(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            tpl_path = root / "tpl_ident.docx"
            inp_path = root / "exp.json"
            out_dir = root / "outputs"

            doc = Document()
            p0 = doc.add_paragraph()
            p0.add_run("测试人")
            p0.add_run(" 本科 | 138-0000-")
            p0.add_run("0000 | demo@example.com")
            doc.add_paragraph("工作经历")
            doc.add_paragraph("2022.01-2025.01\t旧公司\t产品经理")
            doc.add_paragraph("教育经历")
            doc.save(str(tpl_path))

            inp_path.write_text(json.dumps(SAMPLE_PAYLOAD, ensure_ascii=False), encoding="utf-8")
            name, phone = ar.extract_candidate_identity(tpl_path)
            self.assertEqual(name, "测试人")
            self.assertEqual(phone, "13800000000")

            rc = ar.main([
                "--input", str(inp_path),
                "--template", str(tpl_path),
                "--output-dir", str(out_dir),
                "--company", "示例/公司",
                "--role", "AI产品经理",
                "--no-pdf",
            ])
            self.assertEqual(rc, 0)
            expected_docx = out_dir / "测试人_示例-公司_AI产品经理.docx"
            self.assertTrue(expected_docx.is_file())

            # Test truncation at max_part_len=7 with '…' and no trailing bracket
            self.assertEqual(
                ar.build_output_stem("测试人", "极星Insta360", "AI产品经理（C端0-1新产品）"),
                "测试人_极星Insta…_AI产品经理…",
            )
            self.assertEqual(
                ar.build_output_stem("测试人", "蓝青教育集团", "业务中台产品经理"),
                "测试人_蓝青教育集团_业务中台产品经…",
            )
            self.assertEqual(
                ar.build_output_stem("测试人", "编程猫", "AI产品经理"),
                "测试人_编程猫_AI产品经理",
            )

    def test_pure_banner_preserved_and_cloned_with_unique_docpr_ids(self):
        from docx.oxml import parse_xml
        from docx.oxml.ns import nsdecls

        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            tpl_path = root / "tpl_banner.docx"
            inp_path = root / "exp.json"
            out_path = root / "out_banner.docx"

            doc = Document()
            doc.add_paragraph("测试人 | 13800000000")
            banner_p = doc.add_paragraph()
            banner_run_xml = (
                f'<w:r {nsdecls("w", "wp")}>'
                "<w:drawing><wp:inline><wp:docPr id='10' name='Banner'/>"
                "<a:graphic xmlns:a='http://schemas.openxmlformats.org/drawingml/2006/main'>"
                "<a:graphicData><wps:wsp xmlns:wps='http://schemas.microsoft.com/office/word/2010/wordprocessingShape'>"
                "<wps:txbx><w:txbxContent><w:p><w:r><w:t>工作经历</w:t></w:r></w:p></w:txbxContent></wps:txbx>"
                "</wps:wsp></a:graphicData></a:graphic></wp:inline></w:drawing></w:r>"
            )
            banner_p._p.append(parse_xml(banner_run_xml))
            h_p = doc.add_paragraph("2023.01-2025.01\t原公司\t产品经理")
            h_p.runs[0].bold = True
            doc.add_paragraph("工作概述")
            doc.add_paragraph("教育经历")
            doc.save(str(tpl_path))

            inp_path.write_text(json.dumps(SAMPLE_PAYLOAD, ensure_ascii=False), encoding="utf-8")
            ar.assemble_docx(inp_path, tpl_path, out_path)
            res_doc = Document(str(out_path))

            all_text = "".join(ar._paragraph_all_text(p._p) for p in res_doc.paragraphs)
            self.assertIn("工作经历", all_text)
            self.assertIn("项目经历", all_text)
            self.assertNotIn("核心项目经历", all_text)

            doc_pr_ids = [
                el.get("id")
                for el in res_doc.element.body.iter()
                if ar._local_name(el.tag) == "docPr" and el.get("id") is not None
            ]
            self.assertEqual(doc_pr_ids, ["10", "11"])

    def test_dynamic_header_tabs_computation(self):
        from docx.shared import Twips

        doc = Document()
        sec = doc.sections[0]
        sec.page_width = Twips(11906)
        sec.left_margin = Twips(454)
        sec.right_margin = Twips(454)

        p = doc.add_paragraph()._p
        left_tab, right_tab = ar._compute_header_tabs(doc, p)
        self.assertEqual(right_tab, 10998)
        self.assertEqual(left_tab, int(10998 * 0.27))

    def test_v32_dynamic_header_tagline_replaces_positioning_and_preserves_identity(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            tpl_path = root / "tpl_tagline.docx"
            inp_path = root / "exp_tagline.json"
            out_path = root / "out_tagline.docx"

            doc = Document()
            doc.add_paragraph("测试候选人")
            p_tag = doc.add_paragraph()
            p_tag.add_run("本科  |  ")
            # Fragment original tagline across multiple runs like Microsoft Word does
            p_tag.add_run("多年")
            p_tag.add_run("B端产品")
            p_tag.add_run("与旧标签经验")
            doc.add_paragraph("138-0000-0000  |  demo_user@example.com")
            doc.add_paragraph("{{EXPERIENCE_BLOCK}}")
            doc.save(str(tpl_path))

            new_tagline = "9年AI与互联网产品经验，专注多模态AIGC交互体验与用户增长"
            payload = {**SAMPLE_PAYLOAD, "header_tagline": new_tagline}
            inp_path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

            info = ar.assemble_docx(inp_path, tpl_path, out_path)
            self.assertTrue(info["header_tagline_injected"])
            self.assertEqual(info["header_tagline_updates"], 1)

            res_doc = Document(str(out_path))
            full_header = "\n".join(p.text for p in res_doc.paragraphs[:3])
            self.assertIn("测试候选人", full_header)
            self.assertIn(f"本科  |  {ar._format_header_tagline_lines(new_tagline)}", full_header)
            self.assertNotIn("与旧标签经验", full_header)
            self.assertIn("138-0000-0000  |  demo_user@example.com", full_header)

            # Also verify dual AlternateContent textbox replacement on real template if present
            real_tpl = PROMPTS_DIR / "resume_template.docx"
            if real_tpl.is_file():
                real_out = root / "real_tagline_out.docx"
                orig_name, orig_phone = ar.extract_candidate_identity(real_tpl)
                real_info = ar.assemble_docx(inp_path, real_tpl, real_out)
                self.assertTrue(real_info["header_tagline_injected"])
                self.assertGreaterEqual(real_info["header_tagline_updates"], 2)

                real_res_doc = Document(str(real_out))
                p0_text = ar._paragraph_all_text(real_res_doc.element.body[0])
                self.assertIn(new_tagline, p0_text)
                self.assertNotIn("多年B端产品、Agent智能体", p0_text)
                new_name, new_phone = ar.extract_candidate_identity(real_out)
                self.assertEqual(new_name, orig_name)
                self.assertEqual(new_phone, orig_phone)


if __name__ == "__main__":
    unittest.main()
