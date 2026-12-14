#!/usr/bin/env python3
"""Deterministically apply incremental bullet/summary patch ops to a base resume JSON."""

from __future__ import annotations

import argparse
import copy
import json
import sys
from pathlib import Path
from typing import Any

for _stream in (sys.stdout, sys.stderr):
    if _stream is not None and hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")

ALLOWED_SECTIONS = ("work_experiences", "project_experiences")
PROJECT_ENTRY_OPS = ("upsert_project", "delete_project")
ALLOWED_OPS = ("replace_summary", "replace_bullet", "append_bullet", "delete_bullet", *PROJECT_ENTRY_OPS)


def format_experience_markdown(data: dict[str, Any]) -> str:
    """Render tailored_experience.json into clean tailored_experience.md."""
    lines: list[str] = []
    if data.get("target_role"):
        lines.append(f"# 定向微调岗位：{data['target_role']} (`{data.get('job_id', '')}`)")
        lines.append("")

    work = data.get("work_experiences") or []
    if work:
        lines.append("## 工作经历")
        lines.append("")
        for exp in work:
            if not isinstance(exp, dict):
                continue
            header = " | ".join(p for p in (exp.get("company", ""), exp.get("period", ""), exp.get("role", "")) if p)
            lines.append(f"### {header}")
            if exp.get("summary"):
                lines.append(str(exp["summary"]).strip())
            for b in exp.get("bullets") or []:
                lines.append(f"- {str(b).strip()}")
            lines.append("")

    proj = data.get("project_experiences") or []
    if proj:
        lines.append("## 项目经历")
        lines.append("")
        for exp in proj:
            if not isinstance(exp, dict):
                continue
            header = " | ".join(p for p in (exp.get("name", ""), exp.get("period", ""), exp.get("role", "")) if p)
            lines.append(f"### {header}")
            if exp.get("summary"):
                lines.append(str(exp["summary"]).strip())
            for b in exp.get("bullets") or []:
                lines.append(f"- {str(b).strip()}")
            lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def apply_patch_ops(
    base_data: dict[str, Any],
    ops_payload: dict[str, Any],
    min_recent_bullets: int = 4,
    recent_employer_count: int = 2,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Apply patch ops while locking company/name/role/period and untouched bullets verbatim."""
    if not isinstance(base_data, dict):
        raise ValueError("底稿 JSON 根节点必须为对象")
    if not isinstance(ops_payload, dict):
        raise ValueError("patch_ops JSON 根节点必须为对象")

    ops = ops_payload.get("ops")
    if not isinstance(ops, list):
        raise ValueError("patch_ops JSON 缺少 ops 列表")

    patched = copy.deepcopy(base_data)
    if ops_payload.get("job_id"):
        patched["job_id"] = str(ops_payload["job_id"]).strip()
    if ops_payload.get("target_role"):
        patched["target_role"] = str(ops_payload["target_role"]).strip()
    if ops_payload.get("header_tagline") is not None:
        clean_ht = str(ops_payload["header_tagline"]).strip()
        if clean_ht:
            patched["header_tagline"] = clean_ht
        else:
            patched.pop("header_tagline", None)
    if ops_payload.get("highlight_override_reason") is not None:
        patched["highlight_override_reason"] = str(ops_payload["highlight_override_reason"]).strip()

    # Count original bullets for locked ratio calculation and recent-employer floor check
    total_base_bullets = 0
    initial_work_non_empty: dict[int, int] = {}
    for sec in ALLOWED_SECTIONS:
        for idx, entry in enumerate(patched.get(sec) or []):
            if isinstance(entry, dict):
                bullets = entry.get("bullets") or []
                total_base_bullets += len(bullets)
                if sec == "work_experiences":
                    initial_work_non_empty[idx] = sum(1 for b in bullets if str(b or "").strip())

    # Partition bullet deletes and project-level entry ops separately so indices apply deterministically
    non_delete_ops: list[dict[str, Any]] = []
    delete_ops: list[dict[str, Any]] = []
    project_entry_ops: list[dict[str, Any]] = []
    for raw_op in ops:
        if not isinstance(raw_op, dict):
            raise ValueError("ops 中每个元素必须为对象")
        op_name = str(raw_op.get("op") or "").strip()
        if op_name not in ALLOWED_OPS:
            raise ValueError(f"不支持的 op: {op_name!r}（允许: {ALLOWED_OPS}）")
        sec = str(raw_op.get("section") or ("project_experiences" if op_name in PROJECT_ENTRY_OPS else "")).strip()
        if sec not in ALLOWED_SECTIONS:
            raise ValueError(f"不支持的 section: {sec!r}（严禁修改公司/头衔/教育等非经历区）")
        if op_name in PROJECT_ENTRY_OPS:
            if sec != "project_experiences":
                raise ValueError(f"{op_name} 仅允许作用于 project_experiences（严禁整段增删 work_experiences）")
            project_entry_ops.append({**raw_op, "section": sec})
        elif op_name == "delete_bullet":
            delete_ops.append(raw_op)
        else:
            non_delete_ops.append(raw_op)

    changes: list[dict[str, Any]] = []
    touched_bullet_keys: set[tuple[str, int, int]] = set()

    for op in non_delete_ops:
        op_name = str(op["op"]).strip()
        sec = str(op["section"]).strip()
        entries = patched.get(sec)
        if not isinstance(entries, list):
            raise ValueError(f"底稿缺少段落 {sec}")
        e_idx = op.get("entry_index")
        if not isinstance(e_idx, int) or e_idx < 0 or e_idx >= len(entries):
            raise ValueError(f"entry_index 越界: {sec}[{e_idx}]")
        entry = entries[e_idx]
        if not isinstance(entry, dict):
            raise ValueError(f"{sec}[{e_idx}] 不是对象")

        new_text = str(op.get("new_text") or "").strip()
        if not new_text:
            raise ValueError(f"{op_name} ({sec}[{e_idx}]) 的 new_text 不能为空")

        if op_name == "replace_summary":
            old_text = str(entry.get("summary") or "")
            entry["summary"] = new_text
            changes.append({
                "op": op_name,
                "location": f"{sec}[{e_idx}].summary",
                "before": old_text,
                "after": new_text,
            })
        elif op_name == "replace_bullet":
            bullets = entry.get("bullets")
            if not isinstance(bullets, list):
                raise ValueError(f"{sec}[{e_idx}].bullets 缺失")
            b_idx = op.get("bullet_index")
            if not isinstance(b_idx, int) or b_idx < 0 or b_idx >= len(bullets):
                raise ValueError(f"bullet_index 越界: {sec}[{e_idx}].bullets[{b_idx}]")
            old_text = str(bullets[b_idx] or "")
            bullets[b_idx] = new_text
            touched_bullet_keys.add((sec, e_idx, b_idx))
            changes.append({
                "op": op_name,
                "location": f"{sec}[{e_idx}].bullets[{b_idx}]",
                "before": old_text,
                "after": new_text,
            })
        elif op_name == "append_bullet":
            bullets = entry.setdefault("bullets", [])
            if not isinstance(bullets, list):
                raise ValueError(f"{sec}[{e_idx}].bullets 不是列表")
            new_idx = len(bullets)
            bullets.append(new_text)
            changes.append({
                "op": op_name,
                "location": f"{sec}[{e_idx}].bullets[{new_idx}]",
                "before": "",
                "after": new_text,
            })

    # Apply deletes in descending index order to avoid shifting earlier targets
    delete_ops_sorted = sorted(
        delete_ops,
        key=lambda o: (str(o["section"]), int(o.get("entry_index", -1)), int(o.get("bullet_index", -1))),
        reverse=True,
    )
    for op in delete_ops_sorted:
        sec = str(op["section"]).strip()
        entries = patched.get(sec) or []
        e_idx = op.get("entry_index")
        b_idx = op.get("bullet_index")
        if not isinstance(e_idx, int) or e_idx < 0 or e_idx >= len(entries):
            raise ValueError(f"entry_index 越界: {sec}[{e_idx}]")
        bullets = entries[e_idx].get("bullets")
        if not isinstance(bullets, list) or not isinstance(b_idx, int) or b_idx < 0 or b_idx >= len(bullets):
            raise ValueError(f"bullet_index 越界: {sec}[{e_idx}].bullets[{b_idx}]")
        if sec == "work_experiences":
            remaining_non_empty = [
                b for idx_b, b in enumerate(bullets) if idx_b != b_idx and str(b or "").strip()
            ]
            if not remaining_non_empty:
                raise ValueError(
                    f"禁止删除 {sec}[{e_idx}] 的最后一条工作经历（每家雇主须至少保留 1 条以保障时间线完整）"
                )
            if (
                e_idx < recent_employer_count
                and min_recent_bullets > 1
                and initial_work_non_empty.get(e_idx, 0) >= min_recent_bullets
                and len(remaining_non_empty) < min_recent_bullets
            ):
                raise ValueError(
                    f"禁止删除 {sec}[{e_idx}] 的条目：最近两份工作须至少保留 {min_recent_bullets} 条非空工作经历（当前剩 {len(remaining_non_empty)} 条）"
                )
        old_text = bullets.pop(b_idx)
        touched_bullet_keys.add((sec, e_idx, b_idx))
        changes.append({
            "op": "delete_bullet",
            "location": f"{sec}[{e_idx}].bullets[{b_idx}]",
            "before": str(old_text),
            "after": "",
        })

    # Apply project-level whole-entry plug/unplug ops (upsert_project / delete_project)
    for op in project_entry_ops:
        op_name = str(op["op"]).strip()
        proj_list = patched.setdefault("project_experiences", [])
        if not isinstance(proj_list, list):
            raise ValueError("底稿 project_experiences 不是列表")

        if op_name == "delete_project":
            target_name = str(op.get("name") or "").strip()
            e_idx = op.get("entry_index")
            del_idx: int | None = None
            if target_name:
                for idx_p, item_p in enumerate(proj_list):
                    if isinstance(item_p, dict) and str(item_p.get("name") or "").strip() == target_name:
                        del_idx = idx_p
                        break
                if del_idx is None:
                    raise ValueError(f"delete_project 未找到名为 {target_name!r} 的项目经历")
            elif isinstance(e_idx, int) and 0 <= e_idx < len(proj_list):
                del_idx = e_idx
            else:
                raise ValueError("delete_project 需要提供有效的 name 或 entry_index")

            removed_proj = proj_list.pop(del_idx)
            for idx_b in range(len((removed_proj or {}).get("bullets") or [])):
                touched_bullet_keys.add(("project_experiences", del_idx, idx_b))
            changes.append({
                "op": "delete_project",
                "location": f"project_experiences[{del_idx}]",
                "before": str((removed_proj or {}).get("name") or ""),
                "after": "",
            })

        elif op_name == "upsert_project":
            raw_entry = op.get("entry")
            if not isinstance(raw_entry, dict):
                raise ValueError("upsert_project 必须提供 entry 对象")
            p_name = str(raw_entry.get("name") or "").strip()
            if not p_name:
                raise ValueError("upsert_project 的 entry.name 不能为空")
            raw_bullets = raw_entry.get("bullets")
            if not isinstance(raw_bullets, list) or not any(str(b or "").strip() for b in raw_bullets):
                raise ValueError("upsert_project 的 entry.bullets 必须包含至少 1 条非空经历")
            norm_entry = {
                "name": p_name,
                "role": str(raw_entry.get("role") or "").strip(),
                "period": str(raw_entry.get("period") or "").strip(),
                "summary": str(raw_entry.get("summary") or "").strip(),
                "bullets": [str(b).strip() for b in raw_bullets if str(b or "").strip()],
            }
            existing_idx: int | None = None
            for idx_p, item_p in enumerate(proj_list):
                if isinstance(item_p, dict) and str(item_p.get("name") or "").strip() == p_name:
                    existing_idx = idx_p
                    break
            if existing_idx is not None:
                old_name = str(proj_list[existing_idx].get("name") or "")
                old_b_cnt = len(proj_list[existing_idx].get("bullets") or [])
                proj_list[existing_idx] = norm_entry
                for idx_b in range(old_b_cnt):
                    touched_bullet_keys.add(("project_experiences", existing_idx, idx_b))
                changes.append({
                    "op": "upsert_project",
                    "location": f"project_experiences[{existing_idx}]",
                    "before": old_name,
                    "after": p_name,
                })
            else:
                ins_idx = op.get("insert_index")
                if isinstance(ins_idx, int) and 0 <= ins_idx <= len(proj_list):
                    proj_list.insert(ins_idx, norm_entry)
                    loc_idx = ins_idx
                else:
                    loc_idx = len(proj_list)
                    proj_list.append(norm_entry)
                changes.append({
                    "op": "upsert_project",
                    "location": f"project_experiences[{loc_idx}]",
                    "before": "",
                    "after": p_name,
                })

    untouched_bullets = max(0, total_base_bullets - len(touched_bullet_keys))
    locked_ratio = round((untouched_bullets / total_base_bullets), 3) if total_base_bullets > 0 else 1.0

    summary = {
        "base_bullets": total_base_bullets,
        "changed_ops": len(changes),
        "touched_base_bullets": len(touched_bullet_keys),
        "untouched_bullets": untouched_bullets,
        "locked_ratio": locked_ratio,
        "changes": changes,
    }
    return patched, summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="按 patch_ops.json 对底稿简历 JSON 执行确定性增量合并（V2.9）。")
    parser.add_argument("--base", required=True, help="底稿 JSON 路径（M1/M2/M3 或历史 tailored_experience.json）")
    parser.add_argument("--ops", required=True, help="patch_ops.json 路径")
    parser.add_argument("--out-dir", default=None, help="输出目录（自动写入 tailored_experience.json 与 .md）")
    parser.add_argument("--out-json", default=None, help="输出 JSON 路径")
    parser.add_argument("--out-md", default=None, help="输出 Markdown 路径")
    parser.add_argument("--json-result", action="store_true", help="输出结构化合并统计 JSON")
    args = parser.parse_args(argv)

    base_path = Path(args.base)
    ops_path = Path(args.ops)
    if not base_path.is_file():
        print(f"[ERROR] 底稿文件不存在: {base_path}", file=sys.stderr)
        return 1
    if not ops_path.is_file():
        print(f"[ERROR] patch_ops 文件不存在: {ops_path}", file=sys.stderr)
        return 1

    try:
        base_data = json.loads(base_path.read_text(encoding="utf-8"))
        ops_payload = json.loads(ops_path.read_text(encoding="utf-8"))
        patched, summary = apply_patch_ops(base_data, ops_payload)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"[ERROR] Patch 合并失败: {exc}", file=sys.stderr)
        return 1

    if args.out_dir:
        out_dir = Path(args.out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        out_json = Path(args.out_json) if args.out_json else (out_dir / "tailored_experience.json")
        out_md = Path(args.out_md) if args.out_md else (out_dir / "tailored_experience.md")
    else:
        out_json = Path(args.out_json) if args.out_json else (ops_path.parent / "tailored_experience.json")
        out_md = Path(args.out_md) if args.out_md else (ops_path.parent / "tailored_experience.md")

    out_json.parent.mkdir(parents=True, exist_ok=True)
    out_md.parent.mkdir(parents=True, exist_ok=True)
    out_json.write_text(json.dumps(patched, ensure_ascii=False, indent=2), encoding="utf-8")
    out_md.write_text(format_experience_markdown(patched), encoding="utf-8")

    result_payload = {
        "out_json": str(out_json),
        "out_md": str(out_md),
        **summary,
    }
    if args.json_result:
        print(json.dumps(result_payload, ensure_ascii=False, indent=2))
    else:
        print(
            f"[OK] Patch 合并完成: {out_json} | 变更={summary['changed_ops']} 条 | "
            f"原条锁定率={summary['locked_ratio']:.1%} ({summary['untouched_bullets']}/{summary['base_bullets']})"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
