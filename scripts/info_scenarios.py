#!/usr/bin/env python3
"""Multi-scenario intelligence models & single-MCP collectors for information-skill.

Supports two empirically verified high-value scenarios beyond single-enterprise monitoring
(100% single-MCP closed loop within information-mcp-server's 9 tools):
  1. `track`   — Industry/Track news heat, monthly slicing, media authority, theme/sentiment
                 tagging, active company/brand extraction & co-occurrence (no enterprise required).
  2. `compare` — Multi-peer media volume & 12-month sentiment trends, operational momentum tags,
                 financing history, shared ecosystem co-mentions, and Current vs Historical
                 litigation risk dual-track comparison via `risk_time_split.py`.
"""
from __future__ import annotations

import calendar
import datetime as dt
import re
from collections import Counter
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import mcp_client
import risk_time_split
from common import billing_unconfirmed
from common import REPORT_BANNER, REPORT_TYPE, _pagination_total, call_tool_once, collect_detail_pages, paid_call_scope
from info_cross_probe import probe_intelligence_consistency
from info_forensics import _classify_topic, _media_tier
from info_hygiene import clean_info_payload, norm_headline, normalize_pub_date, summarize_info_hygiene
from page_checkpoint import account_for_probe


# --------------------------------------------------------------------------- #
# Scenario metadata & routing registry
# --------------------------------------------------------------------------- #

SCENARIO_META: Dict[str, Dict[str, str]] = {
    "enterprise": {
        "label": "企业多源资讯监测与共现追踪",
        "html_prefix": "多源资讯监测与共现看板",
        "xlsx_prefix": "多源资讯与共现台账",
        "docx_prefix": "企业多源资讯监测专报",
        "brief_prefix": "多源情报与舆论晨报",
        "cover_tag": "企业多源资讯与风控核对 · 专项研报",
        "report_title_suffix": "多源资讯监测与共现追踪",
    },
    "track": {
        "label": "细分赛道舆情热度与产业动态全景追踪",
        "html_prefix": "赛道舆情与产业动态看板",
        "xlsx_prefix": "赛道舆情与动态台账",
        "docx_prefix": "行业报道与产业动态报告",
        "brief_prefix": "赛道舆情速报",
        "cover_tag": "细分赛道舆情与产业脉动 · 专项研报",
        "report_title_suffix": "赛道舆情与产业动态全景分析",
    },
    "compare": {
        "label": "多企业舆情、经营动向与司法风险横向对标",
        "html_prefix": "多企业舆情与司法记录对标看板",
        "xlsx_prefix": "多企业舆情与司法记录对标台账",
        "docx_prefix": "多企业舆情与司法记录对标专报",
        "brief_prefix": "多企业舆情对标速报",
        "cover_tag": "同行报道量、经营动向与司法记录对照",
        "report_title_suffix": "多企业报道、经营与司法记录对照",
    },
}

DEFAULT_RELATED_TOPICS: Dict[str, List[str]] = {
    "人形机器人": ["具身智能"],
    "具身智能": ["人形机器人"],
    "固态电池": ["全固态电池"],
    "低空经济": ["eVTOL"],
    "大模型": ["AI Agent"],
    "自动驾驶": ["Robotaxi"],
    "储能": ["新型储能"],
    "商业航天": ["低轨卫星"],
    "算力": ["智算中心"],
}

_SHORT_NAME_STRIP = (
    "新能源科技股份有限公司",
    "生物医疗电子股份有限公司",
    "医疗科技股份有限公司",
    "数字技术股份有限公司",
    "科技股份有限公司",
    "技术股份有限公司",
    "股份有限公司",
    "集团有限公司",
    "有限责任公司",
    "有限公司",
)


def resolve_scenario_mode(payload: Mapping[str, Any]) -> str:
    ds = payload.get("data_source") or {}
    core = payload.get("core_analysis") or {}
    raw = str(ds.get("scenario_mode") or core.get("scenario_mode") or "").strip().lower()
    if raw in SCENARIO_META:
        return raw
    if core.get("track_intelligence"):
        return "track"
    if core.get("peer_compare"):
        return "compare"
    return "enterprise"


def get_scenario_meta(mode: str) -> Dict[str, str]:
    return dict(SCENARIO_META.get(mode, SCENARIO_META["enterprise"]))


def short_company_name(name: str) -> str:
    s = str(name or "").strip()
    if len(s) <= 6:
        return s
    # Drop administrative city prefixes ONLY when the remaining core still >= 3 chars (never turning 宁德时代 into 时代)
    s2 = re.sub(r"^(?:深圳市|深圳|惠州市|惠州|上海市|上海|北京市|北京|杭州市|杭州|浙江省|浙江|广州市|广州|江苏省|江苏|合肥市|合肥|成都市|成都|武汉市|武汉)", "", s)
    for cand in (s2, s):
        for suf in _SHORT_NAME_STRIP:
            if cand.endswith(suf) and len(cand) - len(suf) >= 3:
                return cand[: -len(suf)]
    for suf in _SHORT_NAME_STRIP:
        if s.endswith(suf) and len(s) - len(suf) >= 2:
            return s[: -len(suf)]
    return s[:8]


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #

def _text(val: Any, default: str = "-") -> str:
    if val in (None, "", [], {}):
        return default
    t = " ".join(str(val).split())
    return t or default


def _to_int(val: Any) -> int:
    if isinstance(val, bool) or val in (None, "", "-"):
        return 0
    if isinstance(val, (int, float)):
        return int(val)
    m = re.search(r"-?\d+", str(val).replace(",", ""))
    return int(m.group(0)) if m else 0


def _is_api_error(value: Any) -> bool:
    if value is None:
        return False
    if isinstance(value, str):
        low = value.lower()
        return any(tok in low for tok in ("接口调用失败", "查询失败", "状态码：4", "状态码：5", "upstream timeout", "tool failed", "unauthorized"))
    if isinstance(value, dict):
        if value.get("isError") is True or value.get("is_error") is True or value.get("success") is False:
            return True
        if any(value.get(k) not in (None, "", False) for k in ("_error", "error")):
            return True
        code = value.get("code")
        if code not in (None, 0, "0", 200, "200", 10001, "10001"):
            return True
    return False


def _first_list(value: Any) -> List[Dict[str, Any]]:
    if _is_api_error(value):
        return []
    if isinstance(value, list):
        return [x for x in value if isinstance(x, dict)]
    if isinstance(value, dict):
        for k in ("resultList", "list", "items"):
            v = value.get(k)
            if isinstance(v, list):
                return [x for x in v if isinstance(x, dict)]
        nested = value.get("data")
        if isinstance(nested, list):
            return [x for x in nested if isinstance(x, dict)]
        if isinstance(nested, dict):
            return _first_list(nested)
    return []


INDUSTRY_WINDOW_LIMIT = 500


def _safe_total(value: Any) -> Optional[int]:
    if isinstance(value, dict) and not _is_api_error(value):
        for k in ("total", "dataTotal"):
            if value.get(k) is not None:
                return _pagination_total(value[k])
    return None


def _safe_call(tool: str, arguments: Dict[str, Any], *, timeout: int = 45) -> Any:
    try:
        res = call_tool_once(lambda t, a: mcp_client.call_tool(t, a, timeout=timeout), tool, arguments)
        pending = billing_unconfirmed(res)
        if pending:
            return pending
        if _is_api_error(res):
            return {"_error": "资讯接口查询失败"}
        return res
    except Exception:
        return {"_error": "资讯服务连接未成功"}


def _month_windows(pub_start: str, pub_end: str) -> List[Tuple[str, str, str]]:
    """Split [pub_start, pub_end] into natural calendar month (YYYY-MM, begin, end) tuples."""
    try:
        d_start = dt.date.fromisoformat(pub_start[:10])
    except Exception:
        d_start = dt.date.today() - dt.timedelta(days=180)
    try:
        d_end = dt.date.fromisoformat(pub_end[:10])
    except Exception:
        d_end = dt.date.today()
    if d_end < d_start:
        d_start, d_end = d_end, d_start

    out: List[Tuple[str, str, str]] = []
    y, m = d_start.year, d_start.month
    while (y, m) <= (d_end.year, d_end.month):
        first_day = dt.date(y, m, 1)
        last_day = dt.date(y, m, calendar.monthrange(y, m)[1])
        win_start = max(d_start, first_day)
        win_end = min(d_end, last_day)
        out.append((f"{y:04d}-{m:02d}", win_start.isoformat(), win_end.isoformat()))
        if m == 12:
            y += 1
            m = 1
        else:
            m += 1
    return out[-12:]


# --------------------------------------------------------------------------- #
# Track Theme, Sentiment & Player Extraction Dictionaries
# --------------------------------------------------------------------------- #

_TRACK_THEME_RULES: Sequence[Tuple[str, Sequence[str]]] = (
    ("商业化落地与量产交付", ("量产", "规模化生产", "交付", "订单", "工厂", "投产", "下线", "商用", "出货", "营业厅", "试生产", "上岗", "进厂", "实训", "采购", "中标", "开售", "卖爆", "组装基地", "中试", "出海", "商场", "指引", "巡逻", "亮相", "登场", "CES", "车展", "售价", "定价", "手术", "应用", "场景", "产线", "落地")),
    ("资本融资与上市IPO", ("融资", "领投", "投资", "估值", "IPO", "上市", "定增", "涨停", "概念股", "港交所", "ETF", "募资", "并购", "收购", "买了", "资本", "基金", "独角兽", "港元", "亿元", "盈利", "股价")),
    ("技术突破与具身大模型", ("大模型", "具身", "物理AI", "物理世界", "模拟器", "灵巧手", "算力", "传感器", "关节", "减速器", "丝杠", "芯片", "算法", "发布", "新品", "升级", "专利", "技术", "突破", "开源", "大脑", "智脑", "触觉", "双电池", "续航", "原型", "双足", "国产化", "材料", "语音", "视觉", "对话")),
    ("生态合作与战略签约", ("合作", "联合", "签约", "协议", "携手", "生态", "共建", "联盟", "联手", "战略", "接入", "互动")),
    ("政策标准与产业集群", ("政策", "工信部", "标准", "规划", "大会", "论坛", "园区", "补贴", "白皮书", "规则", "制定", "考核", "航展", "北京", "上海", "深圳", "杭州", "海淀", "赛", "峰会", "报告", "Omdia", "产业")),
    ("供应链与风险挑战", ("供应链", "瓶颈", "成本", "库存", "亏损", "争议", "裁员", "质疑", "风险", "泡沫", "算不平", "退潮", "下岗", "危机", "事故", "倒闭", "退役", "白菜价", "回调", "惨烈", "难题")),
)

_POS_SIGNALS = ("突破", "量产", "规模化", "交付", "大涨", "涨停", "爆发", "领先", "签约", "合作", "联合", "投产", "下线", "融资", "领投", "入选", "获奖", "获批", "发布", "创新", "升级", "增长", "加码", "拓展", "破万", "万台", "新高", "大招", "出海", "首发", "黑马", "拔节", "大卖", "国产化")
_NEG_SIGNALS = ("亏损", "下滑", "裁员", "库存", "算不平", "瓶颈", "质疑", "风险", "泡沫", "纠纷", "诉讼", "处罚", "违规", "召回", "暴跌", "跳水", "危机", "退潮", "停产", "欠薪", "被执行", "倒闭", "惨烈", "回调", "退役", "白菜价")

# Canonical brand/company aliases for clean track entity extraction
_CANONICAL_PLAYERS: Sequence[Tuple[str, Sequence[str]]] = (
    ("优必选", ("优必选", "UBTECH")),
    ("宇树科技", ("宇树科技", "宇树", "Unitree", "王兴兴")),
    ("智元机器人", ("智元机器人", "智元", "稚晖君")),
    ("特斯拉(Optimus)", ("特斯拉", "Tesla", "Optimus", "马斯克")),
    ("小鹏", ("小鹏汽车", "小鹏机器人", "小鹏", "何小鹏", "IRON")),
    ("DeepSeek", ("DeepSeek", "深度求索", "梁文锋")),
    ("华为", ("华为",)),
    ("小米", ("小米", "雷军")),
    ("三星", ("三星", "Samsung")),
    ("LG电子", ("LG电子", "LGCLOiD", "LG")),
    ("英伟达", ("英伟达", "NVIDIA", "黄仁勋")),
    ("宁德时代", ("宁德时代", "CATL")),
    ("比亚迪", ("比亚迪", "BYD")),
    ("亿纬锂能", ("亿纬锂能",)),
    ("Figure AI", ("Figure AI", "Figure")),
    ("波士顿动力", ("波士顿动力", "Boston Dynamics")),
    ("傅利叶智能", ("傅利叶智能", "傅利叶")),
    ("乐聚机器人", ("乐聚机器人", "乐聚")),
    ("众擎机器人", ("众擎机器人", "众擎")),
    ("银河通用", ("银河通用",)),
    ("星动纪元", ("星动纪元",)),
    ("逐际动力", ("逐际动力",)),
    ("松延动力", ("松延动力",)),
    ("魔法原子", ("魔法原子",)),
    ("加速进化", ("加速进化",)),
    ("星海图", ("星海图",)),
    ("千寻智能", ("千寻智能",)),
    ("帕西尼", ("帕西尼",)),
    ("国华智能", ("国华智能",)),
    ("云深处", ("云深处",)),
    ("越疆科技", ("越疆",)),
    ("极智嘉", ("极智嘉",)),
    ("天翼电信", ("天翼电信", "中国电信")),
    ("中国移动", ("中国移动",)),
    ("中国联通", ("中国联通",)),
    ("蚂蚁集团", ("蚂蚁灵波", "蚂蚁集团", "蚂蚁")),
    ("阿里巴巴", ("阿里云", "阿里巴巴", "阿里")),
    ("腾讯", ("腾讯Robotics", "腾讯云", "腾讯")),
    ("字节跳动", ("字节跳动", "字节")),
    ("百度", ("百度",)),
    ("京东", ("京东",)),
    ("MiniMax", ("MiniMax", "闫俊杰")),
    ("月之暗面", ("月之暗面", "Kimi", "杨植麟")),
    ("美的集团", ("美的集团", "美的")),
    ("海尔", ("海尔",)),
    ("三花智控", ("三花智控",)),
    ("拓普集团", ("拓普集团",)),
    ("绿的谐波", ("绿的谐波",)),
    ("汇川技术", ("汇川技术",)),
    ("鸣志电器", ("鸣志电器",)),
    ("兆威机电", ("兆威机电",)),
    ("柯力传感", ("柯力传感",)),
    ("奥比中光", ("奥比中光",)),
    ("速腾聚创", ("速腾聚创",)),
    ("禾赛科技", ("禾赛科技", "禾赛")),
    ("地平线", ("地平线",)),
    ("海天瑞声", ("海天瑞声",)),
    ("科大讯飞", ("科大讯飞",)),
    ("商汤科技", ("商汤科技", "商汤")),
    ("埃斯顿", ("埃斯顿",)),
    ("新松机器人", ("新松机器人", "新松")),
    ("奇瑞", ("奇瑞",)),
    ("吉利", ("吉利",)),
    ("广汽", ("广汽",)),
    ("长安汽车", ("长安汽车", "长安")),
    ("上汽", ("上汽",)),
    ("赛力斯", ("赛力斯",)),
    ("理想汽车", ("理想汽车",)),
    ("蔚来", ("蔚来",)),
    ("OpenAI", ("OpenAI",)),
    ("Google", ("Google", "谷歌", "DeepMind")),
    ("苹果", ("苹果", "Apple")),
    ("微软", ("微软", "Microsoft")),
    ("Meta", ("Meta",)),
    ("亚马逊", ("亚马逊", "Amazon")),
    ("软银", ("软银",)),
    ("丰田", ("丰田",)),
    ("现代汽车", ("现代汽车",)),
    ("宝马", ("宝马",)),
    ("奔驰", ("奔驰",)),
    ("国轩高科", ("国轩高科",)),
    ("中创新航", ("中创新航",)),
    ("欣旺达", ("欣旺达",)),
    ("清陶能源", ("清陶能源",)),
    ("卫蓝新能源", ("卫蓝新能源",)),
    ("赣锋锂业", ("赣锋锂业",)),
    ("蜂巢能源", ("蜂巢能源",)),
)

_FORMAL_COMPANY_RE = re.compile(r"([\u4e00-\u9fa5]{2,14}(?:股份有限公司|有限责任公司|集团有限公司|有限公司))")

_TRACK_DOMAIN_RELEVANCE = (
    "机器人", "机器狗", "具身", "物理AI", "物理ai", "物理世界", "大模型", "灵巧手",
    "人形", "双足", "仿生", "算力", "芯片", "传感器", "关节", "减速器", "丝杠", "电机",
    "电池", "固态", "储能", "低空", "eVTOL", "无人机", "智驾", "自动驾驶", "航天",
    "量产", "工业自动化", "智能制造", "产线", "概念股", "ETF",
)


def _classify_track_theme(title: str) -> str:
    for theme, kws in _TRACK_THEME_RULES:
        if any(kw in title for kw in kws):
            return theme
    return "行业日常动态"


def _tag_title_sentiment(title: str) -> str:
    pos = sum(1 for w in _POS_SIGNALS if w in title)
    neg = sum(1 for w in _NEG_SIGNALS if w in title)
    if neg > pos and neg > 0:
        return "偏谨慎/风险"
    if pos > neg and pos > 0:
        return "偏正面"
    return "偏中性"


def _extract_players_from_title(title: str, *, track_keyword: str = "") -> List[str]:
    found: List[str] = []
    t_low = title.lower()
    for canon, aliases in _CANONICAL_PLAYERS:
        for al in aliases:
            if al.isascii():
                if re.search(rf"(?<![a-z0-9]){re.escape(al.lower())}(?![a-z0-9])", t_low):
                    if canon not in found:
                        found.append(canon)
                    break
            else:
                if al in title:
                    if canon not in found:
                        found.append(canon)
                    break
    # Supplement ONLY with formal legal company names (ending in 有限公司/股份有限公司/集团有限公司)
    if len(found) < 4:
        for m in _FORMAL_COMPANY_RE.finditer(title):
            cand = m.group(1)
            if cand == track_keyword or len(cand) < 4:
                continue
            if any(cand in ex or ex in cand for ex in found):
                continue
            found.append(cand)
            if len(found) >= 4:
                break
    return found


def _is_relevant_related_article(title: str, track_keyword: str, related_kw: str) -> bool:
    if not title or title == "-":
        return False
    if track_keyword and track_keyword in title:
        return True
    if related_kw and related_kw in title:
        return True
    if any(k in title for k in _TRACK_DOMAIN_RELEVANCE):
        return True
    if _extract_players_from_title(title, track_keyword=track_keyword) and any(
        w in title for w in ("AI", "ai", "智能", "技术", "研发", "发布", "融资", "上市", "产线", "工厂", "硬件", "算法")
    ):
        return True
    return False


# --------------------------------------------------------------------------- #
# Scenario A: Track Intelligence Model & Collector (`--mode track`)
# --------------------------------------------------------------------------- #

def build_track_intelligence_model(
    *,
    keyword: str,
    pub_start: str,
    pub_end: str,
    related_topics: Sequence[str],
    monthly_slices: Sequence[Mapping[str, Any]],
    raw_articles: Sequence[Mapping[str, Any]],
    upstream_window_total: Optional[int] = None,
    channel_stats: Optional[Mapping[str, Mapping[str, Any]]] = None,
    dry_run: bool = False,
) -> Dict[str, Any]:
    """Assemble structured Track Intelligence model from multi-page industry & topic articles."""
    # 1. Cross-channel deduplication + relevance hygiene
    raw_count = len(raw_articles)
    grouped: Dict[str, Dict[str, Any]] = {}
    ordered_keys: List[str] = []
    dedup_removed = 0
    off_topic_filtered = 0
    off_topic_samples: List[str] = []
    date_anomalies = 0
    seen_publications: set[Tuple[str, str, str, str]] = set()

    for row in raw_articles:
        if not isinstance(row, Mapping):
            continue
        ttl = _text(row.get("informationTitle") or row.get("newsTitle") or row.get("title"), "")
        if not ttl:
            continue
        src = _text(row.get("informationSource") or row.get("newsSource") or row.get("source"), "未标注来源")
        ch = _text(row.get("_channel"), "行业资讯")
        is_related_only = bool(row.get("_is_related_topic"))
        rel_kw = _text(row.get("_topic_keyword"), "")
        if is_related_only and not _is_relevant_related_article(ttl, keyword, rel_kw):
            off_topic_filtered += 1
            if len(off_topic_samples) < 5:
                off_topic_samples.append(ttl[:36])
            continue

        raw_dt = row.get("informationPublishTime") or row.get("newsPublishTime") or row.get("publishTime") or ""
        pdate, derr = normalize_pub_date(raw_dt)
        if derr:
            date_anomalies += 1
        if not pdate:
            pdate = _text(raw_dt)[:10]
        url = _text(row.get("informationLink") or row.get("newsLink") or row.get("link"), "-")

        hk = norm_headline(ttl)
        if not hk:
            continue
        publication = (hk, src, pdate, url)
        if hk not in grouped:
            grouped[hk] = {
                "title": ttl,
                "source": src,
                "sources": [src] if src != "未标注来源" else [],
                "channels": [ch],
                "pub_date": pdate or "-",
                "pub_month": pdate[:7] if len(pdate) >= 7 else "-",
                "url": url,
                "reprint_count": 1,
                "is_primary": not is_related_only,
            }
            ordered_keys.append(hk)
        else:
            dedup_removed += 1
            ex = grouped[hk]
            if publication not in seen_publications:
                ex["reprint_count"] += 1
            if src != "未标注来源" and src not in ex["sources"]:
                ex["sources"].append(src)
            if ch not in ex["channels"]:
                ex["channels"].append(ch)
            if not is_related_only:
                ex["is_primary"] = True
            if pdate and (ex["pub_date"] == "-" or pdate > ex["pub_date"]):
                ex["pub_date"] = pdate
                ex["pub_month"] = pdate[:7] if len(pdate) >= 7 else ex["pub_month"]
        seen_publications.add(publication)

    articles: List[Dict[str, Any]] = []
    theme_counter: Counter = Counter()
    theme_mentions: Counter = Counter()
    theme_rep_title: Dict[str, str] = {}
    sent_counter: Counter = Counter()
    source_counter: Counter = Counter()
    tier_counter: Counter = Counter()
    player_stats: Dict[str, Dict[str, Any]] = {}
    cooccur_counter: Counter = Counter()
    cooccur_example: Dict[Tuple[str, str], str] = {}

    for hk in ordered_keys:
        art = grouped[hk]
        ttl = art["title"]
        theme = _classify_track_theme(ttl)
        sent = _tag_title_sentiment(ttl)
        tier = _media_tier(art["source"])
        players = _extract_players_from_title(ttl, track_keyword=keyword)

        art["theme"] = theme
        art["sentiment"] = sent
        art["media_tier"] = tier
        art["players"] = players
        art["players_display"] = "、".join(players) if players else "-"
        art["channel_display"] = " / ".join(art["channels"][:2])
        articles.append(art)

        theme_counter[theme] += 1
        theme_mentions[theme] += art["reprint_count"]
        theme_rep_title.setdefault(theme, ttl)
        sent_counter[sent] += 1
        source_counter[art["source"]] += 1
        tier_counter[tier] += 1

        for p in players:
            ps = player_stats.setdefault(
                p,
                {"player": p, "mentions": 0, "reprint_total": 0, "themes": Counter(), "latest_date": "", "sample_title": "", "sentiments": Counter()},
            )
            ps["mentions"] += 1
            ps["reprint_total"] += art["reprint_count"]
            ps["themes"][theme] += 1
            ps["sentiments"][sent] += 1
            if art["pub_date"] > ps["latest_date"]:
                ps["latest_date"] = art["pub_date"]
                ps["sample_title"] = ttl
        if len(players) >= 2:
            uniq_p = sorted(set(players))
            for i in range(len(uniq_p)):
                for j in range(i + 1, len(uniq_p)):
                    pair = (uniq_p[i], uniq_p[j])
                    cooccur_counter[pair] += 1
                    cooccur_example.setdefault(pair, ttl)

    articles.sort(key=lambda a: (a["pub_date"], a["reprint_count"]), reverse=True)
    clean_count = len(articles)

    # 2. Monthly heat trend
    months = [
        {
            "month": str(m.get("month") or "-"),
            "count": m.get("count"),
            "partial": bool(m.get("partial")),
            "date_range": f"{m.get('start', '')}~{m.get('end', '')}",
            **({"limit_reached": True} if m.get("limit_reached") else {}),
        }
        for m in monthly_slices
    ]
    known_months = [m for m in months if m["count"] is not None]
    monthly_sum = sum(m["count"] for m in known_months)
    comparable = [m for m in known_months if not m.get("limit_reached")]
    month_totals_limited = (
        len(comparable) != len(months)
        or bool(monthly_slices and monthly_slices[0].get("start") != pub_start)
    )
    month_count_text = f"至少 {monthly_sum:,} 篇" if month_totals_limited else f"{monthly_sum:,} 篇"
    if not known_months:
        month_count_text = "月度总量待核实"
    full_months = [m for m in months if not m.get("partial")]
    comparable_full = [m for m in comparable if not m["partial"]]
    peak_m = max(comparable_full or comparable, key=lambda x: x["count"], default={"month": "-", "count": None})
    avg_full = round(sum(m["count"] for m in comparable_full) / len(comparable_full), 1) if comparable_full else None
    mom_pct: Optional[float] = None
    mom_label = "-"
    if len(full_months) >= 2 and all(m in comparable_full for m in full_months[-2:]) and full_months[-2]["count"] > 0:
        prev_v = full_months[-2]["count"]
        cur_v = full_months[-1]["count"]
        mom_pct = round((cur_v - prev_v) / prev_v * 100.0, 1)
        mom_label = f"{mom_pct:+.1f}%（{full_months[-1]['month']} vs {full_months[-2]['month']}）"

    # 3. Theme clusters, sentiment, media sources & tiers
    tot_art = max(1, clean_count)
    theme_clusters = [
        {
            "theme": tp,
            "count": cnt,
            "share_pct": round(cnt / tot_art * 100.0, 1),
            "total_mentions": theme_mentions[tp],
            "sample_title": theme_rep_title.get(tp, "-"),
        }
        for tp, cnt in theme_counter.most_common()
    ]
    sentiment_dist = [
        {"label": lbl, "count": sent_counter.get(lbl, 0), "share_pct": round(sent_counter.get(lbl, 0) / tot_art * 100.0, 1)}
        for lbl in ("偏正面", "偏中性", "偏谨慎/风险")
        if sent_counter.get(lbl, 0) > 0
    ]
    top_sources = [
        {"source": s, "tier": _media_tier(s), "count": c, "share_pct": round(c / tot_art * 100.0, 1)}
        for s, c in source_counter.most_common(12)
    ]
    media_tiers = [
        {"tier": t, "count": c, "share_pct": round(c / tot_art * 100.0, 1)}
        for t, c in tier_counter.most_common()
    ]
    t1_t2_cnt = sum(c for t, c in tier_counter.items() if t.startswith(("T1", "T2")))
    authority_share_pct = round(t1_t2_cnt / tot_art * 100.0, 1)

    # 4. Active players & co-occurrence pairs
    mentioned_players: List[Dict[str, Any]] = []
    for p, st in sorted(player_stats.items(), key=lambda kv: (-kv[1]["mentions"], -kv[1]["reprint_total"], kv[0]))[:20]:
        top_th = st["themes"].most_common(2)
        mentioned_players.append({
            "player": p,
            "mentions": st["mentions"],
            "reprint_total": st["reprint_total"],
            "share_pct": round(st["mentions"] / tot_art * 100.0, 1),
            "main_themes": "、".join(f"{t}({c})" for t, c in top_th) or "-",
            "latest_date": st["latest_date"] or "-",
            "sample_title": st["sample_title"] or "-",
        })

    cooccurrence_pairs = [
        {
            "entity_a": a,
            "entity_b": b,
            "pair_label": f"{a} × {b}",
            "count": cnt,
            "example_title": cooccur_example.get((a, b), "-"),
        }
        for (a, b), cnt in cooccur_counter.most_common(15)
    ]

    # 5. Key Milestone Events (diverse across months & high-priority themes)
    priority_themes = {"商业化落地与量产交付", "资本融资与上市IPO", "技术突破与具身大模型", "生态合作与战略签约", "政策标准与产业集群"}
    key_events: List[Dict[str, Any]] = []
    seen_ev_months: Counter = Counter()
    ranked_for_events = sorted(
        articles,
        key=lambda a: (
            1 if a["theme"] in priority_themes else 0,
            1 if a["players"] else 0,
            a["reprint_count"],
            a["pub_date"],
        ),
        reverse=True,
    )
    # First pick at least 2 top milestones per covered month so the timeline spans the whole window
    by_month: Dict[str, List[Dict[str, Any]]] = {}
    for a in ranked_for_events:
        by_month.setdefault(a["pub_month"], []).append(a)
    selected_titles: set[str] = set()
    for mo in sorted(by_month.keys(), reverse=True):
        for a in by_month[mo][:3]:
            if a["title"] not in selected_titles:
                key_events.append(a)
                selected_titles.add(a["title"])
                seen_ev_months[mo] += 1
    for a in ranked_for_events:
        if len(key_events) >= 18:
            break
        if a["title"] not in selected_titles:
            key_events.append(a)
            selected_titles.add(a["title"])
    key_events.sort(key=lambda a: a["pub_date"], reverse=True)

    # 6. Executive Highlight Cards (4 crisp conclusion cards)
    top_theme = theme_clusters[0] if theme_clusters else {"theme": "-", "count": 0, "share_pct": 0.0}
    second_theme = theme_clusters[1] if len(theme_clusters) > 1 else None
    top_players_txt = "、".join(f"「{p['player']}」({p['mentions']}篇)" for p in mentioned_players[:5]) or "暂未识别具名头部主体"
    pos_share = next((s["share_pct"] for s in sentiment_dist if s["label"] == "偏正面"), 0.0)
    neg_share = next((s["share_pct"] for s in sentiment_dist if s["label"] == "偏谨慎/风险"), 0.0)

    exec_cards: List[Dict[str, str]] = [
        {
            "tone": "navy",
            "tag": "每月报道量及最多的月份",
            "title": f"「{keyword}」逐月披露资讯 {month_count_text}" if known_months else f"「{keyword}」各月资讯量待核实",
            "body": (
                f"观察窗口为 {pub_start} 至 {pub_end}。"
                + (f"在披露总量可核对的月份中，{peak_m['month']} 资讯最多（{peak_m['count']:,} 篇）。" if comparable else "")
                + (f"最近两个完整月的环比变动为 {mom_label}。" if mom_pct is not None else "")
            ),
        },
        {
            "tone": "ok",
            "tag": "核心商业议题与叙事主线",
            "title": f"「{top_theme['theme']}」为样本中最常见的报道主题（约 {top_theme['share_pct']:.1f}%）",
            "body": (
                f"按主题筛选并合并重复报道后，共保留 {clean_count} 篇独立深度样本，报道最多的主题为「{top_theme['theme']}」"
                f"（{top_theme['count']} 篇，约 {top_theme['share_pct']:.1f}%）"
                + (f"，其次为「{second_theme['theme']}」（{second_theme['count']} 篇，约 {second_theme['share_pct']:.1f}%）" if second_theme else "")
                + f"。按标题关键词分类，偏正面约 {pos_share:.1f}%、偏谨慎/风险约 {neg_share:.1f}%。"
            ),
        },
        {
            "tone": "accent",
            "tag": "活跃头部玩家与生态共现",
            "title": f"识别 {len(mentioned_players)} 个高频提及企业/品牌主体",
            "body": (
                f"样本中声量最集中的头部玩家与产业链主体包括：{top_players_txt}。"
                + (
                    f"同题共现关系检出 {len(cooccurrence_pairs)} 组，典型联动包括「{cooccurrence_pairs[0]['pair_label']}」等，反映大模型/运营商/整机厂正加速生态协同。"
                    if cooccurrence_pairs
                    else "当前报道以单企业独立发布进展为主，建议持续跟踪跨企业联合商用签约动态。"
                )
            ),
        },
        {
            "tone": "warn" if neg_share >= 15.0 else "navy",
            "tag": "信源权威度与风险信号提示",
            "title": f"T1/T2 权威财经科技媒体占比约 {authority_share_pct:.1f}%",
            "body": (
                f"覆盖媒体渠道 {len(source_counter)} 家，头部渠道包括 {'、'.join(s['source'] + '(' + str(s['count']) + '篇)' for s in top_sources[:4])}；"
                f"样本检出「供应链与风险挑战」类报道 {theme_counter.get('供应链与风险挑战', 0)} 篇，建议重点关注量产成本、核心零部件瓶颈与商业化回款验证。"
            ),
        },
    ]

    # 7. Data Hygiene & Caliber
    findings_actions = [
        {
            "问题类型": "跨通道重复与多媒通稿折叠",
            "发现情况": f"从行业资讯多页、月度切片及关联专题共采集原始资讯 {raw_count} 条，检出跨通道及同题重复 {dedup_removed} 条。",
            "处理方式": f"按归一化标题主键自动去重折叠，保留精确转载频次与全部来源媒体清单，最终沉淀 {clean_count} 篇唯一有效报道。",
        },
        {
            "问题类型": "单次检索上限与关联专题噪声过滤",
            "发现情况": (
                f"全窗口单次检索受平台单查询 500 条上限约束；关联专题（{'、'.join(related_topics) or '无'}）中检出 {off_topic_filtered} 条低相关性泛娱乐/非赛道噪声"
                + (f"（如「{off_topic_samples[0]}」等）" if off_topic_samples else "")
                + "。"
            ),
            "处理方式": "按自然月查询各月资讯量，标明达到上限及待核实的月份，并剔除低相关性关联专题报道。",
        },
    ]
    if date_anomalies > 0:
        findings_actions.append({
            "问题类型": "发布日期格式归一化",
            "发现情况": f"检出 {date_anomalies} 条非标准或异常发布时间字段。",
            "处理方式": "已统一标准化为 YYYY-MM-DD 格式并标注异常条目。",
        })

    hygiene = {
        "raw_records": raw_count,
        "clean_records": clean_count,
        "dedup_removed": dedup_removed,
        "off_topic_filtered": off_topic_filtered,
        "anomaly_count": date_anomalies + off_topic_filtered,
        "findings_and_actions": findings_actions,
        "summary_text": (
            f"共核查多通道原始行业资讯 {raw_count} 条，去重折叠 {dedup_removed} 条、过滤关联专题低相关噪声 {off_topic_filtered} 条，"
            f"沉淀唯一有效深度报道 {clean_count} 篇。"
        ),
    }

    attn_points = [
        "公开性边界：基于公开新闻资讯渠道检索形成，未公开的闭门融资、保密合作协议与非公开产线交付数据不在覆盖范围内。",
        "月度总量与明细样本分层：月度热度展示各自然月独立查询披露的资讯量，达到单次查询上限的月份按至少披露量解读；主题聚类、玩家声量与共现基于已取得的去重样本。",
        "报道倾向与主题按标题中的关键词划分，引用个别报道前请查看原文。",
        "时效说明：观察窗口末月如未满自然月（如截至 12-08），已标注为「进行中不完整月」，月度环比比较仅在完整自然月间执行。",
    ]
    rel_desc = f"及关联专题「{'、'.join(related_topics)}」" if related_topics else ""
    caliber_formal = {
        "data_scope": (
            f"观察主题为「{keyword}」{rel_desc}，时间窗口为 {pub_start} 至 {pub_end}；"
            f"逐月查询最近 {len(months)} 个自然月，累计披露 {month_count_text}。"
            f"明细分析基于去重后的 {clean_count} 篇独立报道。"
        ),
        "reference_basis": "公开行业新闻资讯检索、专题资讯跟踪通道、媒体权威层级词典与标题商业信号规则模型。",
        "attention_points": attn_points,
        "attention_text": " ".join(f"{i}. {pt}" for i, pt in enumerate(attn_points, start=1)),
    }

    # 8. ECharts Specs (4 charts)
    charts = {
        "monthly_line": {
            "type": "line",
            "area": True,
            "x": [m["month"] + ("*" if m["partial"] else "") + ("+" if m.get("limit_reached") else "") for m in months],
            "series": [{"name": f"{keyword}月度资讯量", "data": [m["count"] for m in months]}],
        },
        "theme_hbar": {
            "type": "bar",
            "orient": "h",
            "names": [t["theme"] for t in theme_clusters[:7]][::-1],
            "values": [t["count"] for t in theme_clusters[:7]][::-1],
        },
        "player_hbar": {
            "type": "bar",
            "orient": "h",
            "names": [p["player"] for p in mentioned_players[:10]][::-1] or ["暂无高频具名主体"],
            "values": [p["mentions"] for p in mentioned_players[:10]][::-1] or [0],
        },
        "source_pie": {
            "type": "pie",
            "donut": True,
            "data": [{"name": s["source"], "value": s["count"]} for s in top_sources[:7]]
            or [{"name": "行业资讯", "value": max(1, clean_count)}],
        },
    }

    return {
        "keyword": keyword,
        "pub_start": pub_start,
        "pub_end": pub_end,
        "related_topics": list(related_topics),
        "upstream_window_total": upstream_window_total,
        "monthly_trend": months,
        "theme_clusters": theme_clusters,
        "sentiment_dist": sentiment_dist,
        "top_sources": top_sources,
        "media_tiers": media_tiers,
        "mentioned_players": mentioned_players,
        "cooccurrence_pairs": cooccurrence_pairs,
        "key_events": key_events[:18],
        "articles": articles,
        "channel_stats": dict(channel_stats or {}),
        "kpis": {
            "monthly_sum_total": monthly_sum,
            "monthly_sum_display": month_count_text,
            "upstream_window_total": upstream_window_total,
            "peak_month": peak_m["month"],
            "peak_count": peak_m["count"],
            "avg_full_month": avg_full,
            "mom_label": mom_label,
            "clean_articles": clean_count,
            "raw_articles": raw_count,
            "unique_sources": len(source_counter),
            "authority_share_pct": authority_share_pct,
            "unique_players": len(mentioned_players),
            "cooccur_pairs": len(cooccurrence_pairs),
            "top_theme": top_theme["theme"],
            "top_theme_pct": top_theme["share_pct"],
            "pos_share_pct": pos_share,
            "neg_share_pct": neg_share,
        },
        "executive_highlights": exec_cards,
        "charts": charts,
        "data_hygiene": hygiene,
        "caliber_formal": caliber_formal,
        "dry_run": dry_run,
    }


def _wrap_track_payload(model: Dict[str, Any], *, dry_run: bool, pagination: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    kw = model["keyword"]
    kpis = model["kpis"]
    cf = model["caliber_formal"]
    generated_at = dt.datetime.now().astimezone().isoformat(timespec="seconds")
    metrics = [
        {"label": "各月披露资讯量", "value": kpis["monthly_sum_display"], "hint": f"{model['pub_start']}~{model['pub_end']} 按月查询"},
        {"label": "去重报道样本", "value": f"{kpis['clean_articles']}", "hint": f"原始 {kpis['raw_articles']} 条跨来源去重"},
        {"label": "可核对月份峰值", "value": f"{kpis['peak_month']} ({kpis['peak_count']}篇)" if kpis["peak_count"] is not None else "-", "hint": "依据披露总量可核对的月份"},
        {"label": "高频提及玩家主体", "value": f"{kpis['unique_players']} 家", "hint": f"识别同题共现 {kpis['cooccur_pairs']} 组"},
        {"label": "权威媒体占比", "value": f"约 {kpis['authority_share_pct']:.1f}%", "hint": f"覆盖 {kpis['unique_sources']} 家媒体信源"},
        {"label": "主导商业主题", "value": f"{kpis['top_theme']}", "hint": f"占比约 {kpis['top_theme_pct']:.1f}%"},
    ]
    exec_lines = [f"【{c['tag']}】{c['title']}：{c['body']}" for c in model["executive_highlights"]]
    insights = [
        {"feature": c["tag"], "evidence": c["title"], "interpretation": c["body"]}
        for c in model["executive_highlights"]
    ]
    sections = ["monthly_trend", "theme_clusters", "top_sources", "mentioned_players", "key_events", "articles"]
    pop = sum(1 for s in sections if model.get(s))
    return {
        "schema_version": "v2",
        "report_type": REPORT_TYPE,
        "title": f"{kw} 赛道舆情与产业动态全景分析",
        "banner": REPORT_BANNER,
        "subject": {
            "enterprise": "",
            "keywords": kw,
            "subject_type": "track",
            "matchKeyword": kw,
            "keywordType": "track",
            "match_raw": kw,
            "resolved": True,
            "resolve_reason": "细分赛道全景追踪",
            "pub_date_begin": model["pub_start"],
            "pub_date_end": model["pub_end"],
            "related_topics": model["related_topics"],
        },
        "abstract": exec_lines[0] if exec_lines else f"「{kw}」赛道舆情与产业动态追踪分析。",
        "summary": " ".join(c["body"] for c in model["executive_highlights"][:2]),
        "executive_highlights": model["executive_highlights"],
        "executive_summary": exec_lines,
        "metrics": metrics,
        "caliber": {
            "match_target": kw,
            "match_type": f"细分赛道行业资讯与关联专题全景追踪（{model['pub_start']}~{model['pub_end']}）",
            "data_scope": cf["data_scope"],
            "reference_basis": cf["reference_basis"],
            "products": ["行业资讯检索", "资讯主题跟踪"],
            "limit": cf["attention_text"],
        },
        "core_analysis": {
            "scenario_mode": "track",
            "track_intelligence": model,
        },
        "representative_records": [
            {"标题": a["title"], "来源": a["source"], "发布日期": a["pub_date"], "主题": a["theme"], "情绪倾向": a["sentiment"]}
            for a in model["articles"][:20]
        ],
        "insights": insights,
        "data_source": {
            "mcp_server": "information-mcp-server",
            "scenario_mode": "track",
            "products": [
                {"name": "行业资讯检索", "product_id": "6a60928a935bb6a5c6bbd68f"},
                {"name": "资讯主题跟踪", "product_id": "6a60928a935bb6a5c6bbd68f"},
            ],
            "generated_at": generated_at,
            "dry_run": dry_run,
            "data_hygiene": model["data_hygiene"],
            "pagination": pagination or {},
            "enabled_modules": {"track_mode": True, "deep_probe_enabled": False},
            "quality_report": {
                "total_sections": len(sections),
                "populated_sections": pop,
                "empty_sections": len(sections) - pop,
                "coverage_pct": round(pop / max(1, len(sections)) * 100),
            },
        },
    }


def collect_topic_pages(
    topic_args: Dict[str, Any], max_pages: int, *,
    reuse: Optional[Tuple[Dict[str, Any], Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Use a same-parameter search result, including an unresolved billing outcome."""
    if reuse is not None and topic_args == reuse[0]:
        return reuse[1]
    return collect_detail_pages(
        _safe_call, "information_topic", topic_args,
        get_rows=_first_list, get_total=_safe_total, is_error=_is_api_error,
        max_pages=max_pages,
    )


def _industry_window_pagination(result: Dict[str, Any], begin: str, end: str) -> Dict[str, Any]:
    info = {**result["_pagination"], "window_start": begin, "window_end": end}
    total = _safe_total(result)
    if total is not None and total >= INDUSTRY_WINDOW_LIMIT:
        info["window_reported_total"] = total
        info["window_limit_reached"] = True
        info["window_latest_reported_total"] = info["latest_total"]
        for field in ("upstream_total", "total_pages", "remaining_rows", "remaining_pages", "unfetched_rows"):
            info[field] = None
        if info["stop_reason"] != "total_changed":
            info["latest_total"] = None
        if info["stop_reason"] in ("max_pages", "total_exhausted"):
            info["stop_reason"] = "capped_total"
        info["source_exhausted"] = False
    return info


def _monthly_page_budgets(windows: Sequence[Tuple[str, str, str]], budget: int) -> Dict[str, int]:
    count = min(len(windows), budget)
    if count == 1:
        return {windows[-1][0]: budget}
    per_month, remainder = divmod(budget, count)
    return {
        windows[i * (len(windows) - 1) // (count - 1)][0]: per_month + int(i >= count - remainder)
        for i in range(count)
    }


def _validated_topic_rows(
    result: Dict[str, Any], meta: Dict[str, Any], begin: str, end: str,
) -> List[Dict[str, Any]]:
    rows = _first_list(result)
    verified: List[Dict[str, Any]] = []
    publications: set[Tuple[str, str, str, str]] = set()
    for row in rows:
        raw_date = row.get("informationPublishTime") or row.get("newsPublishTime") or row.get("publishTime")
        day, anomaly = normalize_pub_date(raw_date)
        try:
            in_window = dt.date.fromisoformat(day).isoformat() == day and begin <= day <= end
        except ValueError:
            in_window = False
        if in_window and not anomaly:
            verified.append(row)
            publications.add((
                norm_headline(_text(row.get("informationTitle") or row.get("newsTitle") or row.get("title"), "")),
                _text(row.get("informationSource") or row.get("newsSource") or row.get("source"), ""),
                day,
                _text(row.get("informationLink") or row.get("newsLink") or row.get("link"), ""),
            ))
    meta["date_verified_rows"] = len(verified)
    meta["date_unverified_rows"] = len(rows) - len(verified)
    meta["duplicate_publications"] = len(verified) - len(publications)
    meta["rows_scanned"] = len(verified)
    if len(verified) < len(rows):
        for field in ("upstream_total", "latest_total", "total_pages", "remaining_rows", "remaining_pages", "unfetched_rows"):
            meta[field] = None
        meta["source_exhausted"] = False
        if meta["stop_reason"] in ("total_exhausted", "max_pages", "capped_total"):
            meta["stop_reason"] = "window_date_mismatch"
    elif meta["duplicate_publications"]:
        meta["source_exhausted"] = False
        if meta["stop_reason"] in ("total_exhausted", "max_pages"):
            meta["stop_reason"] = "duplicate_publications"
    return verified


@paid_call_scope
def collect_track_bundle(
    keyword: str,
    *,
    pub_start: Optional[str] = None,
    pub_end: Optional[str] = None,
    related_topics: Optional[Sequence[str]] = None,
    max_pages: int = 6,
    page_size: int = 20,
    monthly_samples: bool = False,
    related_topic_pages: Optional[int] = None,
    related_topic_monthly_samples: bool = False,
) -> Dict[str, Any]:
    """Collect multi-page live industry news + monthly slices + related topic articles for a track."""
    kw = (keyword or "").strip()
    if not kw:
        raise ValueError("赛道追踪模式必须提供关键词（--enterprise 或 --track）")
    end_d = pub_end or dt.date.today().isoformat()
    if not pub_start:
        try:
            d_end = dt.date.fromisoformat(end_d[:10])
        except Exception:
            d_end = dt.date.today()
        pub_start = (d_end - dt.timedelta(days=180)).isoformat()

    rel_list = list(dict.fromkeys(str(x).strip() for x in (related_topics or []) if str(x).strip() and str(x).strip() != kw))
    if not rel_list and kw in DEFAULT_RELATED_TOPICS:
        rel_list = list(DEFAULT_RELATED_TOPICS[kw])

    ps = max(10, min(int(page_size or 20), 50))
    pages_budget = max(1, min(int(max_pages or 6), 10))
    if related_topic_pages is not None and (type(related_topic_pages) is not int or not 1 <= related_topic_pages <= 50):
        raise ValueError("关联专题页数必须为 1 至 50 的整数")
    validate_topic_dates = related_topic_pages is not None or related_topic_monthly_samples
    if monthly_samples or validate_topic_dates:
        try:
            first_date, last_date = dt.date.fromisoformat(pub_start), dt.date.fromisoformat(end_d)
            if first_date > last_date or first_date.isoformat() != pub_start or last_date.isoformat() != end_d:
                raise ValueError
        except ValueError as exc:
            raise ValueError("逐月采样需要有效的 YYYY-MM-DD 日期范围，起始时间须早于或等于截止时间") from exc
    m_windows = _month_windows(pub_start, end_d)

    raw_articles: List[Dict[str, Any]] = []
    channel_stats: Dict[str, Dict[str, Any]] = {}
    pagination_meta: Dict[str, Any] = {}

    ind_args = {"matchKeyword": kw, "pubDateBegin": pub_start, "pubDateEnd": end_d, "pageSize": ps}
    industry_first_page: Any = None
    read_first = False

    def industry_page(tool: str, args: Dict[str, Any]) -> Any:
        nonlocal industry_first_page, read_first
        is_original_first = args == {**ind_args, "pageIndex": 1}
        if is_original_first and read_first:
            return industry_first_page
        result = _safe_call(tool, args, timeout=35) if args["pageSize"] == 5 else _safe_call(tool, args)
        if is_original_first:
            industry_first_page, read_first = result, True
        return result

    def fetch_window(args: Dict[str, Any], budget: int) -> Dict[str, Any]:
        return collect_detail_pages(
            industry_page, "information_industry_news", args,
            get_rows=_first_list, get_total=_safe_total, is_error=_is_api_error, max_pages=budget,
        )

    probe_first = monthly_samples and len(m_windows) > 1 and pages_budget > 1
    ind_res = fetch_window(ind_args, 1 if probe_first else pages_budget)
    month_budgets: Dict[str, int] = {}
    if probe_first and ind_res["_pagination"]["stop_reason"] in ("max_pages", "total_exhausted"):
        if (_safe_total(ind_res) or 0) >= INDUSTRY_WINDOW_LIMIT:
            month_budgets = _monthly_page_budgets(m_windows, pages_budget - 1)
        elif ind_res["_pagination"]["stop_reason"] == "max_pages":
            probe_info = ind_res["_pagination"]
            ind_res = fetch_window(ind_args, pages_budget)
            account_for_probe(ind_res["_pagination"], probe_info)

    ind_rows = _first_list(ind_res)
    ind_total = _safe_total(ind_res)
    for r in ind_rows:
        rc = dict(r)
        rc["_channel"] = "行业资讯"
        rc["_is_related_topic"] = False
        rc["_topic_keyword"] = kw
        raw_articles.append(rc)
    channel_stats["行业资讯"] = {"total": ind_total, "fetched": len(ind_rows), "pages": (ind_res.get("_pagination") or {}).get("pages_fetched", 1)}
    pagination_meta["行业资讯检索"] = _industry_window_pagination(ind_res, pub_start, end_d)

    monthly_slices: List[Dict[str, Any]] = []
    industry_pending = ind_res["_pagination"]["stop_reason"] == "billing_unconfirmed"
    monthly_probes = 0
    for mo_lbl, m_beg, m_end in m_windows:
        y_i, m_i = int(mo_lbl[:4]), int(mo_lbl[5:7])
        full_last = dt.date(y_i, m_i, calendar.monthrange(y_i, m_i)[1]).isoformat()
        full_first = f"{mo_lbl}-01"
        is_partial = (m_beg > full_first) or (m_end < full_last)
        same_window = m_beg == pub_start and m_end == end_d
        month_budget = month_budgets.get(mo_lbl)
        month_args = {**ind_args, "pubDateBegin": m_beg, "pubDateEnd": m_end}
        if industry_pending:
            m_res = None
        elif same_window:
            m_res = ind_res
        elif month_budget:
            m_res = fetch_window(month_args, month_budget)
            pagination_meta[f"行业资讯检索({mo_lbl})"] = _industry_window_pagination(m_res, m_beg, m_end)
            industry_pending = m_res["_pagination"]["stop_reason"] == "billing_unconfirmed"
        else:
            monthly_probes += 1
            m_res = industry_page(
                "information_industry_news",
                {**month_args, "pageIndex": 1, "pageSize": 5},
            )
            industry_pending = billing_unconfirmed(m_res) is not None
        detail_meta = m_res.get("_pagination", {}) if isinstance(m_res, dict) else {}
        m_tot = _safe_total(m_res)
        if isinstance(m_res, dict) and not _first_list(m_res) and m_res.get("query_empty") is True:
            m_tot = 0
        if detail_meta.get("stop_reason") in ("total_changed", "count_mismatch", "billing_unconfirmed"):
            m_tot = None
        m_rows = [] if same_window or (month_budgets and not month_budget) else _first_list(m_res)
        monthly_slices.append({
            "month": mo_lbl, "start": m_beg, "end": m_end, "count": m_tot, "partial": is_partial,
            "limit_reached": m_tot is not None and m_tot >= INDUSTRY_WINDOW_LIMIT,
        })
        for r in m_rows:
            rc = dict(r)
            rc["_channel"] = f"月度精选({mo_lbl})"
            rc["_is_related_topic"] = False
            rc["_topic_keyword"] = kw
            raw_articles.append(rc)

    # 3. The main topic shares the industry query. Record reuse without duplicating article evidence.
    channel_stats[f"专题-{kw}"] = {
        "total": ind_total,
        "fetched": 0,
        "reused_rows": len(_first_list(industry_first_page)) if read_first else min(len(ind_rows), ps),
        "reused_from": "行业资讯首页",
    }

    # 4. Each related topic has a separate budget for its original window and monthly samples.
    rel_pages = related_topic_pages if related_topic_pages is not None else max(1, min(3, pages_budget // 2))
    topic_sampling: Dict[str, Any] = {}
    topic_pending = False
    for rkw in rel_list[:2]:
        if topic_pending:
            break
        rel_args = {**ind_args, "matchKeyword": rkw}
        split_probe = related_topic_monthly_samples and len(m_windows) > 1 and rel_pages > 1
        rel_res = collect_topic_pages(rel_args, 1 if split_probe else rel_pages)
        rel_budgets: Dict[str, int] = {}
        if split_probe and rel_res["_pagination"]["stop_reason"] in ("max_pages", "total_exhausted"):
            if (_safe_total(rel_res) or 0) >= INDUSTRY_WINDOW_LIMIT:
                rel_budgets = _monthly_page_budgets(m_windows, rel_pages - 1)
            elif rel_res["_pagination"]["stop_reason"] == "max_pages":
                probe = rel_res["_pagination"]
                rel_res = collect_topic_pages(rel_args, rel_pages)
                account_for_probe(rel_res["_pagination"], probe)
        rel_label = f"关联专题({rkw})"
        rel_meta = _industry_window_pagination(rel_res, pub_start, end_d)
        pagination_meta[rel_label] = rel_meta
        rel_rows = _validated_topic_rows(rel_res, rel_meta, pub_start, end_d) if validate_topic_dates else _first_list(rel_res)
        topic_pending = rel_meta["stop_reason"] in ("billing_unconfirmed", "checkpoint_interrupted")
        channel_stats[f"关联专题-{rkw}"] = {
            "total": rel_meta["upstream_total"], "fetched": len(rel_rows),
            "window_limit_reached": bool(rel_meta.get("window_limit_reached")),
        }
        topic_sampling[rkw] = {
            "detail_page_budget": rel_pages,
            "original_window_page_budget": rel_meta["max_pages"],
            "monthly_detail_page_budgets": rel_budgets,
        }
        raw_articles.extend(
            {**r, "_channel": f"关联专题-{rkw}", "_is_related_topic": True, "_topic_keyword": rkw}
            for r in rel_rows
        )
        for mo_lbl, m_beg, m_end in m_windows:
            if topic_pending or mo_lbl not in rel_budgets:
                continue
            month_res = collect_topic_pages({**rel_args, "pubDateBegin": m_beg, "pubDateEnd": m_end}, rel_budgets[mo_lbl])
            month_meta = _industry_window_pagination(month_res, m_beg, m_end)
            pagination_meta[f"{rel_label}({mo_lbl})"] = month_meta
            month_rows = _validated_topic_rows(month_res, month_meta, m_beg, m_end)
            channel_stats[f"关联专题-{rkw}({mo_lbl})"] = {
                "total": month_meta["upstream_total"], "fetched": len(month_rows),
                "window_limit_reached": bool(month_meta.get("window_limit_reached")),
            }
            raw_articles.extend(
                {**r, "_channel": f"关联专题-{rkw}({mo_lbl})", "_is_related_topic": True, "_topic_keyword": rkw}
                for r in month_rows
            )
            topic_pending = month_meta["stop_reason"] in ("billing_unconfirmed", "checkpoint_interrupted")

    model = build_track_intelligence_model(
        keyword=kw,
        pub_start=pub_start,
        pub_end=end_d,
        related_topics=rel_list,
        monthly_slices=monthly_slices,
        raw_articles=raw_articles,
        upstream_window_total=ind_total,
        channel_stats=channel_stats,
        dry_run=False,
    )
    if pagination_meta["行业资讯检索"].get("window_limit_reached"):
        model["caliber_formal"]["data_scope"] += (
            f"原日期窗口单次披露 {ind_total:,} 条，达到查询上限，本次在该窗口取得 {len(ind_rows):,} 条。"
        )
    if month_budgets:
        model["caliber_formal"]["data_scope"] += f"明细页数分配至 {'、'.join(month_budgets)}，各入选月份从本月结果首页开始采集。"
    for rkw, sampling in topic_sampling.items():
        rel_label = f"关联专题({rkw})"
        info = pagination_meta[rel_label]
        if info.get("window_limit_reached"):
            model["caliber_formal"]["data_scope"] += (
                f"关联专题「{rkw}」原日期窗口单次披露 {info['window_reported_total']:,} 条，达到查询上限。"
            )
        sampled = [month for month in sampling["monthly_detail_page_budgets"] if f"{rel_label}({month})" in pagination_meta]
        if sampled:
            month_rows = sum(pagination_meta[f"{rel_label}({month})"]["rows_scanned"] for month in sampled)
            model["caliber_formal"]["data_scope"] += (
                f"关联专题「{rkw}」补样月份为 {'、'.join(sampled)}，取得日期可核对的 {month_rows:,} 条报道，合并后按标题折叠。"
            )
    report = _wrap_track_payload(model, dry_run=False, pagination=pagination_meta)
    report["data_source"]["track_window_sampling"] = {
        "mode": "monthly_samples" if month_budgets else "original_window",
        "detail_page_budget": pages_budget,
        "original_window_page_budget": ind_res["_pagination"]["max_pages"],
        "monthly_detail_page_budgets": month_budgets,
        "monthly_probe_requests": monthly_probes,
    }
    if topic_sampling:
        report["data_source"]["related_topic_sampling"] = topic_sampling
    if industry_pending:
        report["data_source"]["billing_status"] = "unconfirmed"
    return report


def build_dry_run_track_bundle(
    keyword: str = "人形机器人",
    *,
    pub_start: Optional[str] = None,
    pub_end: Optional[str] = None,
    related_topics: Optional[Sequence[str]] = None,
) -> Dict[str, Any]:
    kw = (keyword or "人形机器人").strip()
    ps = pub_start or "2026-06-01"
    pe = pub_end or "2026-12-08"
    rels = list(related_topics) if related_topics else DEFAULT_RELATED_TOPICS.get(kw, ["智能制造"])
    monthly = [
        {"month": "2026-06", "start": "2026-06-01", "end": "2026-06-30", "count": 96, "partial": False},
        {"month": "2026-07", "start": "2026-07-01", "end": "2026-07-31", "count": 134, "partial": False},
        {"month": "2026-08", "start": "2026-08-01", "end": "2026-08-31", "count": 248, "partial": False},
        {"month": "2026-09", "start": "2026-09-01", "end": "2026-09-30", "count": 142, "partial": False},
        {"month": "2026-10", "start": "2026-10-01", "end": "2026-10-31", "count": 115, "partial": False},
        {"month": "2026-11", "start": "2026-11-01", "end": "2026-11-30", "count": 168, "partial": False},
        {"month": "2026-12", "start": "2026-12-01", "end": "2026-12-08", "count": 38, "partial": True},
    ]
    sample_articles = [
        {"informationTitle": f"天翼电信联合优必选发布{kw}商用服务新品，首批启动全国门店拓展（样例）", "informationSource": "IT之家", "informationPublishTime": "2026-12-06", "_channel": "行业资讯", "_is_related_topic": False, "_topic_keyword": kw},
        {"informationTitle": f"宇树科技宣布新一代{kw}量产产线投产，年产能迈向万台规模（样例）", "informationSource": "36氪", "informationPublishTime": "2026-11-22", "_channel": "行业资讯", "_is_related_topic": False, "_topic_keyword": kw},
        {"informationTitle": f"智元机器人完成新一轮战略融资，携手华为推进工业场景联合交付（样例）", "informationSource": "财联社", "informationPublishTime": "2026-10-18", "_channel": "行业资讯", "_is_related_topic": False, "_topic_keyword": kw},
        {"informationTitle": f"DeepSeek 持续加码{rels[0]}大模型研发，海天瑞声等产业链标的大涨（样例）", "informationSource": "第一财经", "informationPublishTime": "2026-12-05", "_channel": f"关联专题-{rels[0]}", "_is_related_topic": True, "_topic_keyword": rels[0]},
        {"informationTitle": f"{kw}供应链成本与灵巧手触觉瓶颈仍是规模商用核心挑战（样例）", "informationSource": "界面新闻", "informationPublishTime": "2026-09-14", "_channel": "月度精选(2026-09)", "_is_related_topic": False, "_topic_keyword": kw},
        {"informationTitle": f"小鹏{kw}开启小批量试生产，聚焦总装产线巡检与物流分拣（样例）", "informationSource": "证券时报", "informationPublishTime": "2026-08-21", "_channel": "月度精选(2026-08)", "_is_related_topic": False, "_topic_keyword": kw},
        {"informationTitle": f"工信部发布{kw}行业标准征求意见稿，明确安全与评测规范（样例）", "informationSource": "新华社", "informationPublishTime": "2026-07-12", "_channel": "月度精选(2026-07)", "_is_related_topic": False, "_topic_keyword": kw},
    ]
    model = build_track_intelligence_model(
        keyword=kw,
        pub_start=ps,
        pub_end=pe,
        related_topics=rels,
        monthly_slices=monthly,
        raw_articles=sample_articles,
        upstream_window_total=500,
        dry_run=True,
    )
    return _wrap_track_payload(model, dry_run=True)


# --------------------------------------------------------------------------- #
# Scenario B: Multi-Peer Comparison Model & Collector (`--compare`)
# --------------------------------------------------------------------------- #

def _parse_monitor_stats(monitor_stats: Any) -> Tuple[Dict[str, int], Dict[str, Dict[str, int]]]:
    s = monitor_stats if isinstance(monitor_stats, Mapping) and not _is_api_error(monitor_stats) else {}
    raw_ss = s.get("newsSentimentStats") if isinstance(s.get("newsSentimentStats"), Mapping) else {}
    sent = {
        "positive": _to_int(raw_ss.get("positive")),
        "negative": _to_int(raw_ss.get("negative")),
        "neutral": _to_int(raw_ss.get("neutral")),
        "unknown": _to_int(raw_ss.get("unknown")),
    }
    sent["total"] = sent["positive"] + sent["negative"] + sent["neutral"] + sent["unknown"]

    trend_map: Dict[str, Dict[str, int]] = {}
    nt = s.get("newsSentimentTrend")
    if isinstance(nt, list):
        for item in nt:
            if isinstance(item, Mapping) and item.get("month"):
                mo = _text(item.get("month"))
                st = item.get("stats") if isinstance(item.get("stats"), Mapping) else {}
                p = _to_int(st.get("positive"))
                n = _to_int(st.get("negative"))
                u = _to_int(st.get("neutral"))
                trend_map[mo] = {"positive": p, "negative": n, "neutral": u, "total": p + n + u}
    elif isinstance(nt, Mapping) and isinstance(nt.get("month"), list):
        months = nt.get("month") or []
        stats_list = nt.get("stats") if isinstance(nt.get("stats"), list) else []
        for idx, mo in enumerate(months):
            st = stats_list[idx] if idx < len(stats_list) and isinstance(stats_list[idx], Mapping) else {}
            p = _to_int(st.get("positive"))
            n = _to_int(st.get("negative"))
            u = _to_int(st.get("neutral"))
            trend_map[_text(mo)] = {"positive": p, "negative": n, "neutral": u, "total": p + n + u}
    return sent, trend_map


_SENT_ENUM = {"0": "负面", "1": "正面", "2": "中性", "3": "未知", 0: "负面", 1: "正面", 2: "中性", 3: "未知"}


def build_peer_compare_model(
    peer_inputs: Sequence[Mapping[str, Any]],
    *,
    hygiene_audits: Optional[Sequence[Mapping[str, Any]]] = None,
    dry_run: bool = False,
) -> Dict[str, Any]:
    """Build multi-peer sentiment, operational trends, financing & dual-track litigation comparison."""
    peers: List[Dict[str, Any]] = []
    all_months: set[str] = set()
    co_matrix: Dict[str, Dict[str, int]] = {}  # entity_name -> peer_short -> count
    co_type: Dict[str, str] = {}
    recent_ledger: List[Dict[str, Any]] = []
    peer_full_set = {str(pi.get("name") or "").strip() for pi in peer_inputs}
    peer_short_set = {short_company_name(n) for n in peer_full_set}

    for pi in peer_inputs:
        name = _text(pi.get("name"))
        sname = short_company_name(name)
        sent, trend_map = _parse_monitor_stats(pi.get("monitor_stats"))
        all_months.update(trend_map.keys())
        news_items = [x for x in (pi.get("news_items") or []) if isinstance(x, Mapping)]
        news_total = _to_int(pi.get("news_total")) or sent["total"] or len(news_items)
        probe = pi.get("probe") if isinstance(pi.get("probe"), Mapping) else {}
        dual = probe.get("risk_dual_track") if isinstance(probe.get("risk_dual_track"), Mapping) else {}
        dims = dual.get("dimensions") if isinstance(dual.get("dimensions"), Mapping) else {}
        jud = probe.get("judicial") if isinstance(probe.get("judicial"), Mapping) else {}

        # Sentiment shares
        tot_s = max(1, sent["total"])
        pos_pct = round(sent["positive"] / tot_s * 100.0, 1) if sent["total"] else 0.0
        neg_pct = round(sent["negative"] / tot_s * 100.0, 1) if sent["total"] else 0.0
        neu_pct = round(sent["neutral"] / tot_s * 100.0, 1) if sent["total"] else 0.0
        net_ratio = round((sent["positive"] - sent["negative"]) / tot_s * 100.0, 1) if sent["total"] else 0.0

        # 12m trend totals
        trend_12m_total = sum(v["total"] for v in trend_map.values())
        trend_12m_neg = sum(v["negative"] for v in trend_map.values())

        # Topic, Media Authority & Co-mentions from recent company news
        topic_cnt: Counter = Counter()
        tier_cnt: Counter = Counter()
        peer_co: Counter = Counter()
        for row in news_items:
            ttl = _text(row.get("newsTitle") or row.get("informationTitle") or row.get("title"))
            src = _text(row.get("newsSource") or row.get("informationSource") or row.get("source"))
            pdate = _text(row.get("newsPublishTime") or row.get("informationPublishTime") or row.get("publishTime"))[:10]
            s_lbl = _SENT_ENUM.get(row.get("sentimentLabel"), _text(row.get("sentimentLabel"), "-"))
            brief = _text(row.get("newsBrief") or row.get("informationBrief"), "")
            tp = _classify_topic(f"{ttl} {brief}")
            tier = _media_tier(src)
            topic_cnt[tp] += 1
            tier_cnt[tier] += 1

            for ent in (row.get("relatedEnterprises") or []):
                if not isinstance(ent, Mapping):
                    continue
                ename = _text(ent.get("name"), "")
                if not ename or ename == name or ename in peer_full_set or short_company_name(ename) in peer_short_set:
                    continue
                peer_co[ename] += 1
                co_type.setdefault(ename, "企业" if str(ent.get("entityType") or "").lower() in ("enterprise", "company", "") else _text(ent.get("entityType")))
                co_matrix.setdefault(ename, {})
                co_matrix[ename][sname] = co_matrix[ename].get(sname, 0) + 1

            recent_ledger.append({
                "peer": sname,
                "peer_full": name,
                "pub_date": pdate,
                "title": ttl,
                "source": src,
                "media_tier": tier,
                "sentiment": s_lbl,
                "topic": tp,
                "reprint_count": int(row.get("_reprint_count") or 1),
            })

        n_art = max(1, len(news_items))
        t1_t2 = sum(v for k, v in tier_cnt.items() if k.startswith(("T1", "T2")))
        auth_pct = round(t1_t2 / n_art * 100.0, 1) if news_items else 0.0
        top_topic = topic_cnt.most_common(1)[0][0] if topic_cnt else "-"

        # Operational trends & financing
        trend_tags = list(probe.get("trend_tags") or [])
        fin_count = _to_int(probe.get("financing_count"))
        fin_samples = list(probe.get("financing_samples") or [])
        latest_fin = (
            f"{fin_samples[0].get('round', '-')}｜{fin_samples[0].get('date', '-')}｜{fin_samples[0].get('amount', '-')}"
            if fin_samples
            else "暂未披露"
        )

        # Dual-track litigation risk breakdown (Current 12m vs Historical >12m)
        ed_tot = _to_int(jud.get("dishonest"))
        lim_tot = _to_int(jud.get("limited"))
        enf_tot = _to_int(jud.get("enforcement"))
        enf_cur = _to_int((dims.get("enforcement") or {}).get("current"))
        enf_hist = _to_int((dims.get("enforcement") or {}).get("historical"))
        enf_hist_latest = str((dims.get("enforcement") or {}).get("latest_historical") or "-")
        jd_cur = _to_int((dims.get("judgments") or {}).get("current"))
        jd_hist = _to_int((dims.get("judgments") or {}).get("historical"))
        kt_cur = _to_int((dims.get("court_hearings") or {}).get("current"))
        kt_hist = _to_int((dims.get("court_hearings") or {}).get("historical"))
        ca_cur = sum(_to_int(x.get("count")) for x in (dual.get("current_items") or []) if "法院公告" in str(x.get("category") or ""))
        ca_hist = sum(_to_int(x.get("count")) for x in (dual.get("historical_items") or []) if "法院公告" in str(x.get("category") or ""))
        cur_redlines = ed_tot + lim_tot + enf_cur
        cur_routine_lit = jd_cur + kt_cur + ca_cur

        # Cleanliness score (0..100) anchored primarily on CURRENT severe redlines, softly penalizing recent routine litigation
        if cur_redlines > 0:
            clean_score = max(20.0, 55.0 - cur_redlines * 10.0)
        else:
            clean_score = max(65.0, 100.0 - min(30.0, cur_routine_lit * 0.45))

        peers.append({
            "name": name,
            "short_name": sname,
            "news_total": news_total,
            "positive": sent["positive"],
            "negative": sent["negative"],
            "neutral": sent["neutral"],
            "pos_pct": pos_pct,
            "neg_pct": neg_pct,
            "neu_pct": neu_pct,
            "net_ratio": net_ratio,
            "trend_map": trend_map,
            "trend_12m_total": trend_12m_total,
            "trend_12m_neg": trend_12m_neg,
            "sample_clean_count": len(news_items),
            "authority_pct": auth_pct,
            "top_topic": top_topic,
            "trend_tags": trend_tags,
            "trend_tag_count": len(trend_tags),
            "trend_tags_display": "、".join(trend_tags[:6]) or "暂未返回动向标签",
            "financing_count": fin_count,
            "latest_financing": latest_fin,
            "financing_samples": fin_samples,
            "judicial_totals": {
                "dishonest": ed_tot,
                "limited": lim_tot,
                "enforcement": enf_tot,
                "hearings": _to_int(jud.get("hearings")),
                "judgements": _to_int(jud.get("judgements")),
                "announcements": _to_int(jud.get("announcements")),
            },
            "risk_dual": {
                "cutoff_date": str(dual.get("cutoff_date") or ""),
                "verdict": str(dual.get("verdict") or "低风险清洁"),
                "current_redlines": cur_redlines,
                "current_enforcement": enf_cur,
                "historical_enforcement": enf_hist if (enf_hist or enf_cur) else enf_tot,
                "historical_enforcement_latest": enf_hist_latest,
                "current_judgments": jd_cur,
                "historical_judgments": jd_hist,
                "current_hearings": kt_cur,
                "historical_hearings": kt_hist,
                "current_announcements": ca_cur,
                "historical_announcements": ca_hist,
                "current_routine_total": cur_routine_lit,
                "current_items": list(dual.get("current_items") or []),
                "historical_items": list(dual.get("historical_items") or []),
            },
            "risk_clean_score": round(clean_score, 1),
            "_top_co": peer_co.most_common(12),
        })

    # Shared month axis (sorted, up to 12 most recent months)
    shared_months = sorted(all_months)[-12:] if all_months else []
    monthly_total_series = [
        {"name": p["short_name"], "data": [p["trend_map"].get(m, {}).get("total", 0) for m in shared_months]}
        for p in peers
    ]
    monthly_neg_series = [
        {"name": p["short_name"], "data": [p["trend_map"].get(m, {}).get("negative", 0) for m in shared_months]}
        for p in peers
    ]

    # Overlapping & exclusive co-mentioned entities
    overlapping_entities: List[Dict[str, Any]] = []
    for ename, per_peer in co_matrix.items():
        if len(per_peer) >= 2:
            tot_m = sum(per_peer.values())
            breakdown = {p["short_name"]: per_peer.get(p["short_name"], 0) for p in peers}
            overlapping_entities.append({
                "entity": ename,
                "type": co_type.get(ename, "企业"),
                "peers_matched": len(per_peer),
                "total_mentions": tot_m,
                "breakdown_display": " ｜ ".join(f"{k}: {v}次" for k, v in breakdown.items()),
            })
    overlapping_entities.sort(key=lambda x: (-x["peers_matched"], -x["total_mentions"], x["entity"]))

    exclusive_entities: List[Dict[str, Any]] = []
    for p in peers:
        top_co = p.pop("_top_co", [])
        for ename, cnt in top_co:
            if len(co_matrix.get(ename, {})) == 1:
                exclusive_entities.append({
                    "owner": p["short_name"],
                    "entity": ename,
                    "type": co_type.get(ename, "企业"),
                    "count": cnt,
                })

    # Aggregated risk_dual_track across peers (for top-level payload & v2_visual_kit)
    agg_cur_items: List[Dict[str, Any]] = []
    agg_hist_items: List[Dict[str, Any]] = []
    cut_ref = next((p["risk_dual"]["cutoff_date"] for p in peers if p["risk_dual"]["cutoff_date"]), (dt.date.today() - dt.timedelta(days=365)).isoformat())
    total_cur_redlines = sum(p["risk_dual"]["current_redlines"] for p in peers)
    total_hist_enf = sum(p["risk_dual"]["historical_enforcement"] for p in peers)
    for p in peers:
        rd = p["risk_dual"]
        sn = p["short_name"]
        if rd["current_redlines"] > 0:
            agg_cur_items.append({
                "category": f"{sn} · 失信、限高及近期执行",
                "count": rd["current_redlines"],
                "severity": "high",
                "label": f"存在失信/限高或近12月新增被执行 {rd['current_redlines']} 条，需优先核验",
            })
        elif rd["current_routine_total"] > 0:
            agg_cur_items.append({
                "category": f"{sn} · 近12月一般涉诉",
                "count": rd["current_routine_total"],
                "severity": "medium",
                "label": f"当前失信 0 / 限高 0 / 近12月被执行 0；近12月常规涉诉（文书 {rd['current_judgments']} / 公告 {rd['current_announcements']} / 近期开庭样本 {rd['current_hearings']}）",
            })
        if rd["historical_enforcement"] > 0:
            agg_hist_items.append({
                "category": f"{sn} · 历史被执行（12月前）",
                "count": rd["historical_enforcement"],
                "label": f"累计历史被执行 {p['judicial_totals']['enforcement']} 条（均发生在 {rd['historical_enforcement_latest']} 及以前，属历史陈案背景参考）",
            })
    agg_verdict = (
        f"对标组失信、限高及近期执行合计 {total_cur_redlines} 条（需立即排查）"
        if total_cur_redlines > 0
        else f"对标组当前均无失信/限高/近12月新增被执行记录（历史陈年被执行合计 {total_hist_enf} 条已隔离归档）"
    )
    risk_dual_track = {
        "cutoff_date": cut_ref,
        "months": 12,
        "verdict": agg_verdict,
        "current_count": len(agg_cur_items),
        "historical_count": len(agg_hist_items),
        "current_items": agg_cur_items,
        "historical_items": agg_hist_items,
    }

    # 5-Axis Radar Chart (relative normalization 0..100)
    max_vol = max((p["news_total"] for p in peers), default=1) or 1
    max_pos = max((p["pos_pct"] for p in peers), default=1.0) or 1.0
    max_auth = max((p["authority_pct"] for p in peers), default=1.0) or 1.0
    max_tr = max((p["trend_tag_count"] for p in peers), default=1) or 1
    radar_indicators = [
        {"name": "全量声量体量", "max": 100},
        {"name": "正面舆情占比", "max": 100},
        {"name": "权威媒体占比", "max": 100},
        {"name": "经营扩张动能", "max": 100},
        {"name": "近期司法记录对应的评分", "max": 100},
    ]
    radar_series = [
        {
            "name": p["short_name"],
            "value": [
                round(p["news_total"] / max_vol * 100.0, 1),
                round(p["pos_pct"] / max_pos * 100.0, 1),
                round(p["authority_pct"] / max_auth * 100.0, 1),
                round(p["trend_tag_count"] / max_tr * 100.0, 1),
                p["risk_clean_score"],
            ],
        }
        for p in peers
    ]

    recent_ledger.sort(key=lambda r: (r["pub_date"], r["reprint_count"]), reverse=True)

    # Executive Highlights (4 crisp conclusion cards)
    vol_leader = max(peers, key=lambda p: p["news_total"]) if peers else {}
    pos_leader = max(peers, key=lambda p: p["net_ratio"]) if peers else {}
    trend_leader = max(peers, key=lambda p: (p["trend_tag_count"], p["financing_count"])) if peers else {}

    exec_cards: List[Dict[str, str]] = []
    if peers:
        vol_txt = "；".join(
            f"「{p['short_name']}」全量舆情 {p['news_total']:,} 条（正面 {p['pos_pct']:.1f}% / 负面 {p['neg_pct']:.1f}%，净情感 {p['net_ratio']:+.1f}%）"
            for p in peers
        )
        exec_cards.append({
            "tone": "navy",
            "tag": "全量声量与情感结构对标",
            "title": f"「{vol_leader.get('short_name', '-')}」总声量领先，「{pos_leader.get('short_name', '-')}」净情感最优",
            "body": f"{vol_txt}。各方负面标签占比均处于较低水平，但在正面传播转化效率与权威媒体覆盖上存在分化。",
        })
        op_txt = "；".join(
            f"「{p['short_name']}」近3–12月活跃动向 {p['trend_tag_count']} 项（历史融资 {p['financing_count']} 轮）"
            for p in peers
        )
        exec_cards.append({
            "tone": "ok",
            "tag": "经营扩张动能与资本节奏",
            "title": f"「{trend_leader.get('short_name', '-')}」经营扩张与资本信号最密集",
            "body": f"{op_txt}。结合近期人员扩张、新设主体、拓展城市、异地中标与新增资质标签，可辅助判断各同行产能与市场推进节奏。",
        })
        risk_txt = "；".join(
            f"「{p['short_name']}」失信、限高及近期执行 {p['risk_dual']['current_redlines']} 条 / 历史被执行 {p['judicial_totals']['enforcement']} 条（最新 {p['risk_dual']['historical_enforcement_latest']}）"
            for p in peers
        )
        exec_cards.append({
            "tone": "warn" if total_cur_redlines > 0 else "accent",
            "tag": "近期与历史司法记录",
            "title": "近期与历史司法记录对照",
            "body": (
                f"经 12 个月窗口切分（切分点 {cut_ref}）：{risk_txt}。"
                + (
                    "请按案号核对当前有效或近期新增记录的进展。"
                    if total_cur_redlines > 0
                    else "三家企业在本次查询范围内均未见失信、限高或近 12 个月新增执行记录；高累计历史被执行（如多年前陈案）已隔离至历史参考层，当前关注点应聚焦近12个月常规涉诉（专利/合同/劳动纠纷）动向。"
                )
            ),
        })
        if overlapping_entities:
            ov_txt = "、".join(f"「{x['entity']}」" for x in overlapping_entities[:4])
            exec_cards.append({
                "tone": "accent",
                "tag": "共现生态与关联网络",
                "title": f"检出 {len(overlapping_entities)} 家多家企业报道共同提及的主体",
                "body": f"在近期 {sum(p['sample_clean_count'] for p in peers)} 篇去重新闻样本中，多家企业高频共现的生态/行业伙伴包括 {ov_txt} 等，反映同行在行业协会、上游供应链或头部车企客户侧的交集程度。",
            })
        else:
            exec_cards.append({
                "tone": "accent",
                "tag": "报道主题与媒体格局",
                "title": "权威媒体覆盖与议题焦点分化",
                "body": "；".join(
                    f"「{p['short_name']}」权威媒体占比约 {p['authority_pct']:.1f}%（主议题：{p['top_topic']}）"
                    for p in peers
                ) + "。",
            })

    # Hygiene summary
    raw_tot = sum(int(a.get("raw_count") or 0) for a in (hygiene_audits or []))
    clean_tot = sum(int(a.get("clean_count") or 0) for a in (hygiene_audits or []))
    dedup_tot = sum(int(a.get("dedup_removed") or 0) for a in (hygiene_audits or []))
    findings_actions = [
        {
            "问题类型": "多企业新闻通稿分通道去重",
            "发现情况": f"共采集 {len(peers)} 家企业近期企业资讯 {raw_tot} 条，检出同题转载及重复收录 {dedup_tot} 条。",
            "处理方式": f"分企业按归一化标题折叠同题通稿并保留精确转载频次，沉淀 {clean_tot} 条有效明细参与权威度与共现统计。",
        },
        {
            "问题类型": "司法风险时间分层隔离（防历史陈案误报）",
            "发现情况": f"对标企业累计披露被执行记录合计 {sum(p['judicial_totals']['enforcement'] for p in peers)} 条，其中历史陈案（12个月前）占比高。",
            "处理方式": f"按 {cut_ref} 为界自动切分「当前存续/近12个月新增」与「12个月前历史已结」双轨，精准区分近期履约记录与历史背景记录。",
        },
    ]
    hygiene = {
        "raw_records": raw_tot,
        "clean_records": clean_tot,
        "dedup_removed": dedup_tot,
        "anomaly_count": 0,
        "findings_and_actions": findings_actions,
        "summary_text": f"共核查 {len(peers)} 家对标企业近期资讯 {raw_tot} 条（去重后有效 {clean_tot} 条，折叠通稿 {dedup_tot} 条），并完成全部企业司法记录 12 个月双轨时效分层。",
    }

    names_joined = " vs ".join(p["short_name"] for p in peers)
    full_joined = "、".join(p["name"] for p in peers)
    attn_points = [
        "公开性边界：报道量、经营动向标签、融资与司法记录均取自公开披露渠道，未公开的线下协议、内部经营财务与未上网裁判文书不在覆盖范围内。",
        "统计口径分层：全量情感统计与12个月月度走势取自全量舆情监控聚合接口；媒体权威占比与共现关联实体基于各企业近期多页新闻样本去重计算。",
        "风险记录分类口径：失信被执行人、限制高消费及近12个月新增被执行划入「失信、限高及近期执行」；12个月前立案/结案的历史被执行单列归档，不与当前履约风险混谈。",
        "对比使用边界：五维雷达得分为对标组内相对归一化结果，用于直观比较同行相对强弱势，不代表全行业绝对评级。",
    ]
    caliber_formal = {
        "data_scope": (
            f"横向对标主体为「{full_joined}」共 {len(peers)} 家企业；"
            f"覆盖各企业全量舆情情感统计、12个月月度声量曲线、近期多页新闻明细（合计有效 {clean_tot} 篇）、"
            f"近3–12月经营动向标签、融资历程及司法诉讼记录分类。"
        ),
        "reference_basis": "公开企业新闻舆情监控统计、企业新闻明细、企业经营动向标签、公开融资记录及司法诉讼公告记录。",
        "attention_points": attn_points,
        "attention_text": " ".join(f"{i}. {pt}" for i, pt in enumerate(attn_points, start=1)),
    }

    # 4 ECharts Specs
    charts = {
        "sentiment_bar": {
            "type": "bar",
            "names": [p["short_name"] for p in peers],
            "series": [
                {"name": "正面资讯", "data": [p["positive"] for p in peers]},
                {"name": "中性资讯", "data": [p["neutral"] for p in peers]},
                {"name": "负面资讯", "data": [p["negative"] for p in peers]},
            ],
        },
        "trend_line": {
            "type": "line",
            "area": False,
            "x": shared_months or ["近12月"],
            "series": monthly_total_series if shared_months else [{"name": p["short_name"], "data": [p["trend_12m_total"]]} for p in peers],
        },
        "risk_dual_bar": {
            "type": "bar",
            "names": [p["short_name"] for p in peers],
            "series": [
                {"name": "失信、限高及近 12 个月新增执行", "data": [p["risk_dual"]["current_redlines"] for p in peers]},
                {"name": "近12月常规涉诉样本(文书+公告+开庭)", "data": [p["risk_dual"]["current_routine_total"] for p in peers]},
                {"name": "历史被执行(12月前累计)", "data": [p["judicial_totals"]["enforcement"] for p in peers]},
            ],
        },
        "radar": {
            "type": "radar",
            "indicators": radar_indicators,
            "series": radar_series,
        },
    }

    return {
        "subject_name": names_joined,
        "full_names": [p["name"] for p in peers],
        "peers": peers,
        "shared_months": shared_months,
        "monthly_total_series": monthly_total_series,
        "monthly_neg_series": monthly_neg_series,
        "overlapping_entities": overlapping_entities[:25],
        "exclusive_entities": exclusive_entities[:30],
        "recent_ledger": recent_ledger[:200],
        "risk_dual_track": risk_dual_track,
        "kpis": {
            "peer_count": len(peers),
            "combined_news_total": sum(p["news_total"] for p in peers),
            "sample_clean_total": clean_tot,
            "overlap_entity_count": len(overlapping_entities),
            "current_redlines_total": total_cur_redlines,
            "historical_enforcements_total": sum(p["judicial_totals"]["enforcement"] for p in peers),
            "vol_leader": vol_leader.get("short_name", "-"),
            "pos_leader": pos_leader.get("short_name", "-"),
        },
        "executive_highlights": exec_cards,
        "charts": charts,
        "data_hygiene": hygiene,
        "caliber_formal": caliber_formal,
        "dry_run": dry_run,
    }


def _wrap_compare_payload(model: Dict[str, Any], *, dry_run: bool, pagination: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    sname = model["subject_name"]
    kpis = model["kpis"]
    cf = model["caliber_formal"]
    generated_at = dt.datetime.now().astimezone().isoformat(timespec="seconds")
    metrics = [
        {"label": "对标企业数", "value": f"{kpis['peer_count']} 家", "hint": sname},
        {"label": "舆情总条数", "value": f"{kpis['combined_news_total']:,}", "hint": "各对标企业全量舆情监控条数合计"},
        {"label": "声量领先企业", "value": f"{kpis['vol_leader']}", "hint": f"净情感最优：{kpis['pos_leader']}"},
        {"label": "失信、限高及近期执行", "value": f"{kpis['current_redlines_total']} 条", "hint": f"历史被执行 {kpis['historical_enforcements_total']} 条已分层隔离"},
        {"label": "共同提及主体", "value": f"{kpis['overlap_entity_count']} 家", "hint": f"基于 {kpis['sample_clean_total']} 篇去重近期样本提取"},
    ]
    exec_lines = [f"【{c['tag']}】{c['title']}：{c['body']}" for c in model["executive_highlights"]]
    insights = [
        {"feature": c["tag"], "evidence": c["title"], "interpretation": c["body"]}
        for c in model["executive_highlights"]
    ]
    sections = ["peers", "shared_months", "overlapping_entities", "risk_dual_track", "recent_ledger"]
    pop = sum(1 for s in sections if model.get(s))
    return {
        "schema_version": "v2",
        "report_type": REPORT_TYPE,
        "title": f"{sname} 舆情、经营动向与司法风险横向对标分析",
        "banner": REPORT_BANNER,
        "subject": {
            "enterprise": sname,
            "enterprises": model["full_names"],
            "subject_type": "compare",
            "matchKeyword": sname,
            "keywordType": "compare",
            "match_raw": ",".join(model["full_names"]),
            "resolved": True,
            "resolve_reason": "多企业横向对标",
        },
        "abstract": exec_lines[0] if exec_lines else f"{sname} 多企业舆情与风险横向对标。",
        "summary": " ".join(c["body"] for c in model["executive_highlights"][:2]),
        "executive_highlights": model["executive_highlights"],
        "executive_summary": exec_lines,
        "metrics": metrics,
        "caliber": {
            "match_target": sname,
            "match_type": "多企业全量舆情监控、经营动向、融资与司法近期及历史风险横向对标",
            "data_scope": cf["data_scope"],
            "reference_basis": cf["reference_basis"],
            "products": ["企业资讯查询", "企业资讯监控", "企业经营动向", "企业融资历程", "企业司法诉讼画像"],
            "limit": cf["attention_text"],
        },
        "risk_dual_track": model["risk_dual_track"],
        "core_analysis": {
            "scenario_mode": "compare",
            "peer_compare": model,
        },
        "representative_records": [
            {"企业": r["peer"], "发布日期": r["pub_date"], "标题": r["title"], "来源": r["source"], "情感": r["sentiment"]}
            for r in model["recent_ledger"][:20]
        ],
        "insights": insights,
        "data_source": {
            "mcp_server": "information-mcp-server",
            "scenario_mode": "compare",
            "products": [
                {"name": "企业资讯查询", "product_id": "66b485eadaf8c77fb249a455"},
                {"name": "企业资讯监控", "product_id": "66b338e274bf098447db7efd"},
                {"name": "企业经营动向", "product_id": "67f3af2fac893a1d33dadebe"},
                {"name": "企业融资历程", "product_id": "66a0f56efc5601eba12cc2e3"},
                {"name": "企业司法诉讼画像", "product_id": "66bb1aa834d3cd3e43928163"},
            ],
            "generated_at": generated_at,
            "dry_run": dry_run,
            "data_hygiene": model["data_hygiene"],
            "pagination": pagination or {},
            "enabled_modules": {"compare_mode": True, "deep_probe_enabled": True},
            "quality_report": {
                "total_sections": len(sections),
                "populated_sections": pop,
                "empty_sections": len(sections) - pop,
                "coverage_pct": round(pop / max(1, len(sections)) * 100),
            },
        },
    }


def _resolve_peer_name(raw_name: str) -> str:
    s = raw_name.strip()
    if not s:
        return ""
    if any(suf in s for suf in ("公司", "集团", "有限", "院", "厂", "中心", "事务所")):
        return s
    res = _safe_call("information_enterprise_search", {"matchKeyword": s, "pageIndex": 1, "pageSize": 3}, timeout=25)
    rows = _first_list(res)
    if rows:
        cand = _text(rows[0].get("name") or rows[0].get("enterpriseName"), "")
        if cand:
            return cand
    return s


@paid_call_scope
def collect_compare_bundle(
    enterprises: Sequence[str],
    *,
    max_pages: int = 2,
    page_size: int = 50,
    news_pages_by_peer: Optional[Mapping[str, int]] = None,
) -> Dict[str, Any]:
    """Collect multi-peer live sentiment stats, recent news, trends, financing & dual-track litigation."""
    raw_names = [x.strip() for x in enterprises if x and x.strip()]
    if len(raw_names) < 2:
        raise ValueError("--compare 模式至少需要提供 2 家企业（逗号分隔）")
    raw_names = raw_names[:6]
    overrides = news_pages_by_peer or {}
    if any(raw_names.count(name) != 1 or type(pages) is not int or not 1 <= pages <= 200
           for name, pages in overrides.items()):
        raise ValueError("定向资讯页数须指定对标列表中仅出现一次的企业，并提供 1 至 200 的整数")

    peer_pages = max(1, min(int(max_pages or 2), 4))
    ps = max(10, min(int(page_size or 50), 50))
    peer_inputs: List[Dict[str, Any]] = []
    hygiene_audits: List[Dict[str, Any]] = []
    pagination_meta: Dict[str, Any] = {}

    for raw in raw_names:
        ent = _resolve_peer_name(raw)
        sname = short_company_name(ent)

        # 1. Monitor statistics (full sentiment + 12-month trend)
        mon_stats = _safe_call(
            "information_monitor",
            {"matchKeyword": ent, "keywordType": "name", "view": "statistics"},
            timeout=35,
        )

        # 2. Multi-page company news
        news_res = collect_detail_pages(
            _safe_call,
            "information_company_news",
            {"matchKeyword": ent, "keywordType": "name", "pageSize": ps},
            get_rows=_first_list,
            get_total=_safe_total,
            is_error=_is_api_error,
            max_pages=overrides.get(raw, peer_pages),
        )
        news_total = _safe_total(news_res)
        if isinstance(news_res, dict) and news_res.get("_pagination"):
            pagination_meta[f"{sname}企业资讯"] = news_res["_pagination"]
        cleaned_news_payload, h_aud = clean_info_payload(news_res, dataset=f"{sname}企业资讯")
        hygiene_audits.append(h_aud)
        cleaned_items = _first_list(cleaned_news_payload)

        # 3. Operational trends + financing + litigation risk dual-track (own MCP tools)
        probe = probe_intelligence_consistency(ent)

        peer_inputs.append({
            "name": ent,
            "monitor_stats": mon_stats,
            "news_total": news_total,
            "news_items": cleaned_items,
            "probe": probe,
        })

    model = build_peer_compare_model(peer_inputs, hygiene_audits=hygiene_audits, dry_run=False)
    return _wrap_compare_payload(model, dry_run=False, pagination=pagination_meta)


def build_dry_run_compare_bundle(enterprises: Sequence[str]) -> Dict[str, Any]:
    names = [x.strip() for x in enterprises if x and x.strip()]
    if len(names) < 2:
        names = ["示例动力电池甲股份有限公司", "示例动力电池乙股份有限公司", "示例动力电池丙股份有限公司"]
    peer_inputs: List[Dict[str, Any]] = []
    hygiene_audits: List[Dict[str, Any]] = []
    today = dt.date.today()
    cur_yr = today.year
    for idx, ent in enumerate(names[:5]):
        base_pos = 1800 - idx * 320
        base_neu = 2400 - idx * 280
        base_neg = 140 - idx * 25
        sample_lp = {
            "edTotal": 0,
            "limitedTotal": 0,
            "enforcementTotal": 2 + idx * 3,
            "enforcementList": [{"efCaseCreateTime": f"{2019 - idx}-06-15", "efCaseNumberDetail": f"({2019 - idx})粤0305执{100 + idx}号"}],
            "caKaitingTotal": 40 + idx * 15,
            "caKaitingList": [{"caRelatedCaseNumber": f"({cur_yr})粤0305民初{200 + idx}号", "caType": "开庭公告"}],
            "jdTotal": 30 + idx * 10,
            "jdList": [{"jdCaseNumber": f"({cur_yr})粤0305民初{300 + idx}号", "jdPublishDate": f"{cur_yr}-04-12"}],
        }
        dual = risk_time_split.analyze_risk_bundle_dual(litigation_profile=sample_lp)
        mon = {
            "newsSentimentStats": {"positive": base_pos, "neutral": base_neu, "negative": base_neg, "unknown": 10},
            "newsSentimentTrend": [
                {"month": f"{cur_yr - 1}-{m:02d}", "stats": {"positive": 4 + idx, "negative": 1 if m % 4 == 0 else 0}}
                for m in (9, 10, 11, 12)
            ] + [
                {"month": f"{cur_yr}-{m:02d}", "stats": {"positive": 6 - idx + (m % 3), "negative": 1 if m == 3 else 0}}
                for m in (1, 2, 3, 4, 5, 6, 7, 8)
            ],
        }
        news_items = [
            {
                "newsTitle": f"{ent}发布新一代高能量密度电池量产计划（样例）",
                "newsSource": "财联社",
                "newsPublishTime": f"{cur_yr}-08-18",
                "sentimentLabel": "1",
                "newsBrief": "聚焦扩产与新品技术突破。",
                "relatedEnterprises": [{"name": "中国化学与物理电源行业协会", "entityType": "organization"}, {"name": "示例整车制造集团有限公司", "entityType": "enterprise"}],
                "_reprint_count": 3 - idx if idx < 2 else 1,
            },
            {
                "newsTitle": f"{ent}签署海外储能系统战略合作协议（样例）",
                "newsSource": "第一财经",
                "newsPublishTime": f"{cur_yr}-07-24",
                "sentimentLabel": "1",
                "newsBrief": "推进出海生态合作。",
                "relatedEnterprises": [{"name": "中国化学与物理电源行业协会", "entityType": "organization"}],
                "_reprint_count": 2,
            },
        ]
        hygiene_audits.append({"raw_count": 4, "clean_count": 2, "dedup_removed": 2})
        peer_inputs.append({
            "name": ent,
            "monitor_stats": mon,
            "news_total": base_pos + base_neu + base_neg + 10,
            "news_items": news_items,
            "probe": {
                "enterprise": ent,
                "probed": True,
                "financing_count": 8 - idx * 2,
                "financing_samples": [{"round": "定向增发（样例）", "date": f"{cur_yr}-03-10", "amount": f"{50 - idx * 10}亿元", "investors": "示例产业基金"}],
                "trend_tags": ["近3月人员扩张", "近3月拓展新城市", "近6月异地中标"][: 3 - (idx % 2)],
                "risk_dual_track": dual,
                "judicial": {"dishonest": 0, "limited": 0, "enforcement": 2 + idx * 3, "hearings": 40 + idx * 15, "judgements": 30 + idx * 10, "announcements": 12},
            },
        })
    model = build_peer_compare_model(peer_inputs, hygiene_audits=hygiene_audits, dry_run=True)
    return _wrap_compare_payload(model, dry_run=True)
