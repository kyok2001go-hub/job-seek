"""对 boss-zhipin-scraper 的抓取结果做二次筛选并同步计算岗位有效性诊断。

用法示例:
  python filter_jobs.py --jobs boss_jobs_X.json --details boss_details_X_all.json \
      --min-salary 25 --districts 南山,宝安 --max-active 3日内活跃 \
      --min-tier 良 --exclude-flags ZOMBIE_ACTIVE,AGENCY_OUTSOURCE --sort-by-signal

筛选规则:
  --min-salary     最低月薪下限(K)，取薪资区间的下限比较，如 "25-50K·14薪" 的下限是 25
  --districts      区域(逗号分隔)，匹配 location 里的区名，如 "深圳·南山区·科技园"
  --max-active     HR 活跃度至少达到该档位(含)，档位从高到低见 ACTIVE_LEVELS
  --min-tier       最低有效性评级(优/良/中/差)
  --min-score      最低有效性评分(0-100)
  --exclude-flags  排除指定风险红旗(逗号分隔，或传 all 排除全部红旗)
区域为空("深圳··")的岗位不进主结果，单独输出到 *_unknown_district.csv 供人工确认。
"""
import argparse
import csv
import json
import os
import re
import sys

_SCRAPER_ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "boss-zhipin-scraper")
if _SCRAPER_ROOT not in sys.path:
    sys.path.insert(0, _SCRAPER_ROOT)

from scripts.job_viewer import (  # noqa: E402
    SIGNAL_FLAG_LABELS,
    SIGNAL_TIER_ORDER,
    build_history_stats,
    evaluate_dataset_signals,
)

ACTIVE_LEVELS = ["在线", "刚刚活跃", "今日活跃", "3日内活跃", "本周活跃",
                 "2周内活跃", "本月活跃", "2月内活跃", "3月内活跃", "半年前活跃"]
LEGACY_TIER_ALIAS = {"A": "优", "B": "良", "C": "中", "D": "差"}

COLUMNS = [
    "title", "company", "salary", "min_k", "location", "boss_active_status",
    "signal_tier", "signal_score", "risk_flags", "positive_summary",
    "company_scale", "company_stage", "company_industry", "boss_title",
    "welfare", "job_link", "jd",
]


def min_salary_k(salary):
    """'25-50K·14薪' -> 25；非 K 计薪(如 元/天) 返回 None。"""
    m = re.match(r"\s*(\d+(?:\.\d+)?)\s*(?:-\s*\d+(?:\.\d+)?)?\s*K", salary or "")
    return float(m.group(1)) if m else None


def active_rank(status):
    status = (status or "").strip()
    return ACTIVE_LEVELS.index(status) if status in ACTIVE_LEVELS else None


def district_of(location):
    parts = (location or "").split("·")
    return parts[1].strip() if len(parts) > 1 else ""


def load_with_meta(path):
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    if isinstance(data, dict) and "jobs" in data:
        meta = {
            "keyword": data.get("keyword", ""),
            "city": data.get("city", ""),
            "scraped_at": data.get("scraped_at", ""),
        }
        return data["jobs"], meta
    return data, {}


def load(path):
    records, _meta = load_with_meta(path)
    return records


def _format_signal_fields(signal):
    if not signal:
        return {"signal_tier": "", "signal_score": "", "risk_flags": "", "positive_summary": ""}
    flags = signal.get("flags") or []
    flag_texts = [SIGNAL_FLAG_LABELS.get(f, f) for f in flags]
    positives = signal.get("positives") or []
    return {
        "signal_tier": signal.get("tier", ""),
        "signal_score": signal.get("score", ""),
        "risk_flags": " | ".join(flag_texts),
        "positive_summary": "；".join(positives[:3]),
    }


def to_row(job, detail, signal=None):
    welfare = job.get("welfare")
    row = {
        "title": job.get("title", ""),
        "company": job.get("boss_name", ""),
        "salary": job.get("salary", ""),
        "min_k": min_salary_k(job.get("salary")),
        "location": job.get("location", ""),
        "boss_active_status": detail.get("boss_active_status") or job.get("boss_active_status", ""),
        "company_scale": job.get("company_scale", ""),
        "company_stage": job.get("company_stage", ""),
        "company_industry": job.get("company_industry", ""),
        "boss_title": job.get("boss_title", ""),
        "welfare": "、".join(welfare) if isinstance(welfare, list) else (welfare or ""),
        "job_link": job.get("job_link", ""),
        "jd": detail.get("jd", ""),
    }
    row.update(_format_signal_fields(signal))
    return row


def write_csv(path, rows):
    # utf-8-sig 让 Excel 直接正确显示中文
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS)
        w.writeheader()
        w.writerows(rows)


def filter_and_score_jobs(
    jobs_list,
    details_list,
    *,
    min_salary=None,
    districts=None,
    max_active=None,
    min_tier=None,
    min_score=None,
    exclude_flags=None,
    history_stats=None,
    sort_by_signal=False,
):
    """Apply attribute + V1.2 validity signal filters and return (hits, unknown, total)."""
    detail_by_id = {}
    detail_by_link = {}
    for d in details_list or []:
        if not isinstance(d, dict):
            continue
        jid = str(d.get("job_id") or "").strip()
        link = str(d.get("job_link") or d.get("link") or "").strip()
        if jid and jid not in detail_by_id:
            detail_by_id[jid] = d
        if link and link not in detail_by_link:
            detail_by_link[link] = d

    signals = evaluate_dataset_signals(jobs_list, details_list, history_stats=history_stats)
    district_terms = [s.strip() for s in re.split(r"[,，、]", districts or "") if s.strip()]
    active_limit = ACTIVE_LEVELS.index(max_active) if max_active else None
    min_tier_norm = LEGACY_TIER_ALIAS.get(min_tier, min_tier) if min_tier else None
    min_tier_rank = SIGNAL_TIER_ORDER[min_tier_norm] if min_tier_norm else None

    exclude_all = False
    excluded_set = set()
    if exclude_flags:
        raw_parts = [s.strip() for s in re.split(r"[,，、]", exclude_flags) if s.strip()]
        if any(p.lower() == "all" for p in raw_parts):
            exclude_all = True
        else:
            excluded_set = {p.upper() for p in raw_parts}

    hits, unknown, total = [], [], 0
    for idx, job in enumerate(jobs_list):
        total += 1
        jid = str(job.get("job_id") or "").strip()
        link = str(job.get("job_link") or "").strip()
        detail = (jid and detail_by_id.get(jid)) or (link and detail_by_link.get(link)) or {}
        sig = signals.get(jid or f"__idx_{idx}")

        if min_tier_rank is not None:
            tier_val = (sig or {}).get("tier", "")
            if SIGNAL_TIER_ORDER.get(tier_val, 0) < min_tier_rank:
                continue

        if min_score is not None:
            score_val = (sig or {}).get("score")
            if score_val is None or score_val < min_score:
                continue

        if exclude_all or excluded_set:
            job_flags = set((sig or {}).get("flags") or [])
            if exclude_all and job_flags:
                continue
            if excluded_set and (job_flags & excluded_set):
                continue

        row = to_row(job, detail, signal=sig)
        if min_salary is not None and (row["min_k"] is None or row["min_k"] < min_salary):
            continue
        if active_limit is not None:
            r = active_rank(row["boss_active_status"])
            if r is None or r > active_limit:
                continue
        if district_terms:
            d = district_of(row["location"])
            if not d:
                unknown.append(row)
                continue
            if not any(name in d for name in district_terms):
                continue
        hits.append(row)

    def _sort_key(r):
        sig_score = r["signal_score"] if isinstance(r["signal_score"], (int, float)) else -1
        act = active_rank(r["boss_active_status"])
        act_key = act if act is not None else 99
        sal_key = -(r["min_k"] or 0)
        if sort_by_signal:
            return (-sig_score, sal_key, act_key)
        return (sal_key, act_key, -sig_score)

    hits.sort(key=_sort_key)
    unknown.sort(key=_sort_key)
    return hits, unknown, total


def _format_row_preview(r):
    sal_prefix = f"{r['min_k']:>4g}K起" if r["min_k"] is not None else "面议/非K"
    sig_tag = f"[{r['signal_tier']}·{r['signal_score']}]" if r.get("signal_tier") else "[-]"
    flag_note = f" [{r['risk_flags']}]" if r.get("risk_flags") else ""
    return (
        f"  {sig_tag:<7} | {sal_prefix} | {r['salary']:<14} | "
        f"{r['boss_active_status']:<6} | {district_of(r['location']) or '-'} | "
        f"{r['company']} - {r['title']}{flag_note}"
    )


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--jobs", required=True, help="boss_jobs_*.json")
    p.add_argument("--details", required=True, help="boss_details_*.json")
    p.add_argument("--min-salary", type=float, default=None, help="最低月薪下限 K")
    p.add_argument("--districts", default=None, help="区域，逗号分隔，如 南山,宝安")
    p.add_argument("--max-active", default=None, choices=ACTIVE_LEVELS, help="HR 活跃度最低档位(含)")
    p.add_argument(
        "--min-tier",
        default=None,
        choices=["优", "良", "中", "差", "A", "B", "C", "D"],
        help="最低有效性评级(优/良/中/差，兼容旧值 A/B/C/D)",
    )
    p.add_argument("--min-score", type=float, default=None, help="最低有效性评分(0-100)")
    p.add_argument("--exclude-flags", default=None, help="排除指定风险红旗代码(逗号分隔，或传 all)")
    p.add_argument("--history-dir", default=None, help="历史快照目录(默认使用 --jobs 所在目录)")
    p.add_argument("--sort-by-signal", action="store_true", help="按有效性评分优先排序")
    p.add_argument("--out", default=None, help="输出 CSV 路径(默认放在 jobs 文件旁)")
    a = p.parse_args(argv)

    jobs_list, jobs_meta = load_with_meta(a.jobs)
    details_list = load(a.details)
    history_dir = a.history_dir or os.path.dirname(os.path.abspath(a.jobs))
    history_stats = build_history_stats(
        history_dir,
        current_jobs_file=os.path.basename(a.jobs),
        keyword=jobs_meta.get("keyword", ""),
        city=jobs_meta.get("city", ""),
        current_jobs=jobs_list,
        current_scraped_at=jobs_meta.get("scraped_at", ""),
    )

    hits, unknown, total = filter_and_score_jobs(
        jobs_list,
        details_list,
        min_salary=a.min_salary,
        districts=a.districts,
        max_active=a.max_active,
        min_tier=a.min_tier,
        min_score=a.min_score,
        exclude_flags=a.exclude_flags,
        history_stats=history_stats,
        sort_by_signal=a.sort_by_signal,
    )

    out = a.out or os.path.join(os.path.dirname(os.path.abspath(a.jobs)), "filtered_jobs.csv")
    write_csv(out, hits)
    print(f"共 {total} 条，符合 {len(hits)} 条 -> {out}")
    for r in hits:
        print(_format_row_preview(r))
    if unknown:
        up = out.rsplit(".", 1)[0] + "_unknown_district.csv"
        write_csv(up, unknown)
        print(f"\n区域未标注、其余条件都满足的 {len(unknown)} 条（需人工确认地址）-> {up}")
        for r in unknown:
            print(_format_row_preview(r))
    return 0


if __name__ == "__main__":
    sys.exit(main())
