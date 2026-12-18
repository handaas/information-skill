#!/usr/bin/env python3
"""Deep L3 + L4 forensics for information-skill.

L3 (0 extra MCP calls):
  - Intelligence topic clustering (战略合作 / 新品技术 / 融资扩产 / 高管变动 / 风险警示 / 荣誉中标)
  - Media authority tiers & propagation ranking (exact syndicated reprint count preserved)
  - Recent temporal density (7d / 30d / 90d activity velocity)

L4 (optional cross-MCP probe via info_cross_probe.py):
  - Verify intelligence consistency against enterprise-operation (financing & trends) + enterprise-risk (score & litigation).
"""
from __future__ import annotations

import datetime as dt
import re
from collections import Counter
from typing import Any, Dict, List, Mapping, Optional, Sequence


_TOPIC_RULES: Sequence[tuple[str, Sequence[str]]] = (
    ("战略合作与生态签约", ("合作", "签约", "战略", "联合", "共建", "协议", "联盟", "携手", "生态")),
    ("新品发布与技术突破", ("发布", "新品", "推出", "上线", "研发", "突破", "大模型", "AI", "专利", "技术", "升级")),
    ("融资扩产与资本运作", ("融资", "领投", "投资", "上市", "IPO", "扩产", "基地", "投产", "并购", "增资", "募资")),
    ("高管与组织变动", ("高管", "任命", "辞职", "离职", "董事长", "CEO", "总裁", "董事", "法人", "变更", "架构调整")),
    ("风险警示与合规争议", ("诉讼", "处罚", "违规", "亏损", "下滑", "裁员", "欠薪", "纠纷", "维权", "被执行", "警示", "召回")),
    ("市场中标与榜单荣誉", ("中标", "入围", "入选", "榜单", "获奖", "获评", "专精特新", "小巨人", "百强", "500强")),
)

_TIER1_MEDIA = ("新华社", "新华网", "人民日报", "人民网", "央视", "中国新闻网", "中新网", "中国政府网", "经济日报", "光明日报", "证券时报", "上海证券报", "中国证券报", "证券日报", "第一财经", "财新", "澎湃", "21世纪经济报道", "联合早报", "中国基金报")
_TIER2_MEDIA = ("36氪", "界面", "虎嗅", "钛媒体", "新浪财经", "新浪科技", "东方财富", "同花顺", "财联社", "每日经济新闻", "南方财经", "经济观察报", "机器之心", "晚点", "格隆汇", "智通财经", "网易财经", "腾讯新闻", "腾讯网", "搜狐财经", "IT之家", "科创板日报", "蓝鲸", "观察者网", "凤凰网")


def _s(v: Any, default: str = "-") -> str:
    if v in (None, "", [], {}):
        return default
    t = " ".join(str(v).split())
    return t or default


def _norm_title(title: str) -> str:
    s = str(title or "").strip().replace("（", "(").replace("）", ")")
    s = re.sub(r"\s+", " ", s).strip()
    return re.sub(r"[。！？!?,，、；;：:\s]+$", "", s).strip().casefold()


def _parse_date(val: Any) -> Optional[dt.date]:
    s = _s(val, "")
    m = re.search(r"(20\d{2}|19\d{2})[-/.年](\d{1,2})[-/.月](\d{1,2})", s)
    if not m:
        return None
    try:
        return dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except ValueError:
        return None


def _classify_topic(text: str) -> str:
    for topic, kws in _TOPIC_RULES:
        if any(kw in text for kw in kws):
            return topic
    return "常规企业/行业动态"


def _media_tier(source: str) -> str:
    if not source or source == "-":
        return "未标注来源"
    if any(k in source for k in _TIER1_MEDIA):
        return "T1 央媒与权威官媒/主流财经"
    if any(k in source for k in _TIER2_MEDIA):
        return "T2 头部财经科技媒体"
    if any(k in source for k in ("网", "报", "频道", "新闻", "财经", "科技", "日报", "周刊", "证券")):
        return "T3 行业垂直与区域媒体"
    return "T4 聚合平台与自媒体"


def _build_dry_run_consistency_probe(enterprise: str) -> Dict[str, Any]:
    import risk_time_split
    sample_lp = {
        "edTotal": 0,
        "limitedTotal": 0,
        "enforcementTotal": 1,
        "enforcementList": [{"efCaseCreateTime": "2021-05-12", "efCaseNumberDetail": "(2021)粤0305执1208号"}],
        "caKaitingTotal": 2,
        "caKaitingList": [{"caRelatedCaseNumber": f"({dt.date.today().year})粤0305民初8801号", "caType": "开庭公告"}],
        "jdTotal": 3,
        "jdList": [{"jdCaseNumber": "(2022)粤0305民初4012号", "jdPublishDate": "2022-09-18"}],
    }
    return {
        "enterprise": enterprise,
        "probed": True,
        "financing_count": 3,
        "financing_samples": [
            {"round": "B+轮（样例）", "date": "2025-10-18", "amount": "数亿元人民币", "investors": "示例创投"}
        ],
        "trend_tags": ["近3月人员扩张", "近6月新增融资", "近3月异地中标", "近12月新增资质：企业技术中心"],
        "risk_dual_track": risk_time_split.analyze_risk_bundle_dual(litigation_profile=sample_lp),
        "judicial": {"enforcement": 1, "dishonest": 0, "limited": 0, "hearings": 2, "judgements": 3, "announcements": 0},
        "errors": [],
    }


def _evaluate_consistency(probe: Mapping[str, Any], topic_counts: Mapping[str, int]) -> Dict[str, Any]:
    fin_n = int(probe.get("financing_count") or 0)
    tags = list(probe.get("trend_tags") or [])
    jud = probe.get("judicial") or {}
    sx = int(jud.get("dishonest") or 0)
    xg = int(jud.get("limited") or 0)
    ex = int(jud.get("enforcement") or 0)
    kt = int(jud.get("hearings") or 0)
    ws = int(jud.get("judgements") or 0)
    dual = probe.get("risk_dual_track") if isinstance(probe.get("risk_dual_track"), Mapping) else {}
    dims = dual.get("dimensions") if isinstance(dual.get("dimensions"), Mapping) else {}
    cur_enf = int((dims.get("enforcement") or {}).get("current") or 0)
    hist_enf = int((dims.get("enforcement") or {}).get("historical") or 0)
    cur_items = list(dual.get("current_items") or [])
    hist_items = list(dual.get("historical_items") or [])
    has_current_high = bool(sx or xg or cur_enf > 0 or any(it.get("severity") == "high" for it in cur_items))

    media_fin = topic_counts.get("融资扩产与资本运作", 0)
    media_risk = topic_counts.get("风险警示与合规争议", 0)
    media_growth = topic_counts.get("战略合作与生态签约", 0) + topic_counts.get("新品发布与技术突破", 0) + topic_counts.get("市场中标与榜单荣誉", 0)

    if dual:
        enf_clause = (
            f"近12月新增被执行 {cur_enf} 条 / 历史被执行 {hist_enf} 条"
            if (cur_enf or hist_enf)
            else f"累计被执行 {ex} 条"
        )
        risk_fact = (
            f"失信、限高及近期执行：失信 {sx} / 限高 {xg} / {enf_clause}；"
            f"全量涉诉：开庭 {kt} / 文书 {ws}；"
            f"时效分层判定：{dual.get('verdict', '-')}"
        )
    else:
        risk_fact = f"失信 {sx} / 限高 {xg} / 被执行 {ex} / 开庭 {kt} / 文书 {ws}"

    if has_current_high:
        risk_status = "请核对近期执行、失信或限高记录"
    elif cur_items or media_risk > 0:
        risk_status = "请复核近期诉讼或相关报道"
    elif hist_items:
        risk_status = "本次仅查到历史记录"
    else:
        risk_status = "本次未查到近期司法记录"

    checks: List[Dict[str, str]] = [
        {
            "dimension": "融资与资本扩张一致性",
            "media_signal": f"融资扩产类报道 {media_fin} 篇",
            "cross_mcp_fact": f"经营侧检出历史融资 {fin_n} 轮" + (f"（最新：{probe['financing_samples'][0]['round']} / {probe['financing_samples'][0]['date']} / {probe['financing_samples'][0]['amount']}）" if probe.get("financing_samples") else ""),
            "status": "信号印证" if (media_fin > 0 and fin_n > 0) else ("单侧披露待核" if (media_fin > 0 or fin_n > 0) else "暂无资本信号"),
        },
        {
            "dimension": "经营动向与增长声量一致性",
            "media_signal": f"合作/新品/中标类报道 {media_growth} 篇",
            "cross_mcp_fact": "经营动向标签：" + ("、".join(tags[:8]) if tags else "暂未返回动向标签"),
            "status": "动向共振" if (media_growth > 0 and tags) else ("经营侧活跃" if tags else "常规参考"),
        },
        {
            "dimension": "近期及历史司法记录",
            "media_signal": f"风险警示类报道 {media_risk} 篇",
            "cross_mcp_fact": risk_fact,
            "status": risk_status,
        },
    ]

    if has_current_high:
        verdict = "请核对近期执行、失信或限高记录"
    elif (media_fin > 0 and fin_n > 0) or (media_growth > 0 and tags):
        verdict = "报道涉及的主题在经营记录中也有对应项目"
    else:
        verdict = "未找到可以相互印证的经营记录"

    return {
        "verdict": verdict,
        "checks": checks,
        "trend_tags": tags,
        "financing_count": fin_n,
        "risk_dual_verdict": str(dual.get("verdict") or "-"),
        "probe": {k: v for k, v in probe.items() if k != "trend_raw"},
    }


def build_info_forensics(
    report: Mapping[str, Any],
    *,
    reprint_map: Optional[Mapping[str, Mapping[str, Any]]] = None,
    probe_result: Optional[Mapping[str, Any]] = None,
    dry_run: bool = False,
    deep_probe_enabled: bool = True,
) -> Dict[str, Any]:
    """Compute L3 topic clustering, media authority tiers, temporal density + L4 consistency check."""
    subj = report.get("subject") or {}
    core = report.get("core_analysis") or {}
    ds = report.get("data_source") or {}
    enterprise = _s(subj.get("enterprise") or subj.get("match_raw"), "目标主体")
    subject_type = _s(subj.get("subject_type"), "enterprise")
    rmap = reprint_map or {}

    try:
        as_of = dt.datetime.fromisoformat(str(ds.get("generated_at"))).date() if ds.get("generated_at") else dt.date.today()
    except (TypeError, ValueError):
        as_of = dt.date.today()

    # Collect items per channel (deduplicating across channels only for ranking/topic insight while tagging source channel)
    raw_feeds: List[Dict[str, Any]] = []
    for ch_key, ch_label in (("company_news", "企业主体资讯"), ("industry_news", "全文/行业检索"), ("topic_news", "主题跟踪资讯")):
        for item in (core.get(ch_key) or []):
            if not isinstance(item, Mapping):
                continue
            ttl = _s(item.get("标题") or item.get("newsTitle") or item.get("title"), "")
            src = _s(item.get("来源") or item.get("newsSource") or item.get("source"), "-")
            pt = _s(item.get("发布时间") or item.get("newsPublishTime") or item.get("publishTime"), "-")
            snip = _s(item.get("简介") or item.get("摘要"), "")
            rm = rmap.get(_norm_title(ttl)) or {}
            rc = int(rm.get("reprint_count") or item.get("_reprint_count") or 1)
            srcs = list(rm.get("sources") or item.get("_reprint_sources") or ([src] if src != "-" else []))
            raw_feeds.append({
                "channel": ch_label,
                "title": ttl or "-",
                "source": src,
                "pub_time": pt,
                "pub_date": _parse_date(pt),
                "sentiment": _s(item.get("情感") or item.get("情感标签")),
                "snippet": snip,
                "reprint_count": rc,
                "sources": srcs,
            })

    # Deduplicate cross-channel identical titles when computing topic/media/density analytics
    unique_stories: Dict[str, Dict[str, Any]] = {}
    for row in raw_feeds:
        hk = _norm_title(row["title"]) or f"_row_{len(unique_stories)}"
        if hk not in unique_stories:
            unique_stories[hk] = dict(row)
        else:
            existing = unique_stories[hk]
            existing["reprint_count"] = max(existing["reprint_count"], row["reprint_count"])
            for s in row["sources"]:
                if s and s not in existing["sources"]:
                    existing["sources"].append(s)

    stories = list(unique_stories.values())

    # 1. Intelligence topic clustering
    topic_counts: Counter = Counter()
    topic_mentions: Counter = Counter()
    for st in stories:
        tp = _classify_topic(f"{st['title']} {st['snippet']}")
        st["topic"] = tp
        topic_counts[tp] += 1
        topic_mentions[tp] += int(st["reprint_count"])

    topic_clusters = [
        {"topic": tp, "unique_count": cnt, "total_mentions": topic_mentions[tp]}
        for tp, cnt in topic_counts.most_common()
    ]

    # 2. Media authority tiers & propagation ranking
    tier_counter: Counter = Counter()
    for st in stories:
        tier = _media_tier(st["source"])
        st["media_tier"] = tier
        tier_counter[tier] += 1
    tot_st = max(1, len(stories))
    media_tiers = [
        {"tier": k, "count": v, "share_pct": round(v / tot_st * 100, 1)}
        for k, v in tier_counter.most_common()
    ]

    propagation_ranking = [
        {
            "title": st["title"],
            "topic": st["topic"],
            "media_tier": st["media_tier"],
            "reprint_count": st["reprint_count"],
            "sources": "、".join(st["sources"][:5]) or st["source"],
            "pub_time": st["pub_time"],
        }
        for st in sorted(stories, key=lambda x: (-x["reprint_count"], x["pub_time"] == "-", x["pub_time"]))[:15]
    ]

    # 3. Recent temporal density (7d / 30d / 90d)
    d7 = d30 = d90 = 0
    valid_dates: List[dt.date] = []
    for st in stories:
        pd = st.get("pub_date")
        if isinstance(pd, dt.date):
            valid_dates.append(pd)
            delta = (as_of - pd).days
            if 0 <= delta <= 7:
                d7 += 1
            if 0 <= delta <= 30:
                d30 += 1
            if 0 <= delta <= 90:
                d90 += 1
    latest_date = max(valid_dates).isoformat() if valid_dates else "-"
    if d7 >= 3 or d30 >= 8:
        density_label = "近期高频密集披露"
    elif d30 >= 2 or d90 >= 4:
        density_label = "中频常规曝光"
    elif valid_dates:
        density_label = "低频或历史滞后样本"
    else:
        density_label = "暂无有效日期分布"

    temporal_density = {
        "as_of": as_of.isoformat(),
        "last_7d": d7,
        "last_30d": d30,
        "last_90d": d90,
        "latest_date": latest_date,
        "status": density_label,
    }

    # 4. L4 Cross-MCP intelligence consistency check
    if not deep_probe_enabled:
        consistency: Dict[str, Any] = {}
    elif probe_result is not None:
        consistency = _evaluate_consistency(probe_result, topic_counts) if probe_result.get("probed") else {"verdict": "暂未返回对照记录", "checks": [], "trend_tags": [], "probe": dict(probe_result)}
    elif dry_run and subject_type != "topic":
        consistency = _evaluate_consistency(_build_dry_run_consistency_probe(enterprise), topic_counts)
    else:
        consistency = {}

    t1_t2 = sum(v for k, v in tier_counter.items() if k.startswith(("T1", "T2")))
    auth_pct = round(t1_t2 / len(stories) * 100, 1) if stories else None

    return {
        "deep_probe_enabled": bool(deep_probe_enabled),
        "topic_clusters": topic_clusters,
        "media_tiers": media_tiers,
        "propagation_ranking": propagation_ranking,
        "temporal_density": temporal_density,
        "consistency_check": consistency,
        "summary_kpis": {
            "unique_stories": len(stories),
            "top_topic": topic_clusters[0]["topic"] if topic_clusters else "-",
            "authority_media_share": f"约 {auth_pct:.1f}%" if auth_pct is not None else "-",
            "recent_30d_count": d30,
            "density_status": density_label,
            "consistency_verdict": consistency.get("verdict", "-") if deep_probe_enabled else "",
        },
    }
