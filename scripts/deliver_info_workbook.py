#!/usr/bin/env python3
"""Generate Multi-Source Information Stream, L3 Forensics & Opt-In L4 Consistency Workbook (.xlsx) for information-skill."""
from __future__ import annotations

import math
import pathlib
import unicodedata
from typing import Any, Mapping, Sequence

import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from info_feed_model import build_info_feed_model
from info_forensics import build_info_forensics


_NAVY_FILL = PatternFill("solid", fgColor="FF0B3768")
_WHITE_FILL = PatternFill("solid", fgColor="FFFFFFFF")
_ZEBRA_FILL = PatternFill("solid", fgColor="FFF8FBFF")
_WARN_FILL = PatternFill("solid", fgColor="FFFEF3C7")

_HEADER_FONT = Font(name="PingFang SC", size=10, bold=True, color="FFFFFFFF")
_TITLE_FONT = Font(name="PingFang SC", size=13, bold=True, color="FF0B3768")
_SEC_FONT = Font(name="PingFang SC", size=11, bold=True, color="FF0B3768")
_BODY_FONT = Font(name="PingFang SC", size=10, color="FF1E293B")
_BOLD_FONT = Font(name="PingFang SC", size=10, bold=True, color="FF0F172A")
_MUTED_FONT = Font(name="PingFang SC", size=9, color="FF64748B")

_THIN = Side(style="thin", color="FFCBD5E1")
_BORDER = Border(left=_THIN, right=_THIN, top=_THIN, bottom=_THIN)


def _vw(text: str) -> float:
    return sum(2.05 if unicodedata.east_asian_width(ch) in ("W", "F") else 1.0 for ch in text)


def _lines(text: str, width: float) -> int:
    if not text:
        return 1
    usable = max(8.0, width - 2.5)
    return max(1, sum(max(1, math.ceil((_vw(ln) * 1.08) / usable)) for ln in str(text).split("\n")))


def _banner(ws, max_col: int, title: str, subtitle: str) -> int:
    ws.views.sheetView[0].showGridLines = True
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=max_col)
    ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=max_col)
    ws.cell(1, 1, title).font = _TITLE_FONT
    ws.cell(2, 1, subtitle).font = _MUTED_FONT
    ws.row_dimensions[1].height = 28
    ws.row_dimensions[2].height = 24
    return 4


def _table(
    ws,
    start_row: int,
    headers: Sequence[str],
    rows: Sequence[Sequence[Any]],
    widths: Sequence[float],
    *,
    wrap_cols: set[int] | None = None,
    center_cols: set[int] | None = None,
    empty_msg: str = "当前未返回对应资讯维度记录。",
) -> int:
    wrap_cols = wrap_cols or set()
    center_cols = center_cols or set()
    ws.row_dimensions[start_row].height = 26
    for idx, (h, w) in enumerate(zip(headers, widths), start=1):
        ws.column_dimensions[get_column_letter(idx)].width = w
        c = ws.cell(start_row, idx, h)
        c.fill = _NAVY_FILL
        c.font = _HEADER_FONT
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        c.border = _BORDER
    if not rows:
        ws.merge_cells(start_row=start_row + 1, start_column=1, end_row=start_row + 1, end_column=len(headers))
        c = ws.cell(start_row + 1, 1, empty_msg)
        c.fill = _ZEBRA_FILL
        c.font = _MUTED_FONT
        for idx in range(1, len(headers) + 1):
            ws.cell(start_row + 1, idx).border = _BORDER
        ws.row_dimensions[start_row + 1].height = 24
        return start_row + 3
    cur = start_row + 1
    for r_i, row in enumerate(rows):
        zebra = r_i % 2 == 1
        max_ln = 1
        for c_i, val in enumerate(row, start=1):
            cell = ws.cell(cur, c_i, val if val not in (None, "") else "-")
            txt = str(cell.value)
            cell.fill = _WARN_FILL if ("风险交叉警报" in txt or "风险警示" in txt) and c_i in (1, 4) else (_ZEBRA_FILL if zebra else _WHITE_FILL)
            cell.font = _BOLD_FONT if c_i == 1 else _BODY_FONT
            horiz = "center" if c_i in center_cols else ("right" if isinstance(val, (int, float)) else "left")
            cell.alignment = Alignment(horizontal=horiz, vertical="top" if c_i in wrap_cols else "center", wrap_text=(c_i in wrap_cols))
            cell.border = _BORDER
            if c_i in wrap_cols:
                max_ln = max(max_ln, _lines(txt, widths[c_i - 1]))
        ws.row_dimensions[cur].height = max(22, min(110, max_ln * 15 + 8))
        cur += 1
    return cur + 1


def build_info_workbook(payload: Mapping[str, Any], output_path: str | pathlib.Path) -> pathlib.Path:
    """Write Multi-Source Information Stream, L3 Forensics & Opt-In L4 Consistency Workbook (.xlsx)."""
    core = payload.get("core_analysis") or {}
    ds = payload.get("data_source") or {}
    en = ds.get("enabled_modules") or {}
    dry_run = bool(ds.get("dry_run"))
    forensics = core.get("info_forensics")
    deep_on = bool(
        forensics.get("deep_probe_enabled")
        if isinstance(forensics, Mapping) and "deep_probe_enabled" in forensics
        else en.get("deep_probe_enabled", True)
    )
    if not isinstance(forensics, Mapping):
        forensics = build_info_forensics(payload, dry_run=dry_run, deep_probe_enabled=deep_on)
    model = core.get("info_feed") or build_info_feed_model(payload, dry_run=dry_run)
    hygiene_text = str((ds.get("data_hygiene") or {}).get("summary_text") or "")

    wb = openpyxl.Workbook()

    # Sheet 1: 情报摘要总览
    ws1 = wb.active
    ws1.title = "情报摘要总览"
    sub1 = f"生成时间：{model['generated_at']} | 跨产品条目独立口径" + (f" | 质检：{hygiene_text}" if hygiene_text else "")
    r = _banner(ws1, 3, f"{model['subject_name']} · 多源资讯监测、主题聚类与共现总览", sub1)
    ws1.cell(r, 1, "一、核心指标与情报态势").font = _SEC_FONT
    fk = forensics.get("summary_kpis") or {}
    td = forensics.get("temporal_density") or {}
    kpi_rows = [[k["label"], k["value"], k["hint"]] for k in model["kpis"]]
    kpi_rows.append(["核心情报主题 / 权威媒体", f"{fk.get('top_topic', '-')} / {fk.get('authority_media_share', '-')}", f"近7/30/90天曝光 {td.get('last_7d', 0)}/{td.get('last_30d', 0)}/{td.get('last_90d', 0)} 篇（{td.get('status', '-')}）"])
    if deep_on:
        cc = forensics.get("consistency_check") or {}
        if cc:
            kpi_rows.append(["经营与风险交叉核对", cc.get("verdict", "-"), "企业经营动向与司法风控交叉核验"])
    r = _table(ws1, r + 1, ["指标名称", "当前值", "口径说明"], kpi_rows, [26, 26, 56], wrap_cols={3})

    ws1.cell(r, 1, "二、情报主题聚类与媒体权威分层").font = _SEC_FONT
    l3_rows = (
        [["主题聚类", c["topic"], f"独立 {c['unique_count']} 篇 / 含转载 {c['total_mentions']} 次"] for c in (forensics.get("topic_clusters") or [])]
        + [["媒体层级", t["tier"], f"{t['count']} 篇（约 {t['share_pct']}%）"] for t in (forensics.get("media_tiers") or [])]
    )
    r = _table(ws1, r + 1, ["维度", "类别/层级", "分布统计"], l3_rows, [20, 38, 36], center_cols={1})

    ws1.cell(r, 1, "三、共现关联企业与情感趋势洞察").font = _SEC_FONT
    ins_rows = [[i.get("feature"), i.get("evidence"), i.get("interpretation")] for i in model["insights"]] + [
        ["口径提示", d, "严格保留跨接口边界"] for d in model["disclosures"]
    ]
    _table(ws1, r + 1, ["洞察主题", "事实依据", "解读建议"], ins_rows, [22, 46, 50], wrap_cols={2, 3})
    ws1.freeze_panes = "A6"

    # Sheet 2: 企业与关联方动态 (+ 传播排行 TOP)
    ws2 = wb.create_sheet("企业动态与传播排行")
    r2 = _banner(ws2, 6, f"{model['subject_name']} · 传播排行、企业主体资讯与共现实体", f"企业资讯样本 {len(model['company_rows'])} 条 | 共现关联实体 {len(model['related_enterprises'])} 个")
    prop = list(forensics.get("propagation_ranking") or [])
    if prop:
        ws2.cell(r2, 1, "一、多媒转载传播排行（折叠同题后保留精确转载数）").font = _SEC_FONT
        r2 = _table(
            ws2, r2 + 1,
            ["资讯标题", "主题归类", "媒体权威分级", "转载次数", "首发/传播媒体", "发布时间"],
            [[p["title"], p["topic"], p["media_tier"], p["reprint_count"], p["sources"], p["pub_time"]] for p in prop],
            [36, 20, 22, 10, 26, 14],
            wrap_cols={1, 5}, center_cols={2, 4, 6},
        )
    ws2.cell(r2, 1, "二、企业主体新闻资讯样本").font = _SEC_FONT
    r2 = _table(
        ws2, r2 + 1,
        ["资讯标题", "发布来源", "发布时间", "情感标签", "内容简介", "链接"],
        [[row["title"], row["source"], row["pub_time"], row["sentiment"], row["snippet"], row["url"]] for row in model["company_rows"]],
        [34, 18, 14, 10, 46, 36],
        wrap_cols={1, 5, 6}, center_cols={3, 4},
        empty_msg="当前未返回企业主体资讯样本。",
    )
    ws2.cell(r2, 1, "三、报道共现关联企业列表").font = _SEC_FONT
    _table(
        ws2, r2 + 1,
        ["关联企业名称", "实体类型", "共现次数"],
        [[e["name"], e["type"], e["count"]] for e in model["related_enterprises"]],
        [36, 18, 14],
        center_cols={2},
        empty_msg="当前未返回高频共现企业。",
    )
    ws2.freeze_panes = "A5"

    # Sheet 3: 行业与专题资讯台账
    ws3 = wb.create_sheet("行业与专题资讯")
    r3 = _banner(ws3, 6, f"{model['subject_name']} · 全文检索与主题跟踪资讯汇总", f"行业检索 {len(model['industry_rows'])} 条 | 主题跟踪 {len(model['topic_rows'])} 条")
    comb_rows = model["industry_rows"] + model["topic_rows"]
    _table(
        ws3, r3,
        ["资讯来源产品", "资讯标题", "媒体来源", "发布时间", "情感标签", "内容简介"],
        [[row["feed"], row["title"], row["source"], row["pub_time"], row["sentiment"], row["snippet"]] for row in comb_rows],
        [18, 36, 18, 14, 10, 52],
        wrap_cols={2, 6}, center_cols={1, 4, 5},
        empty_msg="当前未返回行业检索或主题跟踪记录。",
    )
    ws3.freeze_panes = "A5"

    # Sheet 4 (Opt-in): L4 跨MCP情报一致性核验 — skipped completely when --no-deep-probe
    if deep_on:
        ws4 = wb.create_sheet("经营与风险交叉核对")
        cc = forensics.get("consistency_check") or {}
        r4 = _banner(
            ws4,
            4,
            f"{model['subject_name']} · 经营动向与司法风控交叉核对",
            f"一致性结论：{cc.get('verdict', '-')}（对照融资历程、经营动向标签与司法风险底盘）",
        )
        chk_rows = [[c["dimension"], c["media_signal"], c["cross_mcp_fact"], c["status"]] for c in (cc.get("checks") or [])]
        r4 = _table(
            ws4, r4,
            ["核验维度", "媒体情报侧信号", "经营与风控对照事实", "一致性判定"],
            chk_rows,
            [24, 28, 48, 18],
            wrap_cols={2, 3}, center_cols={4},
            empty_msg="当前为纯关键词/主题模式或经营与风控维度暂未返回企业对照记录。",
        )
        dual = payload.get("risk_dual_track") if isinstance(payload.get("risk_dual_track"), Mapping) else {}
        if dual and (dual.get("current_items") or dual.get("historical_items")):
            ws4.cell(r4, 1, f"二、司法风险时效分层明细（切分点：{dual.get('cutoff_date', '-')} ｜ 判定：{dual.get('verdict', '-')}）").font = _SEC_FONT
            dual_rows = (
                [["当前存续 / 近12月", str(x.get("category") or "-"), str(x.get("label") or "-"), "优先核验"] for x in (dual.get("current_items") or [])]
                + [["历史已结 / 12月前", str(x.get("category") or "-"), str(x.get("label") or "-"), "背景参考"] for x in (dual.get("historical_items") or [])]
            )
            _table(
                ws4, r4 + 1,
                ["风险时效层", "风险类别", "明细说明", "关注级"],
                dual_rows,
                [24, 28, 48, 18],
                wrap_cols={3}, center_cols={1, 4},
            )
        ws4.freeze_panes = "A5"

    out = pathlib.Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    wb.save(out)
    return out
