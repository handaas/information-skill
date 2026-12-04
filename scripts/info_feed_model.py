#!/usr/bin/env python3
"""Domain data model for information-skill deliverables (Morning Digest MD, 3-Sheet Workbook & Feed HTML)."""
from __future__ import annotations

import re
from typing import Any, Dict, List, Mapping


def _num(val: Any) -> int:
    if val is None or isinstance(val, bool):
        return 0
    text = str(val).replace(",", "").strip()
    m = re.search(r"-?\d+", text)
    if not m:
        return 0
    try:
        return int(m.group(0))
    except ValueError:
        return 0


def _text(val: Any, default: str = "-") -> str:
    if val is None:
        return default
    t = " ".join(str(val).split())
    return t if t else default


def _parse_news_rows(raw_list: Any, feed_tag: str) -> List[Dict[str, Any]]:
    if not isinstance(raw_list, list):
        return []
    out: List[Dict[str, Any]] = []
    for item in raw_list:
        if not isinstance(item, Mapping):
            continue
        out.append({
            "feed": feed_tag,
            "title": _text(item.get("标题")),
            "source": _text(item.get("来源")),
            "pub_time": _text(item.get("发布时间")),
            "sentiment": _text(item.get("情感")),
            "url": _text(item.get("链接")),
            "snippet": _text(item.get("简介")),
        })
    return out


def build_info_feed_model(payload: Mapping[str, Any], *, dry_run: bool = False) -> Dict[str, Any]:
    """Build normalized Multi-Source Intelligence Morning Brief & Feed Stream model."""
    subject = dict(payload.get("subject") or {})
    core = dict(payload.get("core_analysis") or {})
    ds = dict(payload.get("data_source") or {})

    subject_name = _text(subject.get("enterprise") or subject.get("match_raw"), "目标主体/主题")
    subject_type = _text(subject.get("subject_type"), "enterprise")
    stats_kv = dict(core.get("company_news_statistics") or {}) if isinstance(core.get("company_news_statistics"), Mapping) else {}
    sent_dist = [dict(r) for r in (core.get("sentiment_dist") or []) if isinstance(r, Mapping)]
    sent_trend = [dict(r) for r in (core.get("sentiment_trend") or []) if isinstance(r, Mapping)]
    related = [dict(r) for r in (core.get("related_enterprises") or []) if isinstance(r, Mapping)]

    company_rows = _parse_news_rows(core.get("company_news"), "企业主体资讯")
    industry_rows = _parse_news_rows(core.get("industry_news"), "全文/行业检索")
    topic_rows = _parse_news_rows(core.get("topic_news"), "主题跟踪资讯")

    metrics = [dict(m) for m in (payload.get("metrics") or []) if isinstance(m, Mapping)]
    insights = [dict(i) for i in (payload.get("insights") or []) if isinstance(i, Mapping)]

    disclosures: List[str] = [
        "【跨产品计数独立声明】企业资讯、行业全文检索与主题跟踪来自各自检索产品口径，可能存在同题转载或跨接口重条，严禁直接相加替代独立事件总数。",
    ]
    if dry_run or ds.get("dry_run"):
        disclosures.append("当前为 dry-run 样例模式（information-mcp-server 未配置线上凭证时默认仅提供离线样例与协议握手验证）。")

    kpis = [
        {"label": "查询口径", "value": "主题/关键词" if subject_type == "topic" else "企业主体+行业主题", "hint": subject_name},
        {"label": "企业资讯样本", "value": str(len(company_rows)), "hint": f"正面 {_text(stats_kv.get('正面'))} / 负面 {_text(stats_kv.get('负面'))}"},
        {"label": "行业 / 主题资讯样本", "value": f"{len(industry_rows)} / {len(topic_rows)}", "hint": "跨来源可能重叠，仅做分类分栏呈现"},
        {"label": "共现关联企业", "value": str(len(related)), "hint": "新闻共现仅代表报道伴随，非股权证实"},
    ]

    return {
        "subject_name": subject_name,
        "subject_type": subject_type,
        "generated_at": _text(ds.get("generated_at")),
        "dry_run": bool(dry_run or ds.get("dry_run")),
        "kpis": kpis,
        "stats_kv": [{"label": str(k), "value": _text(v)} for k, v in stats_kv.items()],
        "sentiment_dist": [{"category": _text(s.get("情感")), "count": _num(s.get("数量"))} for s in sent_dist],
        "trend_rows": sorted(
            [
                {
                    "period": _text(t.get("周期/月份")),
                    "neg": _num(t.get("负面")),
                    "pos": _num(t.get("正面")),
                    "neu": _num(t.get("中性")),
                }
                for t in sent_trend
            ],
            key=lambda x: x["period"],
        ),
        "related_enterprises": [{"name": _text(r.get("企业名称")), "type": _text(r.get("类型")), "count": _num(r.get("共现次数"))} for r in related],
        "company_rows": company_rows,
        "industry_rows": industry_rows,
        "topic_rows": topic_rows,
        "all_feeds": company_rows + industry_rows + topic_rows,
        "metrics": metrics,
        "insights": insights,
        "disclosures": disclosures,
    }
