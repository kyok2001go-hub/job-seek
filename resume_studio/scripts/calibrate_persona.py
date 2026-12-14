#!/usr/bin/env python3
"""Zero-dependency Stage 1 persona dataset auditor, active-learning sampler, prior-anchored L2 logistic regression calibrator, LOOCV verifier, and drift detector (V3.2)."""

from __future__ import annotations

import argparse
import copy
import json
import math
import sys
from collections import Counter
from pathlib import Path
from typing import Any

for _stream in (sys.stdout, sys.stderr):
    if _stream is not None and hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")

_SCRIPT_DIR = Path(__file__).resolve().parent
_STUDIO_ROOT = _SCRIPT_DIR.parents[0]
_REPO_ROOT = _STUDIO_ROOT.parents[0]
_VIEWER_SCRIPTS = _REPO_ROOT / "boss-zhipin-scraper" / "scripts"

for _p in (str(_SCRIPT_DIR), str(_VIEWER_SCRIPTS)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import fetch_job  # noqa: E402
import score_resume_match  # noqa: E402
from viewer import domains as viewer_domains  # noqa: E402
from viewer import matcher as viewer_matcher  # noqa: E402

PERSONAS = viewer_matcher.PERSONA_IDS


def _softmax_probs(logits: dict[str, float], tau: float) -> dict[str, float]:
    max_z = max(logits.values())
    exps = {p: math.exp((logits[p] - max_z) / tau) for p in PERSONAS}
    s = sum(exps.values()) or 1.0
    return {p: exps[p] / s for p in PERSONAS}


def predict_sample_with_weights(
    sample: dict[str, Any],
    weights: dict[str, dict[str, float]],
    bias: dict[str, float],
    tau: float = 2.2,
    hybrid_margin: float = 0.15,
) -> tuple[str, dict[str, float], str]:
    """Predict (primary_persona, probs, mode) for a pre-extracted feature sample."""
    feats = sample.get("features") or {}
    prior = sample.get("prior") or {}
    logits: dict[str, float] = {}
    for p in PERSONAS:
        w_p = weights.get(p) or {}
        z = float(bias.get(p, 0.0)) + float(prior.get(p, 0.0))
        for fid, fval in feats.items():
            if fval:
                z += float(w_p.get(fid, 0.0)) * float(fval)
        logits[p] = z
    probs = _softmax_probs(logits, max(0.2, tau))
    ranked = sorted(PERSONAS, key=lambda k: (probs[k], logits[k]), reverse=True)
    margin = probs[ranked[0]] - probs[ranked[1]]
    mode = "single" if margin >= hybrid_margin else "hybrid"
    return ranked[0], probs, mode


def fit_prior_anchored_logreg(
    samples: list[dict[str, Any]],
    prior_cfg: dict[str, Any] | None = None,
    *,
    l2_lambda: float = 1.2,
    lr: float = 0.25,
    max_iter: int = 240,
    tol: float = 1e-6,
) -> dict[str, Any]:
    """Fit multinomial logistic regression anchored to W_0 via pure-stdlib Armijo gradient descent."""
    cfg = copy.deepcopy(prior_cfg if isinstance(prior_cfg, dict) else viewer_matcher.load_persona_weights())
    feat_order: list[str] = list(cfg.get("feature_order") or viewer_matcher._DEFAULT_WEIGHTS_FALLBACK["feature_order"])
    tau = max(0.2, float(cfg.get("temperature", 2.2)))

    w0: dict[str, dict[str, float]] = {
        p: {f: float((cfg.get("weights", {}).get(p) or {}).get(f, 0.0)) for f in feat_order}
        for p in PERSONAS
    }
    b0: dict[str, float] = {
        p: float((cfg.get("bias") or {}).get(p, 0.0))
        for p in PERSONAS
    }

    valid = [s for s in samples if isinstance(s, dict) and s.get("label") in PERSONAS]
    if not valid:
        return cfg

    w = copy.deepcopy(w0)
    b = copy.deepcopy(b0)
    n = float(len(valid))

    def _objective_and_grad(
        cur_w: dict[str, dict[str, float]],
        cur_b: dict[str, float],
    ) -> tuple[float, dict[str, dict[str, float]], dict[str, float]]:
        ce_loss = 0.0
        gw = {p: {f: 0.0 for f in feat_order} for p in PERSONAS}
        gb = {p: 0.0 for p in PERSONAS}

        for s in valid:
            y = s["label"]
            feats = s.get("features") or {}
            prior = s.get("prior") or {}
            logits = {
                p: cur_b[p] + float(prior.get(p, 0.0)) + sum(cur_w[p][f] * float(feats.get(f, 0.0)) for f in feat_order)
                for p in PERSONAS
            }
            probs = _softmax_probs(logits, tau)
            ce_loss -= math.log(max(1e-12, probs[y]))
            for p in PERSONAS:
                diff = (probs[p] - (1.0 if p == y else 0.0)) / (tau * n)
                gb[p] += diff
                for f in feat_order:
                    xv = float(feats.get(f, 0.0))
                    if xv:
                        gw[p][f] += diff * xv

        ce_loss /= n
        reg_loss = 0.0
        for p in PERSONAS:
            db = cur_b[p] - b0[p]
            reg_loss += l2_lambda * (db * db)
            gb[p] += 2.0 * l2_lambda * db
            for f in feat_order:
                dw = cur_w[p][f] - w0[p][f]
                reg_loss += l2_lambda * (dw * dw)
                gw[p][f] += 2.0 * l2_lambda * dw

        return ce_loss + reg_loss, gw, gb

    loss, gw, gb = _objective_and_grad(w, b)
    for _step in range(max_iter):
        grad_norm_sq = sum(gb[p] * gb[p] for p in PERSONAS) + sum(
            gw[p][f] * gw[p][f] for p in PERSONAS for f in feat_order
        )
        if grad_norm_sq <= tol:
            break

        step_size = lr
        accepted = False
        for _bt in range(12):
            cand_w = {
                p: {f: w[p][f] - step_size * gw[p][f] for f in feat_order}
                for p in PERSONAS
            }
            cand_b = {p: b[p] - step_size * gb[p] for p in PERSONAS}
            cand_loss, cand_gw, cand_gb = _objective_and_grad(cand_w, cand_b)
            if cand_loss <= loss - 1e-4 * step_size * grad_norm_sq:
                w, b = cand_w, cand_b
                loss, gw, gb = cand_loss, cand_gw, cand_gb
                accepted = True
                break
            step_size *= 0.5
        if not accepted:
            break

    out_cfg = copy.deepcopy(cfg)
    out_cfg["weights"] = {
        p: {f: round(w[p][f], 4) for f in feat_order}
        for p in PERSONAS
    }
    out_cfg["bias"] = {p: round(b[p], 4) for p in PERSONAS}
    out_cfg["calibration_meta"] = {
        "sample_count": len(valid),
        "l2_lambda": l2_lambda,
        "final_loss": round(loss, 6),
    }
    return out_cfg


def evaluate_loocv(
    samples: list[dict[str, Any]],
    prior_cfg: dict[str, Any] | None = None,
    *,
    l2_lambda: float = 1.2,
    min_accuracy: float = 0.85,
) -> dict[str, Any]:
    """Run Leave-One-Out Cross-Validation and return accuracy, 3x3 confusion matrix, and A/B confusion rate."""
    cfg = prior_cfg if isinstance(prior_cfg, dict) else viewer_matcher.load_persona_weights()
    tau = float(cfg.get("temperature", 2.2))
    hyb_margin = float(cfg.get("hybrid_margin_threshold", 0.15))

    valid = [s for s in samples if isinstance(s, dict) and s.get("label") in PERSONAS]
    total = len(valid)
    confusion: dict[str, dict[str, int]] = {a: {p: 0 for p in PERSONAS} for a in PERSONAS}
    if total == 0:
        return {
            "total": 0,
            "correct": 0,
            "accuracy": 0.0,
            "hybrid_count": 0,
            "hybrid_rate": 0.0,
            "ab_confusion_rate": 0.0,
            "confusion_matrix": confusion,
            "passed_dod": False,
            "errors": [],
        }

    correct = 0
    hybrid_cnt = 0
    errors: list[dict[str, Any]] = []
    for idx in range(total):
        train_set = valid[:idx] + valid[idx + 1:]
        test_item = valid[idx]
        fitted = fit_prior_anchored_logreg(train_set, cfg, l2_lambda=l2_lambda) if train_set else cfg
        pred, probs, mode = predict_sample_with_weights(
            test_item,
            fitted["weights"],
            fitted["bias"],
            tau=tau,
            hybrid_margin=hyb_margin,
        )
        actual = test_item["label"]
        confusion[actual][pred] += 1
        if mode == "hybrid":
            hybrid_cnt += 1
        if pred == actual:
            correct += 1
        else:
            errors.append({
                "job_id": test_item.get("job_id", f"idx_{idx}"),
                "title": test_item.get("title", ""),
                "company": test_item.get("company", ""),
                "actual": actual,
                "predicted": pred,
                "probs": {k: round(v, 3) for k, v in probs.items()},
            })

    ab_total = sum(confusion["A"].values()) + sum(confusion["B"].values())
    ab_mis = confusion["A"]["B"] + confusion["B"]["A"]
    acc = round(correct / total, 4)
    hyb_rate = round(hybrid_cnt / total, 4)
    ab_rate = round(ab_mis / ab_total, 4) if ab_total else 0.0

    return {
        "total": total,
        "correct": correct,
        "accuracy": acc,
        "hybrid_count": hybrid_cnt,
        "hybrid_rate": hyb_rate,
        "ab_confusion_rate": ab_rate,
        "confusion_matrix": confusion,
        "passed_dod": bool(acc >= min_accuracy),
        "errors": errors[:20],
    }


def check_distribution_drift(
    baseline_dist: dict[str, float],
    current_dist: dict[str, float],
    *,
    threshold: float = 0.15,
) -> dict[str, Any]:
    """Compute L1/TVD distribution drift between two A/B/C share distributions."""
    b_sum = sum(float(baseline_dist.get(p, 0.0)) for p in PERSONAS) or 1.0
    c_sum = sum(float(current_dist.get(p, 0.0)) for p in PERSONAS) or 1.0
    b_norm = {p: float(baseline_dist.get(p, 0.0)) / b_sum for p in PERSONAS}
    c_norm = {p: float(current_dist.get(p, 0.0)) / c_sum for p in PERSONAS}
    tvd = 0.5 * sum(abs(c_norm[p] - b_norm[p]) for p in PERSONAS)
    deltas = {p: round(c_norm[p] - b_norm[p], 4) for p in PERSONAS}
    return {
        "baseline": {p: round(b_norm[p], 4) for p in PERSONAS},
        "current": {p: round(c_norm[p], 4) for p in PERSONAS},
        "deltas": deltas,
        "tvd": round(tvd, 4),
        "threshold": threshold,
        "drifted": bool(tvd > threshold),
    }


def build_feature_sample_from_record(
    rec: dict[str, Any],
    weights_cfg: dict[str, Any] | None = None,
    explicit_label: str = "",
) -> dict[str, Any]:
    """Convert an aggregated job record into a calibration sample dict."""
    cfg = weights_cfg if isinstance(weights_cfg, dict) else viewer_matcher.load_persona_weights()
    job, detail = score_resume_match._record_to_job_and_detail(rec)
    dom = viewer_domains.evaluate_job_domain(job, detail)
    sec = viewer_matcher.slice_jd_sections(job, detail)
    ext = viewer_matcher.extract_persona_features(sec, weights_cfg=cfg)
    prior = viewer_matcher._compute_industry_prior(
        str(job.get("company_industry") or ""),
        list(dom.get("tags") or []),
        ext["internal_gate"],
    )
    ann_override = str((rec.get("annotation") or {}).get("persona_override") or "").strip().upper()
    lbl = (explicit_label or ann_override).strip().upper()
    return {
        "job_id": str(rec.get("job_id") or ""),
        "company": str(rec.get("company") or ""),
        "title": str(rec.get("title") or ""),
        "features": ext["features"],
        "prior": prior,
        "total_energy": ext["total_energy"],
        "label": lbl if lbl in PERSONAS else "",
    }


def audit_dataset_personas(
    result_dir: Path = fetch_job.DEFAULT_RESULT_DIR,
    *,
    weights_path: Path | None = None,
    active_learning_top: int = 40,
) -> dict[str, Any]:
    """Audit full local job pool, output reproducible A/B/C distribution, and sample low-confidence boundary jobs."""
    cfg = viewer_matcher.load_persona_weights(weights_path)
    aggregated = fetch_job.load_aggregated_jobs(result_dir)

    valid_pm_count = 0
    excluded_count = 0
    persona_counts: Counter[str] = Counter()
    mode_counts: Counter[str] = Counter()
    b_subtype_counts: Counter[str] = Counter()
    module_counts: Counter[str] = Counter()
    labeled_samples: list[dict[str, Any]] = []
    uncertain_pool: list[tuple[float, dict[str, Any]]] = []

    for jid, rec in aggregated.items():
        job, detail = score_resume_match._record_to_job_and_detail(rec)
        title_raw = str(job.get("title") or "").strip()
        jd_raw = str(detail.get("jd") or "").strip()
        role_mismatch = bool(
            title_raw
            and viewer_matcher._NON_PM_ROLE_RE.search(title_raw)
            and not viewer_matcher._PM_ROLE_ALLOW_RE.search(title_raw)
        )
        if role_mismatch or len(jd_raw) <= 30:
            excluded_count += 1
            continue

        valid_pm_count += 1
        dom = viewer_domains.evaluate_job_domain(job, detail)
        p_res = viewer_matcher.classify_job_persona(
            job,
            detail,
            domain_info=dom,
            annotation=rec.get("annotation"),
            weights_cfg=cfg,
        )
        persona_counts[p_res["primary"]] += 1
        mode_counts[p_res["mode"]] += 1
        if p_res["primary"] == "B":
            b_subtype_counts[p_res["b_subtype"]] += 1
        for m in p_res["module_needs"]:
            module_counts[m] += 1

        sample = build_feature_sample_from_record(rec, weights_cfg=cfg)
        if sample["label"]:
            labeled_samples.append(sample)
        elif p_res["mode"] != "generic":
            uncertain_pool.append((
                p_res["margin"],
                {
                    "job_id": jid,
                    "company": rec.get("company", ""),
                    "title": title_raw,
                    "pred_primary": p_res["primary"],
                    "pred_secondary": p_res["runner_up"],
                    "margin": p_res["margin"],
                    "probs": p_res["probs"],
                    "evidence": p_res["evidence"],
                },
            ))

    uncertain_pool.sort(key=lambda x: (x[0], x[1]["job_id"]))
    shares = {
        p: round(persona_counts[p] / valid_pm_count, 4) if valid_pm_count else 0.0
        for p in PERSONAS
    }

    return {
        "total_records": len(aggregated),
        "valid_pm_jds": valid_pm_count,
        "excluded_non_pm_or_empty": excluded_count,
        "persona_counts": {p: persona_counts[p] for p in PERSONAS},
        "persona_shares": shares,
        "mode_counts": dict(mode_counts),
        "b_subtype_counts": dict(b_subtype_counts),
        "module_counts": dict(module_counts),
        "labeled_override_count": len(labeled_samples),
        "active_learning_candidates": [item for _m, item in uncertain_pool[: max(0, active_learning_top)]],
    }


def _load_external_labels(labels_path: Path, aggregated: dict[str, dict[str, Any]], cfg: dict[str, Any]) -> list[dict[str, Any]]:
    raw = json.loads(labels_path.read_text(encoding="utf-8"))
    samples: list[dict[str, Any]] = []
    if isinstance(raw, dict):
        items = raw.get("items") if isinstance(raw.get("items"), dict) else raw
        for jid, val in items.items():
            lbl = str(val.get("persona_override") or val.get("label") if isinstance(val, dict) else val).strip().upper()
            if lbl in PERSONAS and jid in aggregated:
                samples.append(build_feature_sample_from_record(aggregated[jid], weights_cfg=cfg, explicit_label=lbl))
    elif isinstance(raw, list):
        for entry in raw:
            if not isinstance(entry, dict):
                continue
            lbl = str(entry.get("label") or entry.get("persona") or "").strip().upper()
            if lbl not in PERSONAS:
                continue
            if isinstance(entry.get("features"), dict):
                samples.append({
                    "job_id": str(entry.get("job_id") or ""),
                    "company": str(entry.get("company") or ""),
                    "title": str(entry.get("title") or ""),
                    "features": entry["features"],
                    "prior": entry.get("prior") or {},
                    "label": lbl,
                })
            elif entry.get("job_id") in aggregated:
                samples.append(build_feature_sample_from_record(aggregated[entry["job_id"]], weights_cfg=cfg, explicit_label=lbl))
            elif entry.get("jd"):
                rec = {
                    "job_id": str(entry.get("job_id") or ""),
                    "company": str(entry.get("company") or ""),
                    "title": str(entry.get("title") or ""),
                    "company_industry": str(entry.get("company_industry") or ""),
                    "jd": str(entry.get("jd") or ""),
                    "skill_tags": entry.get("skill_tags") or [],
                }
                samples.append(build_feature_sample_from_record(rec, weights_cfg=cfg, explicit_label=lbl))
    return samples


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="V3.2 零依赖岗位画像分布审计、主动学习抽样与先验锚定 LR 校准工具。")
    parser.add_argument("--result-dir", default=str(fetch_job.DEFAULT_RESULT_DIR), help="BOSS job-result 目录")
    parser.add_argument("--weights", default=str(viewer_matcher.DEFAULT_WEIGHTS_PATH), help="persona_weights.json 路径")
    parser.add_argument("--audit-dataset", action="store_true", help="输出全库可复现画像分布与低置信待标岗位")
    parser.add_argument("--top-uncertain", type=int, default=30, help="主动学习低置信抽样条数")
    parser.add_argument("--labels", default=None, help="外部人工标注 JSON 路径（缺省读取 job_annotations.json 中的 persona_override）")
    parser.add_argument("--loocv", action="store_true", help="对已标注样本执行留一交叉验证与混淆矩阵评估")
    parser.add_argument("--fit", action="store_true", help="用已标注样本拟合带 W_0 先验锚定的正则化逻辑回归")
    parser.add_argument("--l2", type=float, default=1.2, help="L2 先验锚定正则系数 lambda")
    parser.add_argument("--write-weights", default=None, help="将拟合后的新权重写入指定 JSON 路径")
    parser.add_argument("--check-drift", default=None, help="对比历史基准分布 JSON 检测新批次画像漂移")
    parser.add_argument("--out", default=None, help="输出报告 JSON 路径")
    parser.add_argument("--json-result", action="store_true", help="以 JSON 输出结果")
    args = parser.parse_args(argv)

    res_dir = Path(args.result_dir)
    w_path = Path(args.weights)
    cfg = viewer_matcher.load_persona_weights(w_path if w_path.is_file() else None)

    report: dict[str, Any] = {}
    if args.audit_dataset or args.check_drift or not (args.loocv or args.fit):
        audit_rep = audit_dataset_personas(res_dir, weights_path=w_path, active_learning_top=args.top_uncertain)
        report["audit"] = audit_rep
        if args.check_drift:
            base_json = json.loads(Path(args.check_drift).read_text(encoding="utf-8"))
            base_dist = base_json.get("persona_shares") or base_json.get("audit", {}).get("persona_shares") or base_json
            report["drift"] = check_distribution_drift(base_dist, audit_rep["persona_shares"])

    if args.loocv or args.fit:
        aggregated = fetch_job.load_aggregated_jobs(res_dir) if res_dir.is_dir() else {}
        if args.labels:
            samples = _load_external_labels(Path(args.labels), aggregated, cfg)
        else:
            samples = [
                build_feature_sample_from_record(rec, weights_cfg=cfg)
                for rec in aggregated.values()
                if str((rec.get("annotation") or {}).get("persona_override") or "").strip().upper() in PERSONAS
            ]
        if args.loocv:
            report["loocv"] = evaluate_loocv(samples, cfg, l2_lambda=args.l2)
        if args.fit:
            fitted = fit_prior_anchored_logreg(samples, cfg, l2_lambda=args.l2)
            report["fitted_meta"] = fitted.get("calibration_meta", {})
            if args.write_weights:
                out_w = Path(args.write_weights)
                out_w.parent.mkdir(parents=True, exist_ok=True)
                out_w.write_text(json.dumps(fitted, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
                report["written_weights_path"] = str(out_w)

    if args.out:
        out_p = Path(args.out)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    if args.json_result:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        if "audit" in report:
            a = report["audit"]
            print(
                f"[V3.2 画像分布审计] 总岗位={a['total_records']} | 有效PM岗={a['valid_pm_jds']} "
                f"| 分布={a['persona_counts']} (占比={a['persona_shares']}) | 模式={a['mode_counts']}"
            )
        if "loocv" in report:
            lv = report["loocv"]
            print(
                f"[V3.2 LOOCV 校验] 样本={lv['total']} | 准确率={lv['accuracy']*100:.1f}% "
                f"| A/B混淆率={lv['ab_confusion_rate']*100:.1f}% | 混合占比={lv['hybrid_rate']*100:.1f}% "
                f"| DoD达标={lv['passed_dod']}"
            )
    return 0


if __name__ == "__main__":
    sys.exit(main())
