#!/usr/bin/env python3
"""V3 Step 2 — Compile data.json (+ optional ai_insights.json) into mode-specific final deliverables.

Final V3 deliverable matrix for `information-skill` (per 最终确认交付物规范_v3 — ZERO HTML/MD/PDF anywhere!):
  - `enterprise` : Institutional Word (.docx) + data.json  (NO .html/.xlsx/.md/.pdf)
  - `compare`    : Institutional Word (.docx) + data.json  (NO .html/.xlsx/.md/.pdf)
  - `track`      : Institutional Word (.docx) + Multi-sheet Excel (.xlsx) + data.json (NO .html/.md/.pdf)

For ALL 3 modes, ECharts SVGs are rendered strictly in memory to rasterize 2x Retina PNG charts
into Word `.docx` so ZERO `.html` files ever land on disk.
`--pdf` is retained as a harmless CLI compatibility no-op.
Automatically executes `verify_gate.py` at completion.
"""
from __future__ import annotations

import argparse
import copy
import datetime as dt
import json
import pathlib
import re
import sys
from typing import Any, Dict, List, Mapping, Optional

from common import json_dumps, print_json
from deliver_info_feed import render_info_feed_html
from deliver_info_scenarios import (
    build_info_scenario_docx,
    build_track_workbook,
    render_compare_cockpit_html,
    render_track_cockpit_html,
)
from info_feed_model import build_info_feed_model
from info_forensics import build_info_forensics
from info_scenarios import get_scenario_meta, resolve_scenario_mode
from v2_visual_kit import sanitize_scope_copy
from verify_gate import verify_directory

MODE_DELIVERABLES: Dict[str, Dict[str, bool]] = {
    "enterprise": {"html": False, "docx": True, "xlsx": False},
    "compare": {"html": False, "docx": True, "xlsx": False},
    "track": {"html": False, "docx": True, "xlsx": True},
}


def _safe_filename(name: str) -> str:
    cleaned = re.sub(r'[\\/:*?"<>|\s]+', "_", str(name or "").strip()).strip("_")
    return (cleaned or "企业分析")[:40]


def _purge_retired_files(
    out_dir: pathlib.Path,
    *,
    allow_xlsx: bool,
    clear_active: bool = False,
) -> None:
    for legacy_name in ("report.html", "report.md"):
        leg = out_dir / legacy_name
        if leg.is_file():
            leg.unlink()
    globs: List[str] = ["*.html", "*.htm", "*.md", "*.pdf", "*.pptx"]
    if not allow_xlsx or clear_active:
        globs.append("*.xlsx")
    if clear_active:
        globs.append("*.docx")
    for pat in globs:
        for stale in out_dir.glob(pat):
            if stale.is_file() and not stale.name.startswith("~$"):
                stale.unlink()


def _merge_ai_insights(payload: Dict[str, Any], insights: Mapping[str, Any]) -> Dict[str, Any]:
    out = copy.deepcopy(payload)
    if isinstance(insights, Mapping) and isinstance(insights.get("data_insights"), list) and insights.get("data_insights"):
        out["data_insights"] = list(insights["data_insights"])
        out["data_insights_source"] = "ai_override"
    ds = out.setdefault("data_source", {})
    exec_hl = insights.get("executive_highlights")
    if isinstance(exec_hl, list) and exec_hl:
        out["executive_highlights"] = [dict(c) for c in exec_hl if isinstance(c, Mapping) and c.get("body")][:4]
    if isinstance(insights.get("executive_summary"), list) and insights["executive_summary"]:
        out["executive_summary"] = [str(x) for x in insights["executive_summary"] if str(x).strip()]
    if isinstance(insights.get("insights"), list) and insights["insights"]:
        out["insights"] = [dict(x) for x in insights["insights"] if isinstance(x, Mapping)]
    if insights.get("summary"):
        out["summary"] = str(insights["summary"])
    ds["ai_insights_applied"] = True
    ds["ai_insights_at"] = dt.datetime.now().astimezone().isoformat(timespec="seconds")
    return out


def _scrub_user_copy(obj: Any, *, key: str = "") -> Any:
    if key in (
        "mcp_server", "mcp_servers", "server", "server_name", "server_dir",
        "tool", "tools", "analysis_mode", "scenario_mode", "keywordType",
        "schema_version", "report_type", "domain", "kind", "path", "url",
    ):
        return obj
    if key == "products" and isinstance(obj, list):
        return [_scrub_user_copy(x) for x in obj]
    if isinstance(obj, str):
        return sanitize_scope_copy(obj)
    if isinstance(obj, list):
        return [_scrub_user_copy(x) for x in obj]
    if isinstance(obj, dict):
        return {k: _scrub_user_copy(v, key=str(k)) for k, v in obj.items()}
    return obj


def _clean_v2_bundle(payload: Mapping[str, Any]) -> Dict[str, Any]:
    out = _scrub_user_copy(copy.deepcopy(dict(payload)))
    out["schema_version"] = "v3"
    if isinstance(out.get("title"), str):
        out["title"] = out["title"].replace(" 赛道舆情与产业动态全景分析", "行业报道与产业动态")
    caliber = out.get("caliber") or {}
    if isinstance(caliber.get("match_type"), str):
        caliber["match_type"] = caliber["match_type"].replace("细分赛道行业资讯与关联专题全景追踪", "行业资讯及相关专题检索")
    ds = out.setdefault("data_source", {})
    ds.pop("semantic_review", None)
    for k in ("abstract", "summary"):
        if out.get(k):
            out[k] = sanitize_scope_copy(out[k])
    if isinstance(out.get("executive_summary"), list):
        out["executive_summary"] = [sanitize_scope_copy(x) for x in out["executive_summary"]]
    if isinstance(out.get("caliber"), dict) and out["caliber"].get("limit"):
        out["caliber"]["limit"] = sanitize_scope_copy(out["caliber"]["limit"])
    return out


def compile_deliverables(
    payload: Mapping[str, Any],
    output_dir: pathlib.Path,
    *,
    ai_insights: Optional[Mapping[str, Any]] = None,
    emit_pdf: bool = False,
) -> Dict[str, Any]:
    _ = emit_pdf  # Retained as harmless CLI compatibility no-op under V3 spec.
    _ndg_dir = str(pathlib.Path(__file__).resolve().parent)
    if _ndg_dir not in sys.path:
        sys.path.insert(0, _ndg_dir)
    from no_data_guard import abort_if_no_data as _abort_if_no_data
    _abort_if_no_data(payload, domain_slug="information-skill", domain_label="商业情报与赛道资讯")
    out_dir = pathlib.Path(output_dir).expanduser().resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    bundle = _clean_v2_bundle(payload)
    if isinstance(ai_insights, Mapping) and ai_insights:
        bundle = _merge_ai_insights(bundle, ai_insights)

    from report_wording import revise_report_copy
    revise_report_copy(bundle)

    from report_evidence import enrich_report
    enrich_report(bundle, "information")

    scen_mode = resolve_scenario_mode(bundle)
    meta = get_scenario_meta(scen_mode)
    matrix = MODE_DELIVERABLES.get(scen_mode, MODE_DELIVERABLES["enterprise"])
    allow_xlsx = bool(matrix["xlsx"])

    ds = bundle.setdefault("data_source", {})
    core = bundle.setdefault("core_analysis", {})
    ds["scenario_mode"] = scen_mode
    core["scenario_mode"] = scen_mode

    # Purge retired & stale files before fresh compilation
    _purge_retired_files(out_dir, allow_xlsx=allow_xlsx, clear_active=True)

    if scen_mode == "enterprise":
        en = ds.get("enabled_modules") or {}
        deep_on = bool(en.get("deep_probe_enabled", True))
        dry_run = bool(ds.get("dry_run"))
        if "info_feed" not in core:
            core["info_feed"] = build_info_feed_model(bundle, dry_run=dry_run)
        if "info_forensics" not in core:
            core["info_forensics"] = build_info_forensics(bundle, dry_run=dry_run, deep_probe_enabled=deep_on)
        elif not deep_on and isinstance(core.get("info_forensics"), dict):
            core["info_forensics"]["deep_probe_enabled"] = False
            core["info_forensics"]["consistency_check"] = {}
            if isinstance(core["info_forensics"].get("summary_kpis"), dict):
                core["info_forensics"]["summary_kpis"]["consistency_verdict"] = ""
        if not deep_on:
            bundle.pop("risk_dual_track", None)

    if bundle.get("data_insights_source") != "ai_override" or not bundle.get("data_insights"):
        from data_insights_engine import build_data_insights as _build_di
        bundle["data_insights"] = _build_di(bundle)

    subj = bundle.get("subject") or {}
    safe_name = _safe_filename(
        str(subj.get("enterprise") or subj.get("keywords") or subj.get("matchKeyword") or subj.get("match_raw") or "企业分析")
    )
    docx_path = out_dir / f"{meta['docx_prefix']}_{safe_name}.docx"

    # Render ECharts SVGs strictly in memory (ZERO .html files ever written to disk)
    deliverables: List[Dict[str, str]] = []
    if scen_mode == "track":
        in_memory_html = render_track_cockpit_html(bundle)
        build_info_scenario_docx(bundle, docx_path, cockpit_html=in_memory_html)
        xlsx_path = out_dir / f"{meta['xlsx_prefix']}_{safe_name}.xlsx"
        build_track_workbook(bundle, xlsx_path)
        deliverables = [
            {"kind": "docx", "title": f"{meta['docx_prefix']}（Word可编辑）", "path": str(docx_path)},
            {"kind": "xlsx", "title": f"{meta['xlsx_prefix']}（Excel台账）", "path": str(xlsx_path)},
        ]
    elif scen_mode == "compare":
        in_memory_html = render_compare_cockpit_html(bundle)
        build_info_scenario_docx(bundle, docx_path, cockpit_html=in_memory_html)
        deliverables = [
            {"kind": "docx", "title": f"{meta['docx_prefix']}（Word可编辑）", "path": str(docx_path)},
        ]
    else:
        in_memory_html = render_info_feed_html(bundle)
        build_info_scenario_docx(bundle, docx_path, cockpit_html=in_memory_html)
        deliverables = [
            {"kind": "docx", "title": f"{meta['docx_prefix']}（Word可编辑）", "path": str(docx_path)},
        ]

    # Apply institutional Word reading flow (colored one-sentence 「数据洞察」 + bottom appendices ONLY)
    from report_layout_flow import apply_institutional_docx_flow as _apply_docx_flow
    for _dx_p in sorted(p for p in out_dir.glob("*.docx") if p.is_file() and not p.name.startswith("~$")):
        _apply_docx_flow(_dx_p, bundle)

    data_path = out_dir / "data.json"
    deliverables.append({"kind": "data_json", "title": "结构化分析数据包", "path": str(data_path)})
    bundle["deliverables"] = deliverables
    data_path.write_text(json_dumps(bundle, pretty=True), encoding="utf-8")

    # Final safeguard: guarantee ZERO retired files exist on disk
    _purge_retired_files(out_dir, allow_xlsx=allow_xlsx, clear_active=False)

    from workbook_metric_sheet import add_workbook_metrics
    add_workbook_metrics(deliverables, bundle, sanitize_scope_copy=sanitize_scope_copy)

    from workbook_style import style_deliverables
    style_deliverables(deliverables, bundle)

    gate = verify_directory(out_dir)
    return {
        "ok": gate["ok"],
        "scenario_mode": scen_mode,
        "output_dir": str(out_dir),
        "ai_insights_applied": bool((bundle.get("data_source") or {}).get("ai_insights_applied")),
        "deliverables": deliverables,
        "verify_gate": gate,
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description="V3 Step 2: Compile data.json (+ optional ai_insights.json) into mode-specific final deliverables."
    )
    parser.add_argument("--input", required=True, help="Input data.json path")
    parser.add_argument("--insights", help="Optional ai_insights.json from host AI agent")
    parser.add_argument("--output-dir", required=True, help="Output directory")
    parser.add_argument("--pdf", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()

    payload = json.loads(pathlib.Path(args.input).expanduser().resolve().read_text(encoding="utf-8"))
    ai_ins = json.loads(pathlib.Path(args.insights).expanduser().resolve().read_text(encoding="utf-8")) if args.insights else None
    res = compile_deliverables(payload, pathlib.Path(args.output_dir), ai_insights=ai_ins, emit_pdf=args.pdf)
    print_json(res)
    if not res["ok"]:
        sys.exit(1)


if __name__ == "__main__":
    main()
