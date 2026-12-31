#!/usr/bin/env python3
"""V3 Step 3 — Mode-Aware Deliverable Quality Gate for `information-skill`.

Enforces exact mode-specific deliverable presence AND absence of retired formats (NO HTML/MD/PDF anywhere):
  - `enterprise` : Institutional Word (.docx) + data.json                     (FORBIDS .html/.xlsx/.md/.pdf/.pptx)
  - `compare`    : Institutional Word (.docx) + data.json                     (FORBIDS .html/.xlsx/.md/.pdf/.pptx)
  - `track`      : Institutional Word (.docx) + Excel (.xlsx) + data.json     (FORBIDS .html/.md/.pdf/.pptx)
"""
from __future__ import annotations

import argparse
import json
import pathlib
import re
import sys
from typing import Any, Dict, List

from report_layout_flow import has_ordered_insight_copy

_VISIBLE_MCP_RE = re.compile(r"(?:\bMCP\b|[a-z]+(?:-[a-z]+)*-mcp-server)", re.I)


def _find_visible_mcp_leaks(text: str) -> List[str]:
    if not text or "mcp" not in text.lower():
        return []
    hits: List[str] = []
    for m in _VISIBLE_MCP_RE.finditer(text):
        s = max(0, m.start() - 10)
        e = min(len(text), m.end() + 12)
        frag = " ".join(text[s:e].split())
        if frag not in hits:
            hits.append(frag)
        if len(hits) >= 4:
            break
    return hits


_VISIBLE_SKILL_META_RE = re.compile(
    r"(?:智能模式识别|当前自动启用|自动路由依据|识别依据：自动识别"
    r"|\b[a-z]+(?:-[a-z]+)+-skill\b|本\s*Skill|专项\s*Skill"
    r"|--max-pages|--deep-probe|--sweep-top|china-geo\.json|无外链\s*CDN|回归审查工具"
    r"|公开接口(?:返回|不返回|不覆盖|原始)|接口返回|上游接口|未调用[^\n，。；]{0,16}接口|扩展接口|静态接口记录|登记接口返回|名录接口)",
    re.I,
)


def _find_visible_skill_meta_leaks(text: str) -> List[str]:
    if not text:
        return []
    hits: List[str] = []
    for m in _VISIBLE_SKILL_META_RE.finditer(text):
        s = max(0, m.start() - 10)
        e = min(len(text), m.end() + 12)
        frag = " ".join(text[s:e].split())
        if frag not in hits:
            hits.append(frag)
        if len(hits) >= 4:
            break
    return hits


FORBIDDEN_PHRASES = (
    "数据问题发现以及处理方式",
    "数据清洗与问题处理",
    "MCP 回数质检与清洗",
    "回数质检与清洗",
    "MCP回数质检与清洗",
    "不能据此推断总体",
    "明细含未完整采集的来源",
    "数据草稿（待AI语义审校）",
    "严禁将样本金额",
    "V2 旗舰",
    "旗舰出版级",
    "出版级",
    "作战驾驶舱",
    "按需模块直隐",
    "未选即直隐",
    "零空壳",
    "严禁甩锅",
    "草稿黄条",
    "宿主 AI",
    "跨源核验",
    "跨源穿透",
    "上游开放标记",
    "-公开数据源",
    "AI 潜在机会",
    "AI 机会排雷",
    "多因子智能研判",
    "客户心智占位",
    "商业落地抓手",
)

_VISIBLE_TIER_LEAK_RE = re.compile(
    r"(?:(?:穿透|核验|核查|投资|股东|关联|风控|传导|取证)\s*[（(]L[1-4][)）]|(?<![A-Za-z0-9/-])L[34](?![店层楼号铺室区座馆期门])(?=[\u4e00-\u9fff]{2}))"
)

_RAW_MD_BOLD_RE = re.compile(r"\*\*[^*\n]{1,60}\*\*")

MODE_EXPECTED_FORMATS: Dict[str, Dict[str, bool]] = {
    "enterprise": {"html": False, "docx": True, "xlsx": False},
    "compare": {"html": False, "docx": True, "xlsx": False},
    "track": {"html": False, "docx": True, "xlsx": True},
}

FORBIDDEN_LEGACY_FILES = ("report.html", "report.md")

_DRY_BODY_BADGE_RE = re.compile(
    r"(?:【样例(?:演练)?[^】]*】|[（(]样例(?:演练|数据)?[）)]|[（(]离线样例[^）)]*[）)]|\[样例\])"
)

_DISABLED_DEEP_PHRASES = (
    "经营与司法记录对照",
    "经营、融资与司法记录对照",
    "经营与风险交叉核对",
    "经营与融资事件核对",
    "融资与资本扩张一致性",
    "经营动向与增长声量一致性",
    "近期及历史司法记录",
    "风险时效轨道",
    "当前存续 / 近12个月新增",
    "司法记录核查",
    "用于核对的经营与司法记录",
    "经营动向标签",
    "历史融资",
    "开庭动态",
    "裁判文书",
)


def _find_matches(rx: re.Pattern[str], text: str) -> List[str]:
    if not text:
        return []
    hits: List[str] = []
    for m in rx.finditer(text):
        s = max(0, m.start() - 10)
        e = min(len(text), m.end() + 12)
        frag = " ".join(text[s:e].split())
        if frag not in hits:
            hits.append(frag)
        if len(hits) >= 4:
            break
    return hits


def _walk_sample_badges(obj: Any, path: str, out: List[str]) -> None:
    if len(out) >= 6:
        return
    if isinstance(obj, str):
        hits = _find_matches(_DRY_BODY_BADGE_RE, obj)
        if hits:
            out.append(f"{path} 混入样例标签：{'；'.join(hits[:2])}")
        return
    if isinstance(obj, list):
        for idx, item in enumerate(obj):
            _walk_sample_badges(item, f"{path}[{idx}]", out)
            if len(out) >= 6:
                return
    elif isinstance(obj, dict):
        for k, v in obj.items():
            if k in ("mcp_server", "path", "url"):
                continue
            _walk_sample_badges(v, f"{path}.{k}", out)
            if len(out) >= 6:
                return


def _mask_raw_titles(text: str, data: Dict[str, Any]) -> str:
    """Mask verbatim upstream news/article titles before broad disabled-module scans."""
    if not text or not data:
        return text
    core = data.get("core_analysis") or {}
    titles: set[str] = set()
    for ch_key in ("company_news", "industry_news", "topic_news"):
        for row in (core.get(ch_key) or []):
            if isinstance(row, dict):
                for k in ("标题", "newsTitle", "title", "简介", "摘要"):
                    v = str(row.get(k) or "").strip()
                    if len(v) >= 4:
                        titles.add(v)
    feed = core.get("info_feed") if isinstance(core.get("info_feed"), dict) else {}
    for row in (feed.get("all_feeds") or []):
        if isinstance(row, dict):
            for k in ("title", "snippet"):
                v = str(row.get(k) or "").strip()
                if len(v) >= 4:
                    titles.add(v)
    fore = core.get("info_forensics") if isinstance(core.get("info_forensics"), dict) else {}
    for row in (fore.get("propagation_ranking") or []):
        if isinstance(row, dict):
            v = str(row.get("title") or "").strip()
            if len(v) >= 4:
                titles.add(v)
    masked = text
    for t in sorted(titles, key=len, reverse=True):
        if t in masked:
            masked = masked.replace(t, " ")
    return masked


def _check_module_switch_and_sample_hygiene(
    data: Dict[str, Any],
    *,
    scenario_mode: str,
    deep_enabled: bool,
    html_text: str,
    docx_text: str,
    xlsx_text: str,
    xlsx_sheets: List[str],
    errors: List[str],
    checks: Dict[str, Any],
) -> None:
    """Enforce zero disabled-module residue across all deliverables and dry-run sample-vs-fact separation."""
    switch_errs: List[str] = []
    sample_errs: List[str] = []
    core = data.get("core_analysis") or {}
    ds = data.get("data_source") or {}

    # 1. Sample-vs-fact separation across business records & visible text (even when dry_run=True)
    _walk_sample_badges(core, "core_analysis", sample_errs)
    hyg = ds.get("data_hygiene")
    if isinstance(hyg, dict):
        _walk_sample_badges(hyg, "data_source.data_hygiene", sample_errs)
    for label, txt in (("HTML 看板", html_text), ("Word 专报", docx_text), ("Excel 台账", xlsx_text)):
        if txt:
            hits = _find_matches(_DRY_BODY_BADGE_RE, txt)
            if hits:
                sample_errs.append(f"{label} 正文/表格残留样例徽章：{'；'.join(hits)}")

    # 2. Disabled-module zero-residue enforcement (enterprise mode with --no-deep-probe)
    if scenario_mode == "enterprise" and not deep_enabled:
        fore = core.get("info_forensics") if isinstance(core.get("info_forensics"), dict) else {}
        if fore.get("consistency_check"):
            switch_errs.append("data.json 已关闭经营与司法核对但 info_forensics.consistency_check 非空")
        rdt = data.get("risk_dual_track")
        if isinstance(rdt, dict) and (rdt.get("current_items") or rdt.get("historical_items")):
            switch_errs.append("data.json 已关闭经营与司法核对但 risk_dual_track 非空")
        if any(sn == "经营与风险交叉核对" for sn in xlsx_sheets):
            switch_errs.append("Excel 已关闭经营与司法核对但仍输出「经营与风险交叉核对」工作表")
        for label, raw_txt in (("HTML 看板", html_text), ("Word 专报", docx_text), ("Excel 台账", xlsx_text)):
            if not raw_txt:
                continue
            masked_txt = _mask_raw_titles(raw_txt, data)
            hits = [p for p in _DISABLED_DEEP_PHRASES if p in masked_txt]
            if hits:
                switch_errs.append(f"{label} 已关闭经营与司法核对但残留内容：{'、'.join(hits[:5])}")

    checks["module_switch_hygiene_ok"] = len(switch_errs) == 0
    checks["sample_fact_separation_ok"] = len(sample_errs) == 0
    for err in switch_errs + sample_errs:
        if err not in errors:
            errors.append(err)


def _find_visible_tier_leaks(text: str) -> List[str]:
    if not text:
        return []
    hits: List[str] = []
    for m in _VISIBLE_TIER_LEAK_RE.finditer(text):
        s = max(0, m.start() - 8)
        e = min(len(text), m.end() + 12)
        frag = " ".join(text[s:e].split())
        if frag not in hits:
            hits.append(frag)
        if len(hits) >= 4:
            break
    return hits


def _resolve_mode_from_data(data: Dict[str, Any]) -> str:
    ds = data.get("data_source") or {}
    core = data.get("core_analysis") or {}
    subj = data.get("subject") or {}
    raw = str(ds.get("scenario_mode") or core.get("scenario_mode") or subj.get("subject_type") or "").strip().lower()
    if raw in MODE_EXPECTED_FORMATS:
        return raw
    if core.get("track_intelligence"):
        return "track"
    if core.get("peer_compare"):
        return "compare"
    return "enterprise"


def _check_cross_file_consistency(
    data: Dict[str, Any],
    *,
    docx_text: str,
    errors: List[str],
    checks: Dict[str, Any],
) -> None:
    ds = data.get("data_source") or {}
    is_dry = bool(ds.get("dry_run"))
    if not is_dry and docx_text and "样例演练" in docx_text:
        errors.append("Word 专报残留演练占位文本（样例演练），与实采 data.json 不一致")

    metrics = [m for m in (data.get("metrics") or []) if isinstance(m, dict)]
    checked = 0
    mismatches: List[str] = []
    if docx_text and metrics:
        docx_compact = docx_text.replace(",", "")
        for m in metrics:
            lbl = str(m.get("label") or "").strip()
            val = str(m.get("value") or "").strip()
            if not lbl or not val or val in ("-", "0", "0 条", "0 家"):
                continue
            checked += 1
            val_compact = val.replace(",", "")
            if val not in docx_text and val_compact not in docx_compact:
                m_num = re.search(r"\d+(?:\.\d+)?", val_compact)
                if not (m_num and m_num.group(0) in docx_compact):
                    mismatches.append(f"{lbl}={val}")
            if checked >= 3:
                break
    checks["cross_file_metrics_checked"] = checked
    if mismatches and checked > 0 and len(mismatches) == checked:
        errors.append(f"Word 专报与 data.json 核心指标不一致：{'、'.join(mismatches)}")


def _verify_data_insights_gate(docx_paragraphs: List[str], errors: List[str], checks: Dict[str, Any], data: dict) -> None:
    joined = "\n".join(docx_paragraphs)
    from data_insights_engine import INSIGHTS_INSUFFICIENT_NOTICE

    has_dx_di = "数据洞察" in joined and (
        has_ordered_insight_copy(joined, data)
        or INSIGHTS_INSUFFICIENT_NOTICE in joined
    )
    checks["data_insights_docx_ok"] = has_dx_di
    if not has_dx_di:
        errors.append("Word 专报缺少「数据洞察」先事实后判断的条目")


def verify_directory(out_dir: pathlib.Path, *, require_ai_insights: bool = False) -> Dict[str, Any]:
    out_dir = out_dir.expanduser().resolve()
    errors: List[str] = []
    warnings: List[str] = []
    checks: Dict[str, Any] = {}

    for leg in FORBIDDEN_LEGACY_FILES:
        if (out_dir / leg).is_file():
            errors.append(f"存在已废除的历史模板文件：{leg}")

    data_json = out_dir / "data.json"
    html_files = sorted(p for p in out_dir.glob("*.html") if p.is_file())
    htm_files = sorted(p for p in out_dir.glob("*.htm") if p.is_file())
    md_files = sorted(p for p in out_dir.glob("*.md") if p.is_file())
    xlsx_files = sorted(p for p in out_dir.glob("*.xlsx") if p.is_file() and not p.name.startswith("~$"))
    docx_files = sorted(p for p in out_dir.glob("*.docx") if p.is_file() and not p.name.startswith("~$"))
    pptx_files = sorted(p for p in out_dir.glob("*.pptx") if p.is_file() and not p.name.startswith("~$"))
    pdf_files = sorted(p for p in out_dir.glob("*.pdf") if p.is_file())

    data: Dict[str, Any] = {}
    scen_mode = "enterprise"
    deep_enabled = True
    if data_json.is_file():
        data = json.loads(data_json.read_text(encoding="utf-8"))
        scen_mode = _resolve_mode_from_data(data)
        ds = data.get("data_source") or {}
        en = ds.get("enabled_modules") if isinstance(ds.get("enabled_modules"), dict) else {}
        default_deep = scen_mode in ("enterprise", "compare")
        deep_enabled = bool(en.get("deep_probe_enabled", default_deep))
        checks["schema_version"] = data.get("schema_version") or "v3"
        checks["scenario_mode"] = scen_mode
        checks["deep_probe_enabled"] = deep_enabled
        checks["ai_insights_applied"] = bool(ds.get("ai_insights_applied"))
        if require_ai_insights and not checks["ai_insights_applied"]:
            errors.append("未检测到宿主 AI 深度研判注入（ai_insights_applied=false）")
    else:
        errors.append("缺少必需交付物：data_json")

    expected = MODE_EXPECTED_FORMATS.get(scen_mode, MODE_EXPECTED_FORMATS["enterprise"])
    expect_xlsx = bool(expected["xlsx"])
    checks["expected_formats"] = [
        k for k, on in (("docx", True), ("xlsx", expect_xlsx), ("json", True)) if on
    ]

    # Enforce strict absence of retired formats (NO HTML/MD/PDF/PPTX anywhere; NO XLSX in enterprise/compare)
    retired_found: List[str] = [p.name for p in (html_files + htm_files + md_files + pdf_files + pptx_files)]
    if not expect_xlsx:
        retired_found.extend(p.name for p in xlsx_files)
    checks["retired_files_found"] = sorted(retired_found)
    if retired_found:
        errors.append(
            f"模式 {scen_mode} 存在已退场交付物文件（期望仅 {', '.join(checks['expected_formats'])}）：{'、'.join(sorted(retired_found))}"
        )

    files_found: Dict[str, Any] = {
        "data_json": str(data_json) if data_json.is_file() else None,
        "docx": str(docx_files[0]) if docx_files else None,
    }
    if expect_xlsx:
        files_found["xlsx"] = str(xlsx_files[0]) if xlsx_files else None
        if not xlsx_files:
            errors.append(f"模式 {scen_mode} 缺少必需交付物：Excel 台账（.xlsx）")
        elif len(xlsx_files) > 1:
            errors.append(f"输出目录存在多个 Excel 文件（期望仅 1 份）：{'、'.join(p.name for p in xlsx_files)}")
    if not docx_files:
        errors.append(f"模式 {scen_mode} 缺少必需交付物：Word 专报（.docx）")
    elif len(docx_files) > 1:
        errors.append(f"输出目录存在多个 Word 文件（期望仅 1 份）：{'、'.join(p.name for p in docx_files)}")

    # Validate data.json deliverables registry
    if data:
        deliv_kinds = [str(d.get("kind") or "") for d in (data.get("deliverables") or []) if isinstance(d, dict)]
        forbidden_kinds = {"feed_html", "cockpit_html", "html", "digest_md", "brief_md", "md", "pdf", "pptx"}
        if not expect_xlsx:
            forbidden_kinds.add("xlsx")
        bad_kinds = [k for k in deliv_kinds if k in forbidden_kinds]
        if bad_kinds:
            errors.append(f"data.json deliverables 字段包含模式 {scen_mode} 已退场格式：{'、'.join(bad_kinds)}")

    # Validate Excel (when expected: track)
    x_joined = ""
    xlsx_sheets: List[str] = []
    if expect_xlsx and xlsx_files:
        try:
            import openpyxl
            wb = openpyxl.load_workbook(xlsx_files[0])
            xlsx_sheets = list(wb.sheetnames)
            checks["excel_sheets"] = len(wb.sheetnames)
            checks["excel_sheetnames"] = xlsx_sheets
            if len(wb.sheetnames) < 2:
                errors.append("Excel 工作表数量过少")
            x_parts = list(wb.sheetnames)
            for ws in wb.worksheets:
                for row in ws.iter_rows(values_only=True):
                    for cell in row:
                        if isinstance(cell, str):
                            x_parts.append(cell)
            x_joined = "\n".join(x_parts)
            for bad in FORBIDDEN_PHRASES:
                if bad in x_joined:
                    errors.append(f"Excel 台账残留禁用文案：{bad}")
            raw_md_x = _RAW_MD_BOLD_RE.findall(x_joined)
            if raw_md_x:
                errors.append(f"Excel 台账残留原始 Markdown 粗体标记：{'；'.join(raw_md_x[:3])}")
            mcp_leaks = _find_visible_mcp_leaks(x_joined)
            if mcp_leaks:
                errors.append(f"Excel 台账残留底层术语 MCP：{'；'.join(mcp_leaks)}")
            meta_leaks = _find_visible_skill_meta_leaks(x_joined)
            if meta_leaks:
                errors.append(f"Excel 台账残留 Skill 自述/工程元描述：{'；'.join(meta_leaks)}")
            tier_leaks = _find_visible_tier_leaks(x_joined)
            if tier_leaks:
                errors.append(f"Excel 台账残留内部层级标签：{'；'.join(tier_leaks)}")
        except Exception as exc:
            errors.append(f"Excel 打开校验失败：{exc}")

    # Validate Word (.docx — required for ALL modes)
    d_joined = ""
    docx_paras: List[str] = []
    if docx_files:
        try:
            import docx
            d = docx.Document(str(docx_files[0]))
            checks["docx_paragraphs"] = len(d.paragraphs)
            checks["docx_tables"] = len(d.tables)
            checks["docx_images"] = len(d.inline_shapes)
            if len(d.inline_shapes) < 1:
                errors.append("Word 专报未嵌入可视化图表图片（docx_images < 1）")
            if len(d.tables) < 4:
                errors.append(f"Word 专报结构化表格数过少（{len(d.tables)} < 4）")

            docx_paras = [p.text for p in d.paragraphs if p.text]
            d_parts = list(docx_paras)
            for s in d.sections:
                for p in list(s.header.paragraphs) + list(s.footer.paragraphs):
                    if p.text:
                        d_parts.append(p.text)
            for tb in d.tables:
                for row in tb.rows:
                    for c in row.cells:
                        if c.text:
                            d_parts.append(c.text)
            d_joined = "\n".join(d_parts)

            for req in ("口径与边界", "数据范围", "参考依据", "需要注意的点", "术语注释"):
                if req not in d_joined:
                    errors.append(f"Word 专报缺少必需口径/附录项：{req}")

            for bad in FORBIDDEN_PHRASES:
                if bad in d_joined:
                    errors.append(f"Word 文档残留禁用文案：{bad}")
            raw_md_d = _RAW_MD_BOLD_RE.findall(d_joined)
            if raw_md_d:
                errors.append(f"Word 文档残留原始 Markdown 粗体标记：{'；'.join(raw_md_d[:3])}")
            mcp_leaks = _find_visible_mcp_leaks(d_joined)
            if mcp_leaks:
                errors.append(f"Word 文档残留底层术语 MCP：{'；'.join(mcp_leaks)}")
            meta_leaks = _find_visible_skill_meta_leaks(d_joined)
            if meta_leaks:
                errors.append(f"Word 文档残留 Skill 自述/工程元描述：{'；'.join(meta_leaks)}")
            tier_leaks = _find_visible_tier_leaks(d_joined)
            if tier_leaks:
                errors.append(f"Word 文档残留内部层级标签：{'；'.join(tier_leaks)}")

            _verify_data_insights_gate(d_parts, errors, checks, data=data)
        except Exception as exc:
            errors.append(f"Word DOCX 校验失败：{exc}")

    if data and d_joined:
        _check_cross_file_consistency(data, docx_text=d_joined, errors=errors, checks=checks)
    if data:
        _check_module_switch_and_sample_hygiene(
            data,
            scenario_mode=scen_mode,
            deep_enabled=deep_enabled,
            html_text="",
            docx_text=d_joined,
            xlsx_text=x_joined,
            xlsx_sheets=xlsx_sheets,
            errors=errors,
            checks=checks,
        )

    # Universal V3 30-point Word (.docx) + HTML JS hard-gate (cover, font, insights, appendices, zero leaks)
    _vg_scripts_dir = str(pathlib.Path(__file__).resolve().parent)
    if _vg_scripts_dir not in sys.path:
        sys.path.insert(0, _vg_scripts_dir)
    from report_layout_flow import enforce_v3_directory_quality
    enforce_v3_directory_quality(out_dir, checks, errors, files_map=files_found)

    return {
        "ok": len(errors) == 0,
        "dir": str(out_dir),
        "scenario_mode": scen_mode,
        "files": files_found,
        "checks": checks,
        "errors": errors,
        "warnings": warnings,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target_dir", nargs="?", help="V3 deliverable output directory (positional)")
    parser.add_argument("--dir", dest="dir_flag", help="V3 deliverable output directory")
    parser.add_argument("--require-ai-insights", action="store_true")
    args = parser.parse_args()
    out_dir = args.dir_flag or args.target_dir
    if not out_dir:
        parser.error("请提供输出目录（位置参数或 --dir <输出目录>）")
    res = verify_directory(pathlib.Path(out_dir), require_ai_insights=args.require_ai_insights)
    print(json.dumps(res, ensure_ascii=False, indent=2))
    if not res["ok"]:
        sys.exit(1)


if __name__ == "__main__":
    main()
