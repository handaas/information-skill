#!/usr/bin/env python3
"""Executive Daily Information Brief Markdown generator (with L3 Forensics & Opt-In L4 Consistency) for information-skill."""
from __future__ import annotations

import pathlib
from typing import Any, List, Mapping

from info_feed_model import build_info_feed_model
from info_forensics import build_info_forensics


def render_info_digest_markdown(payload: Mapping[str, Any]) -> str:
    """Render concise Markdown Executive Information Morning Brief."""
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

    fk = forensics.get("summary_kpis") or {}
    td = forensics.get("temporal_density") or {}
    lines: List[str] = [
        f"# {model['subject_name']} · 多源情报与舆论晨报",
        "",
        f"> 生成时间：{model['generated_at']} | 口径类型：{model['subject_type']}",
        "",
    ]
    if hygiene_text:
        lines.extend([f"> **首步数据质检**：{hygiene_text}", ""])

    lines.extend([
        "## 核心指标与边界提示",
        "",
        "| 指标名称 | 当前值 | 口径说明 |",
        "|---|---|---|",
    ])
    for k in model.get("kpis") or []:
        lines.append(f"| {k['label']} | {k['value']} | {k['hint']} |")
    lines.append(f"| L3 核心主题 / 权威媒体占比 | {fk.get('top_topic', '-')} / {fk.get('authority_media_share', '-')} | 近7/30/90天曝光：{td.get('last_7d', 0)} / {td.get('last_30d', 0)} / {td.get('last_90d', 0)} 篇（{td.get('status', '-')}） |")
    if deep_on:
        cc = forensics.get("consistency_check") or {}
        if cc:
            lines.append(f"| L4 情报一致性核验 | {cc.get('verdict', '-')} | 跨企业经营（融资/动向）与风控（评分/诉讼）MCP 交叉验证 |")
    lines.append("")
    for d in model.get("disclosures") or []:
        lines.append(f"- **边界声明**：{d}")

    lines.extend(["", "## 一、企业主体与情感统计快览", ""])
    if model.get("company_rows"):
        for r in model["company_rows"][:6]:
            lines.append(f"- **[{r['sentiment']}] {r['title']}** — {r['source']} ({r['pub_time']})：{r['snippet']}")
    else:
        lines.append("- 当前查询未返回企业主体资讯明细。")

    lines.extend(["", "## 二、L3 情报主题聚类、权威媒体与传播排行", ""])
    clusters = list(forensics.get("topic_clusters") or [])
    if clusters:
        lines.append("- **主题分布**：" + "、".join(f"{c['topic']}（{c['unique_count']}篇/含转载{c['total_mentions']}次）" for c in clusters[:6]))
    tiers = list(forensics.get("media_tiers") or [])
    if tiers:
        lines.append("- **媒体权威分层**：" + "、".join(f"{t['tier']} {t['count']}篇（{t['share_pct']}%）" for t in tiers))
    prop = list(forensics.get("propagation_ranking") or [])
    if prop:
        lines.append("- **传播排行 TOP 5**：")
        for p in prop[:5]:
            lines.append(f"  - [{p['topic']}] **{p['title']}**（转载 {p['reprint_count']} 次｜{p['media_tier']}｜{p['pub_time']}）")

    lines.extend(["", "## 三、行业/主题跟踪与高频共现研判", ""])
    comb = (model.get("industry_rows") or [])[:5] + (model.get("topic_rows") or [])[:5]
    if comb:
        for r in comb:
            lines.append(f"- **[{r['feed']} / {r['sentiment']}] {r['title']}** — {r['source']} ({r['pub_time']})")
    if model.get("related_enterprises"):
        lines.append("- 共现关联实体：" + "、".join(f"{e['name']}({e['count']}次)" for e in model["related_enterprises"][:8]))
    for i in model.get("insights") or []:
        lines.append(f"- **{i.get('feature', '-')}**：{i.get('evidence', '-')} —— {i.get('interpretation', '-')}")

    # Chapter 四 (Opt-in): STRICTLY omitted when deep_on=False (Chapters 一、二、三 stay cleanly numbered)
    if deep_on:
        cc = forensics.get("consistency_check") or {}
        lines.extend(["", "## 四、跨经营与风控 MCP 情报一致性交叉验证", ""])
        if cc.get("checks"):
            lines.append(f"- **核验结论**：{cc.get('verdict', '-')}")
            lines.append("")
            lines.append("| 核验维度 | 媒体情报侧信号 | 跨经营/风控 MCP 事实 | 一致性判定 |")
            lines.append("|---|---|---|---|")
            for chk in cc["checks"]:
                lines.append(f"| {chk['dimension']} | {chk['media_signal']} | {chk['cross_mcp_fact']} | {chk['status']} |")
        else:
            lines.append("- 当前为纯关键词/主题模式或目标企业跨 MCP 暂未返回对照记录。")

    lines.append("")
    return "\n".join(lines)


def write_info_digest_markdown(payload: Mapping[str, Any], output_path: str | pathlib.Path) -> pathlib.Path:
    out = pathlib.Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render_info_digest_markdown(payload), encoding="utf-8")
    return out
