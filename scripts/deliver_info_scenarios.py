#!/usr/bin/env python3
"""V2 multi-format deliverables for `track` and `compare` information scenarios.

Produces four synchronized, offline-viewable deliverables:
  1. Flagship Dual-Mode HTML (Interactive Board + offline ECharts SVG + native @media print A4/PDF)
  2. Multi-sheet Excel Workbook (.xlsx)
  3. Editable Word Report (.docx) with styled cover, tables & 2x Retina figures
  4. Executive IM Markdown Brief (.md)
"""
from __future__ import annotations

from report_wording import wording

import html
import io
import json
import math
import pathlib
import re
import tempfile
import unicodedata
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import docx
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls, qn
from docx.shared import Cm, Pt, RGBColor
from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

import risk_time_split
from info_scenarios import get_scenario_meta, resolve_scenario_mode
from static_charts import embed_static_charts
from v2_visual_kit import (
    DOMAIN_GLOSSARY,
    DOMAIN_REF_BASIS,
    DOMAIN_REF_BASIS_BASIC,
    V2_ENHANCE_CSS,
    get_domain_glossary,
    highlight_conclusion_html,
    highlight_conclusion_markdown,
    sanitize_scope_copy,
)


_SCENARIO_GLOSSARY: Dict[str, List[Tuple[str, str]]] = {
    "track": [
        ("逐月自然月切片热度", "按自然月分别统计公开报道。月份未完整覆盖或查询达到上限时，在曲线旁注明。"),
        ("跨来源同题去重", "对行业资讯、月度精选与关联专题返回的相同或高度一致标题进行归一化折叠，保留真实多媒转载频次与完整来源媒体列表。"),
        ("关联专题筛选", "关联专题用于补充报道。只保留符合观察主题的内容，重复报道按同题归并。"),
        ("标题信号词情绪与主题归类", "行业与专题公开资讯未附带预置情感标签，报告基于公开标题中的商业动向与风险信号词透明标注「偏正面 / 偏中性 / 偏谨慎风险」及六大商业主题。"),
        ("媒体权威度 T1–T4 分级", "按渠道公信力划分为 T1 央媒与主流官媒财经、T2 头部财经科技媒体、T3 行业垂直与区域媒体、T4 聚合平台与自媒体。"),
        ("高频主体提取与同题共现", "用企业全称和品牌别名识别报道提及的主体。共同出现的记录可用于查找合作公告。"),
    ],
    "compare": [
        ("全量舆情监控与净情感率", "基于企业舆情监控统计数据获取的累计正面、中性、负面条数与近12个月月度走势；净情感率 = (正面 - 负面) / 总计，反映正向声量优势。"),
        ("当前与历史司法记录", "分别列示当前存续、近 12 个月新增及历史事项，按案号核对履行与结案日期。"),
        ("近3–12月经营动向标签", "汇总企业近3个月、6个月与12个月维度的人员扩张、新设分子公司、拓展新城市、新增融资、异地中标及权威资质获批等活跃经营信号。"),
        ("媒体权威度占比（T1+T2）", "各企业近期多页新闻去重样本中，来自 T1 央媒官媒与 T2 头部财经科技媒体的报道占比，用于衡量主流财经舆论关注质量。"),
        ("跨企业共现生态实体", "从各对标企业近期新闻的关联实体字段中剔除主体自身与同行后，统计在两家及以上对标企业报道中共同出现的高频行业协会、供应链或客户主体。"),
        ("五维相对竞争力雷达", "将声量体量、正面占比、权威媒体占比、经营扩张动能以对标组最高值为 100 分相对归一化，并叠加当前司法记录对应的评分，直观呈现同行相对强弱。"),
    ],
}


_INTERACTIVE_JS = r"""
function filterTableRows(inputId, bodyId, selId, selCol){
  var q = (document.getElementById(inputId) ? document.getElementById(inputId).value : '').trim().toLowerCase();
  var sv = (selId && document.getElementById(selId)) ? document.getElementById(selId).value : '';
  var tbody = document.getElementById(bodyId);
  if(!tbody) return;
  var filtering = !!(q || sv);
  var shown = 0;
  tbody.querySelectorAll('tr').forEach(function(tr){
    if(tr.classList.contains('empty-row')) return;
    var okQ = !q || tr.textContent.toLowerCase().indexOf(q) >= 0;
    var okS = true;
    if(sv && typeof selCol === 'number'){
      var td = tr.children[selCol];
      okS = td ? td.textContent.trim().indexOf(sv) >= 0 : false;
    }
    var okFold = filtering || tr.getAttribute('data-expanded') === '1' || !tr.classList.contains('row-extra');
    var vis = okQ && okS && okFold;
    tr.style.display = vis ? 'table-row' : 'none';
    if(vis) shown++;
  });
  var pill = document.getElementById(bodyId + '_cnt');
  if(pill) pill.textContent = '当前显示 ' + shown + ' 条';
}

function toggleFoldRows(bodyId, btn){
  var tbody = document.getElementById(bodyId);
  if(!tbody) return;
  var nextOpen = btn.getAttribute('data-open') !== '1';
  btn.setAttribute('data-open', nextOpen ? '1' : '0');
  tbody.querySelectorAll('tr.row-extra').forEach(function(tr){
    tr.setAttribute('data-expanded', nextOpen ? '1' : '0');
    tr.style.display = nextOpen ? 'table-row' : 'none';
  });
  var tot = btn.getAttribute('data-total') || '';
  var lim = btn.getAttribute('data-limit') || '20';
  btn.textContent = nextOpen ? ('收起至前 ' + lim + ' 条') : ('展开全部 ' + tot + ' 条');
  var vis = 0;
  tbody.querySelectorAll('tr').forEach(function(tr){
    if(!tr.classList.contains('empty-row') && window.getComputedStyle(tr).display !== 'none') vis++;
  });
  var pill = document.getElementById(bodyId + '_cnt');
  if(pill) pill.textContent = '当前显示 ' + vis + ' 条';
}

function exportScenarioCsv(tableId, filename){
  var tbl = document.getElementById(tableId);
  if(!tbl) return;
  var rows = [];
  tbl.querySelectorAll('tr').forEach(function(tr){
    if(tr.classList.contains('empty-row')) return;
    if(tr.style.display === 'none' && !tr.classList.contains('row-extra')) return;
    var cols = [];
    tr.querySelectorAll('th,td').forEach(function(cell){
      var t = (cell.textContent || '').replace(/\s+/g, ' ').trim().replace(/"/g, '""');
      cols.push('"' + t + '"');
    });
    if(cols.length) rows.push(cols.join(','));
  });
  var blob = new Blob(['\uFEFF' + rows.join('\n')], {type: 'text/csv;charset=utf-8;'});
  var a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  setTimeout(function(){ URL.revokeObjectURL(a.href); a.remove(); }, 300);
}

(function(){
  if(typeof echarts === 'undefined' || typeof handaasChartOption !== 'function') return;
  var charts = [];
  document.querySelectorAll('.chart-frame').forEach(function(frame){
    var c = frame.querySelector('.chart-canvas');
    if(!c) return;
    try{
      var spec = JSON.parse(c.getAttribute('data-spec') || 'null');
      var opt = handaasChartOption(spec);
      if(!opt) return;
      var inst = echarts.init(c);
      inst.setOption(opt);
      frame.setAttribute('data-chart-state', 'ready');
      charts.push(inst);
    }catch(e){}
  });
  if(charts.length){
    window.addEventListener('resize', function(){
      charts.forEach(function(ch){ try{ ch.resize(); }catch(e){} });
    });
  }
})();
"""


def _esc(val: Any) -> str:
    return html.escape(str(val if val is not None else "-"), quote=True)


def _sec_head(num: str, title: str, sub: str = "", badge: str = "") -> str:
    sub_h = f'<p class="bv-sec-sub">{_esc(sub)}</p>' if sub else ""
    bd_h = f'<span class="v2-badge">{_esc(badge)}</span>' if badge else ""
    return (
        '<div class="bv-sec-head"><div>'
        f'<div class="bv-sec-title-row"><span class="bv-sec-num">{_esc(num)}</span><h2 class="bv-sec-h2">{_esc(title)}</h2></div>'
        f'{sub_h}</div>{bd_h}</div>'
    )


def _caliber_bento_html(cf: Mapping[str, Any]) -> str:
    pts = [str(p).strip() for p in (cf.get("attention_points") or []) if str(p or "").strip()]
    attn_cards = "".join(
        f'<div class="bv-attn-item"><span class="bv-attn-num">{i:02d}</span><span>{highlight_conclusion_html(pt)}</span></div>'
        for i, pt in enumerate(pts, start=1)
    )
    attn_blk = (
        f'<div class="bv-cal-attn"><div class="bv-cal-k">需要注意的点</div><div class="bv-attn-grid">{attn_cards}</div></div>'
        if attn_cards
        else ""
    )
    return (
        '<div class="bv-bento-caliber">'
        '<div class="bv-cal-top">'
        f'<div class="bv-cal-box"><div class="bv-cal-k">数据范围</div><div class="bv-cal-v">{highlight_conclusion_html(cf.get("data_scope", "-"))}</div></div>'
        f'<div class="bv-cal-box ref"><div class="bv-cal-k">参考依据</div><div class="bv-cal-v">{highlight_conclusion_html(cf.get("reference_basis", "-"))}</div></div>'
        '</div>'
        f'{attn_blk}'
        '</div>'
    )


def _hygiene_block_html(hyg: Mapping[str, Any]) -> str:
    raw_c = int(hyg.get("raw_records") or 0)
    cln_c = int(hyg.get("clean_records") or 0)
    ded_c = int(hyg.get("dedup_removed") or 0)
    ano_c = int(hyg.get("anomaly_count") or hyg.get("off_topic_filtered") or 0)
    funnel = (
        '<div class="bv-funnel">'
        f'<div class="bv-fcard"><div class="bv-flbl">原始采集记录</div><div class="bv-fval">{raw_c} 条</div></div>'
        f'<div class="bv-fcard ok"><div class="bv-flbl">清洗有效可用</div><div class="bv-fval">{cln_c} 条</div></div>'
        f'<div class="bv-fcard info"><div class="bv-flbl">去重折叠拦截</div><div class="bv-fval">{ded_c} 条</div></div>'
        f'<div class="bv-fcard warn"><div class="bv-flbl">噪声/异常处置</div><div class="bv-fval">{ano_c} 处</div></div>'
        '</div>'
    )
    cards = "".join(
        '<article class="bv-issue-card">'
        f'<div class="bv-issue-head"><span class="bv-issue-title">{_esc(it.get("问题类型", "数据核查"))}</span><span class="bv-issue-badge">已核查处理</span></div>'
        f'<div class="bv-issue-find"><strong>发现情况：</strong>{highlight_conclusion_html(it.get("发现情况", "-"))}</div>'
        f'<div class="bv-issue-fix"><strong>处理方式：</strong>{highlight_conclusion_html(it.get("处理方式", "-"))}</div>'
        '</article>'
        for it in (hyg.get("findings_and_actions") or [])
    )
    return f'{funnel}<div class="bv-issue-grid">{cards}</div>'


def _glossary_html(items: Sequence[Tuple[str, str]]) -> str:
    body = "".join(
        f'<div class="bv-gloss-item"><div class="bv-gloss-term">{_esc(t)}</div><div class="bv-gloss-def">{_esc(d)}</div></div>'
        for t, d in items
    )
    return f'<div class="bv-gloss-grid">{body}</div>'


def _chart_card_html(title: str, subtitle: str, spec: Mapping[str, Any]) -> str:
    spec_json = html.escape(json.dumps(spec, ensure_ascii=False), quote=True)
    sub = f'<div class="chart-sub">{_esc(subtitle)}</div>' if subtitle else ""
    return (
        '<div class="chart-card">'
        f'<div class="panel-title"><span>{_esc(title)}</span><span class="badge">数据图表</span></div>'
        f'{sub}'
        f'<div class="chart-canvas" data-chart="{_esc(spec.get("type", "bar"))}" data-spec="{spec_json}"></div>'
        '</div>'
    )


def _exec_strip_html(cards: Sequence[Mapping[str, Any]], gen_date: str, pill: str) -> str:
    parts: List[str] = []
    for c in cards[:4]:
        tone = str(c.get("tone") or "navy")
        cls = f"exec-card tone-{tone}" if tone in ("accent", "warn", "ok") else "exec-card"
        parts.append(
            f'<article class="{cls}">'
            f'<div class="exec-head"><span class="exec-tag">{_esc(c.get("tag", "主要发现"))}</span>'
            f'<strong class="exec-title">{_esc(c.get("title", ""))}</strong></div>'
            f'<div class="exec-body">{highlight_conclusion_html(c.get("body", ""))}</div>'
            '</article>'
        )
    return (
        '<section class="exec-strip" id="v2-exec">'
        '<div class="exec-strip-head">'
        f'<span class="exec-strip-pill">{_esc(pill)}</span>'
        f'<span class="exec-strip-meta">数据生成日期：{_esc(gen_date)} ｜ 公开报道汇总</span>'
        '</div>'
        f'<div class="exec-grid">{"".join(parts)}</div>'
        '</section>'
    )


def _html_shell(
    *,
    title: str,
    subject_name: str,
    hero_pill: str,
    hero_sub: str,
    nav_links: Sequence[Tuple[str, str]],
    body_html: str,
    gen_date: str,
) -> str:
    vendor_path = pathlib.Path(__file__).resolve().parents[1] / "assets" / "vendor" / "echarts.min.js"
    vendor_js = vendor_path.read_text(encoding="utf-8") if vendor_path.exists() else ""
    nav_html = (
        '<nav class="v2-quicknav" aria-label="板块直达"><div class="v2-quicknav-in">'
        '<span style="font-size:11.5px;font-weight:700;color:var(--muted);">板块直达：</span>'
        + "".join(f'<a class="v2-qlink" href="{h}">{_esc(l)}</a>' for h, l in nav_links)
        + '</div></nav>'
    )
    doc = f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{_esc(subject_name)} · {_esc(title)}</title>
<style>
:root {{
  --bg:#f4f7fb; --card:#ffffff; --ink:#0f172a; --muted:#64748b;
  --navy:#0f3a6e; --accent:#0284c7; --border:#dbe5f0; --badge:#e8f2fc; --badge-fg:#0b4f94;
}}
body.theme-dark {{
  --bg:#09111f; --card:#101c30; --ink:#e2e8f0; --muted:#94a3b8;
  --navy:#1d4ed8; --accent:#38bdf8; --border:#1e304d; --badge:#172b4d; --badge-fg:#93c5fd;
}}
*{{box-sizing:border-box;}}
html{{scroll-behavior:smooth;}}
body{{margin:0;font-family:-apple-system,BlinkMacSystemFont,'PingFang SC','Microsoft YaHei',sans-serif;background:var(--bg);color:var(--ink);line-height:1.55;}}
.topbar{{background:linear-gradient(120deg,#082040,#0f4c81 62%,#0284c7);color:#fff;padding:20px 26px;display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:14px;}}
.topbar-title-row{{display:flex;align-items:center;gap:10px;flex-wrap:wrap;}}
.topbar h1{{margin:0;font-size:21px;letter-spacing:.2px;}}
.hero-pill{{background:rgba(255,255,255,.16);border:1px solid rgba(255,255,255,.32);color:#fff;padding:2px 10px;border-radius:999px;font-size:11px;font-weight:700;}}
.sub{{font-size:12px;opacity:.9;margin-top:5px;}}
.actions{{display:flex;gap:8px;flex-wrap:wrap;}}
.btn{{border:1px solid rgba(255,255,255,.35);background:rgba(255,255,255,.12);color:#fff;padding:7px 12px;border-radius:6px;cursor:pointer;font-size:12px;font-weight:600;}}
.btn:hover{{background:rgba(255,255,255,.24);}}
.btn-primary{{background:#ffffff;color:#0b2952;border-color:#ffffff;font-weight:700;}}
.btn-mini{{border:1px solid var(--border);background:var(--bg);color:var(--ink);padding:4px 10px;border-radius:6px;cursor:pointer;font-size:12px;font-weight:600;}}
.btn-mini:hover{{background:var(--navy);color:#fff;border-color:var(--navy);}}
.wrap{{max-width:1380px;margin:0 auto;padding:18px 20px 44px;display:flex;flex-direction:column;gap:16px;}}
.kpi-grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:12px;}}
.kpi{{background:var(--bg);border:1px solid var(--border);border-top:3px solid var(--navy);border-radius:10px;padding:13px 15px;}}
.kpi .label{{font-size:12px;color:var(--muted);font-weight:600;}}
.kpi .val{{font-size:20px;font-weight:800;color:var(--navy);margin:4px 0;font-variant-numeric:tabular-nums;}}
body.theme-dark .kpi .val{{color:var(--accent);}}
.kpi .hint{{font-size:11.5px;color:var(--muted);line-height:1.45;}}
.chart-grid{{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:16px;}}
@media (max-width:920px){{.chart-grid{{grid-template-columns:1fr;}}}}
.chart-card,.card{{background:var(--card);border:1px solid var(--border);border-radius:11px;padding:16px 18px;scroll-margin-top:56px;}}
.panel-title{{font-weight:700;color:var(--navy);font-size:14.5px;margin-bottom:8px;border-bottom:2px solid var(--border);padding-bottom:6px;display:flex;justify-content:space-between;align-items:center;gap:8px;}}
body.theme-dark .panel-title{{color:var(--accent);}}
.chart-sub{{font-size:11.5px;color:var(--muted);margin:-2px 0 8px;}}
.chart-canvas{{width:100%;height:305px;}}
.card-head-row{{display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap;margin-bottom:10px;}}
.filter-bar{{display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin-bottom:10px;}}
.filter-bar input[type="search"],.filter-bar select{{padding:6px 10px;border:1px solid var(--border);border-radius:6px;background:var(--card);color:var(--ink);font-size:12.5px;}}
.filter-bar input[type="search"]{{min-width:240px;}}
.cnt-pill{{font-size:11.5px;color:var(--muted);margin-left:auto;}}
table{{width:100%;border-collapse:collapse;font-size:12.5px;}}
th{{background:var(--navy);color:#fff;text-align:left;padding:8px 10px;font-weight:600;white-space:nowrap;}}
td{{padding:8px 10px;border-bottom:1px solid var(--border);vertical-align:top;}}
tbody tr:nth-child(even){{background:rgba(148,163,184,.05);}}
.badge{{display:inline-block;padding:2px 8px;border-radius:999px;background:var(--badge);color:var(--badge-fg);font-size:11px;font-weight:600;white-space:nowrap;}}
.pill-ok{{display:inline-block;padding:2px 8px;border-radius:999px;background:#dcfce7;color:#166534;font-size:11px;font-weight:700;white-space:nowrap;}}
.pill-warn{{display:inline-block;padding:2px 8px;border-radius:999px;background:#fef3c7;color:#92400e;font-size:11px;font-weight:700;white-space:nowrap;}}
.pill-risk{{display:inline-block;padding:2px 8px;border-radius:999px;background:#fee2e2;color:#b91c1c;font-size:11px;font-weight:700;white-space:nowrap;}}
.row-extra{{display:none;}}tr.row-extra[data-expanded="1"],tr.row-extra[data-open="1"]{{display:table-row;}}
.num-col{{text-align:right;font-variant-numeric:tabular-nums;font-weight:600;white-space:nowrap;}}
a.news-link{{color:var(--navy);text-decoration:none;}}
a.news-link:hover{{text-decoration:underline;}}
body.theme-dark a.news-link{{color:var(--accent);}}
{V2_ENHANCE_CSS}
@media print{{
  .btn-mini{{display:none !important;}}
  .chart-grid{{grid-template-columns:repeat(2,minmax(0,1fr)) !important;gap:10px !important;}}
  .chart-frame{{height:245px !important;}}
}}
</style>
</head>
<body>
<header class="topbar">
  <div>
    <div class="topbar-title-row">
      <h1>{_esc(subject_name)} · {_esc(title)}</h1>
      <span class="hero-pill">{_esc(hero_pill)}</span>
    </div>
    <div class="sub">{_esc(hero_sub)}</div>
  </div>
  <div class="actions">
    <button class="btn" onclick="document.body.classList.toggle('theme-dark')">深浅切换</button>
    <button class="btn btn-primary" onclick="window.print()">打印 / 导出 PDF</button>
  </div>
</header>
{nav_html}
<main class="wrap">
{body_html}
<footer class="v2-print-footer">{_esc(subject_name)} · {_esc(title)} · 生成时间 {_esc(gen_date)}</footer>
</main>
<script>{vendor_js}</script>
<script>{_INTERACTIVE_JS}</script>
</body>
</html>"""
    if 'class="chart-canvas"' in doc:
        return embed_static_charts(doc, vendor_path)
    return doc


# --------------------------------------------------------------------------- #
# 1. HTML Renderers (`track` & `compare`)
# --------------------------------------------------------------------------- #

def _track_month_status(month: Mapping[str, Any]) -> str:
    period = "部分自然月" if month.get("partial") else "完整自然月"
    if month.get("count") is None:
        return f"{period}，总量待核实"
    if month.get("limit_reached"):
        return f"{period}，达查询上限"
    return period


def _track_month_count(month: Mapping[str, Any]) -> str:
    count = month.get("count")
    return f"{'至少 ' if month.get('limit_reached') else ''}{count:,} 篇" if count is not None else "-"


def _track_sum_display(kpis: Mapping[str, Any]) -> str:
    return str(kpis.get("monthly_sum_display") or f"{int(kpis.get('monthly_sum_total') or 0):,} 篇")


def render_track_cockpit_html(payload: Mapping[str, Any]) -> str:
    core = payload.get("core_analysis") or {}
    ds = payload.get("data_source") or {}
    m = core.get("track_intelligence") or {}
    kw = str(m.get("keyword") or "行业资讯")
    kpis = m.get("kpis") or {}
    charts = m.get("charts") or {}
    players = list(m.get("mentioned_players") or [])
    pairs = list(m.get("cooccurrence_pairs") or [])
    themes = list(m.get("theme_clusters") or [])
    sources = list(m.get("top_sources") or [])
    events = list(m.get("key_events") or [])
    articles = list(m.get("articles") or [])
    gen_date = str(ds.get("generated_at") or "")[:10] or "-"
    mode_lbl = "样例演示" if ds.get("dry_run") else "实时公开数据"

    blocks: List[str] = []
    blocks.append(_exec_strip_html(m.get("executive_highlights") or [], gen_date, "赛道舆情主要发现摘要"))

    # 01 Caliber
    blocks.append(
        '<section class="v2-sec" id="sec-caliber">'
        + _sec_head("01", "口径与边界", "明确追踪赛道、时间窗口、逐月切片与深度去重样本边界", "数据范围 · 参考依据 · 注意事项")
        + _caliber_bento_html(m.get("caliber_formal") or {})
        + '</section>'
    )

    # 02 Data Issues & Hygiene
    blocks.append(
        '<section class="v2-sec" id="sec-hygiene">'
        + _sec_head("02", "数据问题发现以及处理方式", str((m.get("data_hygiene") or {}).get("summary_text") or ""), "透明披露 · 去重提纯")
        + _hygiene_block_html(m.get("data_hygiene") or {})
        + '</section>'
    )

    # 03 KPI Strip + 4 Charts
    kpi_html = (
        '<div class="kpi-grid">'
        f'<div class="kpi"><div class="label">各月披露资讯量</div><div class="val">{_esc(_track_sum_display(kpis))}</div><div class="hint">可核对月份峰值 {kpis.get("peak_month", "-")}｜环比 {_esc(kpis.get("mom_label", "-"))}</div></div>'
        f'<div class="kpi"><div class="label">去重报道样本</div><div class="val">{kpis.get("clean_articles", 0)} 篇</div><div class="hint">原始 {kpis.get("raw_articles", 0)} 条合并同题报道｜主主题：{_esc(kpis.get("top_theme", "-"))}</div></div>'
        f'<div class="kpi"><div class="label">高频提及玩家 / 共现组</div><div class="val">{kpis.get("unique_players", 0)} 家 / {kpis.get("cooccur_pairs", 0)} 组</div><div class="hint">从公开标题自动归一化提取核心主体</div></div>'
        f'<div class="kpi"><div class="label">权威媒体占比 / 信源数</div><div class="val">约 {kpis.get("authority_share_pct", 0):.1f}%</div><div class="hint">覆盖 {kpis.get("unique_sources", 0)} 家媒体｜偏正面约 {kpis.get("pos_share_pct", 0):.1f}%</div></div>'
        '</div>'
    )
    charts_html = (
        '<div class="chart-grid" style="margin-top:14px;">'
        + _chart_card_html(f"「{kw}」月度资讯热度走势", "按自然月独立查询（* 表示部分自然月，+ 表示达到查询上限）", charts.get("monthly_line") or {})
        + _chart_card_html("热点商业主题分布（独立报道篇数）", "按商业化量产、技术大模型、融资IPO等维度聚类", charts.get("theme_hbar") or {})
        + _chart_card_html("高频提及核心企业/品牌 TOP 10", "自动合并别名后统计公开标题曝光频次", charts.get("player_hbar") or {})
        + _chart_card_html("头部报道媒体来源分布", "展示当前深度样本前 7 大活跃发声渠道", charts.get("source_pie") or {})
        + '</div>'
    )
    blocks.append(
        '<section class="card" id="sec-charts">'
        + _sec_head("03", "报道量走势、主题格局与核心玩家", "全窗口逐月热度叠加商业议题、活跃主体与头部信源四维透视", "月度波峰 · 商业主线")
        + kpi_html
        + charts_html
        + '</section>'
    )

    # 04 Active Players, Co-occurrence & Media Sources
    p_tr = "".join(
        f'<tr><td>{i}</td><td><strong>{_esc(p["player"])}</strong></td>'
        f'<td class="num-col">{p["mentions"]}</td>'
        f'<td class="num-col">约 {p["share_pct"]:.1f}%</td>'
        f'<td>{_esc(p["main_themes"])}</td>'
        f'<td style="white-space:nowrap;">{_esc(p["latest_date"])}</td>'
        f'<td>{_esc(p["sample_title"])}</td></tr>'
        for i, p in enumerate(players[:15], start=1)
    ) or '<tr class="empty-row"><td colspan="7" style="color:var(--muted);">当前样本暂未提取到高频具名企业主体。</td></tr>'

    co_tr = "".join(
        f'<tr><td><strong>{_esc(c["pair_label"])}</strong></td>'
        f'<td class="num-col">{c["count"]}</td>'
        f'<td>{_esc(c["example_title"])}</td></tr>'
        for c in pairs[:12]
    ) or '<tr class="empty-row"><td colspan="3" style="color:var(--muted);">当前样本暂未检出多企业同题共现组合。</td></tr>'

    src_chips = "".join(
        f'<span class="badge" style="margin:2px 6px 4px 0;">{_esc(s["source"])}（{s["count"]}篇 · {s["tier"][:2]}）</span>'
        for s in sources[:10]
    )
    sent_chips = "".join(
        f'<span class="{"pill-ok" if s["label"] == "偏正面" else ("pill-warn" if "风险" in s["label"] else "badge")}" style="margin:2px 6px 4px 0;">{_esc(s["label"])}：{s["count"]}篇（{s["share_pct"]:.1f}%）</span>'
        for s in (m.get("sentiment_dist") or [])
    )

    blocks.append(
        '<section class="card" id="sec-players">'
        + _sec_head("04", "高频玩家曝光排行、生态共现与信源结构", "追踪赛道内最活跃的企业/品牌声量、跨主体联合动态及头部媒体渠道", f"识别 {len(players)} 家主体")
        + '<div class="card-head-row"><div class="panel-title" style="margin:0;border:0;padding:0;"><span>核心玩家声量排行（Top 15）</span></div>'
        + f'<button class="btn-mini" onclick="exportScenarioCsv(\'trackPlayersTable\',\'赛道核心玩家_{_esc(kw)}.csv\')">导出 CSV</button></div>'
        + '<table id="trackPlayersTable"><thead><tr><th>#</th><th>企业 / 品牌主体</th><th>曝光篇数</th><th>样本占比</th><th>主要议题</th><th>最新日期</th><th>代表动态标题</th></tr></thead>'
        + f'<tbody>{p_tr}</tbody></table>'
        + '<div class="card-head-row" style="margin-top:18px;"><div class="panel-title" style="margin:0;border:0;padding:0;"><span>跨主体同题共现关系（产业链/生态联动线索）</span></div></div>'
        + '<table><thead><tr><th>共现主体组合</th><th>共现次数</th><th>典型共现标题</th></tr></thead>'
        + f'<tbody>{co_tr}</tbody></table>'
        + f'<div style="margin-top:14px;padding:10px 12px;background:var(--bg);border:1px solid var(--border);border-radius:8px;font-size:12px;">'
        + f'<div style="margin-bottom:6px;"><strong>标题信号情绪结构：</strong>{sent_chips}</div>'
        + f'<div><strong>头部发声媒体 TOP 10：</strong>{src_chips}</div></div>'
        + '</section>'
    )

    # 05 Key Milestone Events Timeline
    ev_tr = "".join(
        f'<tr><td style="white-space:nowrap;"><code>{_esc(e["pub_date"])}</code></td>'
        f'<td><span class="badge">{_esc(e["theme"])}</span></td>'
        f'<td><strong>{_esc(e["title"])}</strong></td>'
        f'<td>{_esc(e["players_display"])}</td>'
        f'<td>{_esc(e["source"])}</td>'
        f'<td><span class="{"pill-ok" if e["sentiment"] == "偏正面" else ("pill-warn" if "风险" in e["sentiment"] else "badge")}">{_esc(e["sentiment"])}</span></td></tr>'
        for e in events
    ) or '<tr class="empty-row"><td colspan="6" style="color:var(--muted);">当前窗口暂未提取到关键事件节点。</td></tr>'

    blocks.append(
        '<section class="card" id="sec-events">'
        + _sec_head("05", "观察窗口关键事件时间轴", "跨越观察周期各月筛选商业化量产、重大融资、技术发布与政策标准里程碑", f"精选 {len(events)} 条里程碑")
        + '<table><thead><tr><th>发布日期</th><th>商业主题</th><th>关键事件标题</th><th>涉及主体</th><th>来源媒体</th><th>情绪倾向</th></tr></thead>'
        + f'<tbody>{ev_tr}</tbody></table>'
        + '</section>'
    )

    # 06 Full Filterable News Ledger
    a_limit = 20
    a_parts: List[str] = []
    theme_opts = "".join(f'<option value="{_esc(t["theme"])}">仅看 {_esc(t["theme"])}</option>' for t in themes)
    for idx, a in enumerate(articles):
        ec = ' class="row-extra"' if idx >= a_limit else ""
        s_cls = "pill-ok" if a["sentiment"] == "偏正面" else ("pill-warn" if "风险" in a["sentiment"] else "badge")
        ttl_html = (
            f'<a class="news-link" href="{_esc(a["url"])}" target="_blank" rel="noopener"><strong>{_esc(a["title"])}</strong></a>'
            if a.get("url") and str(a["url"]).startswith("http")
            else f'<strong>{_esc(a["title"])}</strong>'
        )
        a_parts.append(
            f'<tr{ec}><td style="white-space:nowrap;">{_esc(a["pub_date"])}</td>'
            f'<td><span class="badge">{_esc(a["theme"])}</span></td>'
            f'<td>{ttl_html}<div style="font-size:11px;color:var(--muted);">通道：{_esc(a["channel_display"])} ｜ 主体：{_esc(a["players_display"])}</div></td>'
            f'<td>{_esc(a["source"])}<div style="font-size:11px;color:var(--muted);">{_esc(a["media_tier"][:2])} · 转载{a["reprint_count"]}次</div></td>'
            f'<td><span class="{s_cls}">{_esc(a["sentiment"])}</span></td></tr>'
        )
    a_tr = "".join(a_parts) or '<tr class="empty-row"><td colspan="5" style="color:var(--muted);">暂无行业资讯明细。</td></tr>'
    a_btn = (
        f'<button class="btn-mini" data-open="0" data-total="{len(articles)}" data-limit="{a_limit}" '
        f'onclick="toggleFoldRows(\'trackArtBody\',this)">展开全部 {len(articles)} 条</button>'
        if len(articles) > a_limit
        else ""
    )

    blocks.append(
        '<section class="card" id="sec-ledger">'
        + _sec_head("06", "行业资讯样本台账", "支持按标题、主体、媒体来源与商业主题实时检索及 CSV 导出", f"共 {len(articles)} 篇有效报道")
        + '<div class="card-head-row"><div></div>'
        + f'<div style="display:flex;gap:6px;">{a_btn}<button class="btn-mini" onclick="exportScenarioCsv(\'trackArtTable\',\'行业资讯明细_{_esc(kw)}.csv\')">导出 CSV</button></div></div>'
        + '<div class="filter-bar">'
        + '<input id="trackFilter" type="search" placeholder="筛选标题、企业主体或媒体来源..." oninput="filterTableRows(\'trackFilter\',\'trackArtBody\',\'trackThemeSel\',1)">'
        + f'<select id="trackThemeSel" onchange="filterTableRows(\'trackFilter\',\'trackArtBody\',\'trackThemeSel\',1)"><option value="">全部商业主题</option>{theme_opts}</select>'
        + f'<span class="cnt-pill" id="trackArtBody_cnt">当前显示 {min(len(articles), a_limit)} 条</span></div>'
        + '<table id="trackArtTable"><thead><tr><th>发布日期</th><th>商业主题</th><th>资讯标题与主体</th><th>媒体来源</th><th>情绪倾向</th></tr></thead>'
        + f'<tbody id="trackArtBody">{a_tr}</tbody></table>'
        + '</section>'
    )

    # 07 Glossary
    blocks.append(
        '<section class="v2-sec" id="sec-glossary">'
        + _sec_head("注释", "指标口径与专业术语注释", "统一说明逐月切片、主题聚类与主体归一化口径", "术语注释")
        + _glossary_html(_SCENARIO_GLOSSARY["track"])
        + '</section>'
    )

    nav_links = [
        ("#v2-exec", "主要发现"),
        ("#sec-caliber", "口径与边界"),
        ("#sec-hygiene", "数据清洗"),
        ("#sec-charts", "热度与图表"),
        ("#sec-players", "玩家与共现"),
        ("#sec-events", "事件时间轴"),
        ("#sec-ledger", "全量明细"),
        ("#sec-glossary", "术语注释"),
    ]
    rel_tag = f" ｜ 关联专题：{'、'.join(m.get('related_topics') or [])}" if m.get("related_topics") else ""
    return _html_shell(
        title="赛道舆情与产业动态看板",
        subject_name=kw,
        hero_pill="细分赛道全景追踪",
        hero_sub=f"观察窗口：{m.get('pub_start', '-')} ~ {m.get('pub_end', '-')}{rel_tag} ｜ 数据模式：{mode_lbl} ｜ 生成日期：{gen_date}",
        nav_links=nav_links,
        body_html="\n".join(blocks),
        gen_date=gen_date,
    )


def render_compare_cockpit_html(payload: Mapping[str, Any]) -> str:
    core = payload.get("core_analysis") or {}
    ds = payload.get("data_source") or {}
    m = core.get("peer_compare") or {}
    sname = str(m.get("subject_name") or "多企业对标")
    peers = list(m.get("peers") or [])
    overlaps = list(m.get("overlapping_entities") or [])
    exclusives = list(m.get("exclusive_entities") or [])
    ledger = list(m.get("recent_ledger") or [])
    kpis = m.get("kpis") or {}
    charts = m.get("charts") or {}
    dual_agg = m.get("risk_dual_track") or payload.get("risk_dual_track") or {}
    gen_date = str(ds.get("generated_at") or "")[:10] or "-"
    mode_lbl = "样例演示" if ds.get("dry_run") else "实时公开数据"

    blocks: List[str] = []
    blocks.append(_exec_strip_html(m.get("executive_highlights") or [], gen_date, "多企业横向对标主要发现"))

    # 01 Caliber
    blocks.append(
        '<section class="v2-sec" id="sec-caliber">'
        + _sec_head("01", "口径与边界", "明确对标主体范围、全量舆情监控与当前与历史司法记录分层边界", "数据范围 · 参考依据 · 注意事项")
        + _caliber_bento_html(m.get("caliber_formal") or {})
        + '</section>'
    )

    # 02 Data Issues & Hygiene
    blocks.append(
        '<section class="v2-sec" id="sec-hygiene">'
        + _sec_head("02", "数据问题发现以及处理方式", str((m.get("data_hygiene") or {}).get("summary_text") or ""), "透明披露 · 风险分层")
        + _hygiene_block_html(m.get("data_hygiene") or {})
        + '</section>'
    )

    # 03 KPI Strip + Peer Matrix + 4 Charts
    kpi_html = (
        '<div class="kpi-grid">'
        f'<div class="kpi"><div class="label">参与对标企业</div><div class="val">{kpis.get("peer_count", len(peers))} 家</div><div class="hint">{" ｜ ".join(p["short_name"] for p in peers)}</div></div>'
        f'<div class="kpi"><div class="label">全量舆情监控汇总</div><div class="val">{int(kpis.get("combined_news_total") or 0):,} 条</div><div class="hint">声量领先：{_esc(kpis.get("vol_leader", "-"))} ｜ 净情感最优：{_esc(kpis.get("pos_leader", "-"))}</div></div>'
        f'<div class="kpi"><div class="label">当前高危司法红线</div><div class="val">{kpis.get("current_redlines_total", 0)} 条</div><div class="hint">历史被执行合计 {kpis.get("historical_enforcements_total", 0)} 条已分层隔离</div></div>'
        f'<div class="kpi"><div class="label">多家企业报道共同提及的主体</div><div class="val">{kpis.get("overlap_entity_count", 0)} 家</div><div class="hint">基于 {kpis.get("sample_clean_total", 0)} 篇近期去重样本提取</div></div>'
        '</div>'
    )
    peer_tr = "".join(
        f'<tr><td><strong>{_esc(p["name"])}</strong><div style="font-size:11px;color:var(--muted);">简称：{_esc(p["short_name"])} ｜ 主议题：{_esc(p["top_topic"])}</div></td>'
        f'<td class="num-col">{p["news_total"]:,}</td>'
        f'<td><span class="pill-ok">正 {p["pos_pct"]:.1f}%</span> <span class="badge">中 {p["neu_pct"]:.1f}%</span> <span class="pill-warn">负 {p["neg_pct"]:.1f}%</span>'
        f'<div style="font-size:11px;color:var(--muted);margin-top:3px;">净情感 {p["net_ratio"]:+.1f}% ｜ 权威媒体约 {p["authority_pct"]:.1f}%</div></td>'
        f'<td><strong>{p["trend_tag_count"]} 项活跃信号</strong><div style="font-size:11px;color:var(--muted);">{_esc(p["trend_tags_display"])}</div></td>'
        f'<td><strong>{p["financing_count"]} 轮</strong><div style="font-size:11px;color:var(--muted);">{_esc(p["latest_financing"])}</div></td>'
        f'<td><span class="{"pill-risk" if p["risk_dual"]["current_redlines"] > 0 else "pill-ok"}">失信、限高及近期执行 {p["risk_dual"]["current_redlines"]} 条</span>'
        f'<div style="font-size:11px;color:var(--muted);margin-top:3px;">近12月常规涉诉 {p["risk_dual"]["current_routine_total"]} ｜ 历史被执行 {p["judicial_totals"]["enforcement"]}</div></td></tr>'
        for p in peers
    ) or '<tr class="empty-row"><td colspan="6" style="color:var(--muted);">暂无对标企业数据。</td></tr>'

    charts_html = (
        '<div class="chart-grid" style="margin-top:14px;">'
        + _chart_card_html("多企业全量舆情情感结构对比", "正/中/负情感条数横向对照（全量舆情监控口径）", charts.get("sentiment_bar") or {})
        + _chart_card_html("近12个月媒体月度声量走势对比", "按月统计公开正/负面舆情曝光变化节奏", charts.get("trend_line") or {})
        + _chart_card_html("司法风险时效分层对比（当前 vs 历史）", "明确区分失信、限高及近期执行、近12月常规涉诉与历史被执行", charts.get("risk_dual_bar") or {})
        + _chart_card_html("五维舆情、经营与司法记录相对雷达图", "组内相对归一化 + 近期司法记录对应的评分综合对照", charts.get("radar") or {})
        + '</div>'
    )
    blocks.append(
        '<section class="card" id="sec-matrix">'
        + _sec_head("03", "同行全景指标矩阵与四维可视化对标", "从舆情体量、12个月趋势、经营动向、融资与风险双轨全面横向对照", "全景对标 · 四图联析")
        + kpi_html
        + '<div class="card-head-row" style="margin-top:14px;"><div class="panel-title" style="margin:0;border:0;padding:0;"><span>多企业综合指标横向对照表</span></div>'
        + f'<button class="btn-mini" onclick="exportScenarioCsv(\'cmpPeerTable\',\'多企业舆情风控对照_{_esc(sname)}.csv\')">导出 CSV</button></div>'
        + '<table id="cmpPeerTable"><thead><tr><th>对标企业</th><th>全量舆情条数</th><th>情感结构与权威度</th><th>近3–12月经营动向</th><th>融资历程</th><th>司法风险双轨状态</th></tr></thead>'
        + f'<tbody>{peer_tr}</tbody></table>'
        + charts_html
        + '</section>'
    )

    # 04 Dual-Track Judicial Risk Comparison (Current 12m vs Historical >12m)
    dual_card_html = risk_time_split.render_risk_dual_track_html(dual_agg) if dual_agg else ""
    risk_tr = "".join(
        f'<tr><td><strong>{_esc(p["short_name"])}</strong></td>'
        f'<td><span class="{"pill-risk" if p["risk_dual"]["current_redlines"] > 0 else "pill-ok"}">失信 {p["judicial_totals"]["dishonest"]} / 限高 {p["judicial_totals"]["limited"]} / 近12月被执行 {p["risk_dual"]["current_enforcement"]}</span></td>'
        f'<td>文书 {p["risk_dual"]["current_judgments"]} / 公告 {p["risk_dual"]["current_announcements"]} / 近期开庭样本 {p["risk_dual"]["current_hearings"]}</td>'
        f'<td>历史被执行 <strong>{p["judicial_totals"]["enforcement"]}</strong> 条（最新 {_esc(p["risk_dual"]["historical_enforcement_latest"])}）<div style="font-size:11px;color:var(--muted);">累计开庭 {p["judicial_totals"]["hearings"]} / 文书 {p["judicial_totals"]["judgements"]} / 公告 {p["judicial_totals"]["announcements"]}</div></td>'
        f'<td>{_esc(p["risk_dual"]["verdict"])}</td></tr>'
        for p in peers
    ) or '<tr class="empty-row"><td colspan="5" style="color:var(--muted);">暂无司法风险分层记录。</td></tr>'

    blocks.append(
        '<section class="card" id="v2-risk-dual">'
        + _sec_head("04", "司法风险时效双轨深度对比（当前存续/近12月 vs 历史已结）", "以12个月为界剥离陈年历史被执行，聚焦当前近期履约记录与近期常规涉诉", "当前风险 · 历史隔离")
        + dual_card_html
        + '<div class="card-head-row" style="margin-top:12px;"><div class="panel-title" style="margin:0;border:0;padding:0;"><span>逐企业司法风险双轨明细表</span></div>'
        + f'<button class="btn-mini" onclick="exportScenarioCsv(\'cmpRiskTable\',\'近期与历史司法记录_{_esc(sname)}.csv\')">导出 CSV</button></div>'
        + '<table id="cmpRiskTable"><thead><tr><th>对标企业</th><th>失信、限高及近期执行</th><th>近12个月常规涉诉动态</th><th>12个月前历史记录（背景参考）</th><th>双轨综合研判</th></tr></thead>'
        + f'<tbody>{risk_tr}</tbody></table>'
        + '</section>'
    )

    # 05 Shared Ecosystem Co-Mentioned Entities & Exclusive Entities
    ov_tr = "".join(
        f'<tr><td><strong>{_esc(o["entity"])}</strong></td>'
        f'<td><span class="badge">{_esc(o["type"])}</span></td>'
        f'<td><span class="pill-warn">{_esc(o["breakdown_display"])}</span></td>'
        f'<td class="num-col">{o["total_mentions"]}</td></tr>'
        for o in overlaps
    ) or '<tr class="empty-row"><td colspan="4" style="color:var(--muted);">当前近期样本暂未发现多家企业共同高频共现的外部关联实体。</td></tr>'

    ex_tr = "".join(
        f'<tr><td><span class="badge">{_esc(e["owner"])}</span></td>'
        f'<td><strong>{_esc(e["entity"])}</strong></td>'
        f'<td>{_esc(e["type"])}</td>'
        f'<td class="num-col">{e["count"]}</td></tr>'
        for e in exclusives[:18]
    ) or '<tr class="empty-row"><td colspan="4" style="color:var(--muted);">暂无单方高频共现生态实体。</td></tr>'

    blocks.append(
        '<section class="card" id="sec-eco">'
        + _sec_head("05", "跨企业共现生态与产业链关联实体", "提取近期新闻共同提及的协会、车企与供应链主体，洞察生态交集与独有伙伴", f"共同关联 {len(overlaps)} 家")
        + '<div class="card-head-row"><div class="panel-title" style="margin:0;border:0;padding:0;"><span>多企业共同高频共现实体（交集生态）</span></div>'
        + f'<button class="btn-mini" onclick="exportScenarioCsv(\'cmpOvTable\',\'共同关联生态_{_esc(sname)}.csv\')">导出 CSV</button></div>'
        + '<table id="cmpOvTable"><thead><tr><th>共同提及主体名称</th><th>实体类型</th><th>各企业报道共现次数</th><th>合计共现</th></tr></thead>'
        + f'<tbody>{ov_tr}</tbody></table>'
        + '<div class="card-head-row" style="margin-top:16px;"><div class="panel-title" style="margin:0;border:0;padding:0;"><span>各方独有高频共现实体代表（Top 18）</span></div></div>'
        + '<table><thead><tr><th>归属企业</th><th>高频共现实体</th><th>实体类型</th><th>共现次数</th></tr></thead>'
        + f'<tbody>{ex_tr}</tbody></table>'
        + '</section>'
    )

    # 06 Recent News Ledger across Peers (Filterable + Collapsible + CSV)
    l_limit = 20
    l_parts: List[str] = []
    p_opts = "".join(f'<option value="{_esc(p["short_name"])}">仅看 {_esc(p["short_name"])}</option>' for p in peers)
    for idx, r in enumerate(ledger):
        ec = ' class="row-extra"' if idx >= l_limit else ""
        s_cls = "pill-ok" if r["sentiment"] == "正面" else ("pill-risk" if r["sentiment"] == "负面" else "badge")
        l_parts.append(
            f'<tr{ec}><td><span class="badge">{_esc(r["peer"])}</span></td>'
            f'<td style="white-space:nowrap;">{_esc(r["pub_date"])}</td>'
            f'<td><strong>{_esc(r["title"])}</strong><div style="font-size:11px;color:var(--muted);">主题：{_esc(r["topic"])} ｜ 转载 {r["reprint_count"]} 次</div></td>'
            f'<td>{_esc(r["source"])}<div style="font-size:11px;color:var(--muted);">{_esc(r["media_tier"][:2])}</div></td>'
            f'<td><span class="{s_cls}">{_esc(r["sentiment"])}</span></td></tr>'
        )
    l_tr = "".join(l_parts) or '<tr class="empty-row"><td colspan="5" style="color:var(--muted);">暂无近期资讯明细。</td></tr>'
    l_btn = (
        f'<button class="btn-mini" data-open="0" data-total="{len(ledger)}" data-limit="{l_limit}" '
        f'onclick="toggleFoldRows(\'cmpLedBody\',this)">展开全部 {len(ledger)} 条</button>'
        if len(ledger) > l_limit
        else ""
    )

    blocks.append(
        '<section class="card" id="sec-ledger">'
        + _sec_head("06", "多企业近期资讯明细对标台账", "支持按对标企业、标题、媒体与主题实时筛选并导出 CSV", f"共 {len(ledger)} 篇")
        + '<div class="card-head-row"><div></div>'
        + f'<div style="display:flex;gap:6px;">{l_btn}<button class="btn-mini" onclick="exportScenarioCsv(\'cmpLedTable\',\'多企业近期资讯_{_esc(sname)}.csv\')">导出 CSV</button></div></div>'
        + '<div class="filter-bar">'
        + '<input id="cmpFilter" type="search" placeholder="筛选资讯标题、来源或主题..." oninput="filterTableRows(\'cmpFilter\',\'cmpLedBody\',\'cmpPeerSel\',0)">'
        + f'<select id="cmpPeerSel" onchange="filterTableRows(\'cmpFilter\',\'cmpLedBody\',\'cmpPeerSel\',0)"><option value="">全部对标企业</option>{p_opts}</select>'
        + f'<span class="cnt-pill" id="cmpLedBody_cnt">当前显示 {min(len(ledger), l_limit)} 条</span></div>'
        + '<table id="cmpLedTable"><thead><tr><th>企业</th><th>发布日期</th><th>资讯标题与主题</th><th>媒体来源</th><th>情感标签</th></tr></thead>'
        + f'<tbody id="cmpLedBody">{l_tr}</tbody></table>'
        + '</section>'
    )

    # 07 Glossary
    blocks.append(
        '<section class="v2-sec" id="sec-glossary">'
        + _sec_head("注释", "指标口径与专业术语注释", "便于管理层与投研风控团队统一对齐对标口径", "术语注释")
        + _glossary_html(_SCENARIO_GLOSSARY["compare"])
        + '</section>'
    )

    nav_links = [
        ("#v2-exec", "主要发现"),
        ("#sec-caliber", "口径与边界"),
        ("#sec-hygiene", "数据清洗"),
        ("#sec-matrix", "全景与图表"),
        ("#v2-risk-dual", "风险双轨"),
        ("#sec-eco", "共现生态"),
        ("#sec-ledger", "资讯明细"),
        ("#sec-glossary", "术语注释"),
    ]
    return _html_shell(
        title="多企业舆情与司法记录对标看板",
        subject_name=sname,
        hero_pill="多企业横向对标",
        hero_sub=f"对标主体：{'、'.join(m.get('full_names') or [])} ｜ 数据模式：{mode_lbl} ｜ 生成日期：{gen_date}",
        nav_links=nav_links,
        body_html="\n".join(blocks),
        gen_date=gen_date,
    )


# --------------------------------------------------------------------------- #
# 2. Multi-Sheet Excel Workbooks (`track` & `compare`)
# --------------------------------------------------------------------------- #

_NAVY_FILL = PatternFill("solid", fgColor="FF0B3768")
_SUB_FILL = PatternFill("solid", fgColor="FF1E5799")
_WHITE_FILL = PatternFill("solid", fgColor="FFFFFFFF")
_ZEBRA_FILL = PatternFill("solid", fgColor="FFF8FBFF")
_TITLE_FONT = Font(name="PingFang SC", size=13, bold=True, color="FF0B3768")
_HEADER_FONT = Font(name="PingFang SC", size=10, bold=True, color="FFFFFFFF")
_BOLD_FONT = Font(name="PingFang SC", size=10, bold=True, color="FF0F172A")
_BODY_FONT = Font(name="PingFang SC", size=10, color="FF1E293B")
_MUTED_FONT = Font(name="PingFang SC", size=9, color="FF64748B")
_THIN = Side(style="thin", color="FFCBD5E1")
_BORDER = Border(left=_THIN, right=_THIN, top=_THIN, bottom=_THIN)


def _vw(text: str) -> float:
    return sum(2.05 if unicodedata.east_asian_width(ch) in ("W", "F") else 1.0 for ch in text)


def _xl_table(
    ws,
    start_row: int,
    headers: Sequence[str],
    rows: Sequence[Sequence[Any]],
    widths: Sequence[float],
    *,
    fill=None,
    wrap_cols: Optional[set[int]] = None,
    num_cols: Optional[set[int]] = None,
) -> int:
    wrap_cols = wrap_cols or set()
    num_cols = num_cols or set()
    ws.row_dimensions[start_row].height = 25
    for idx, (h, w) in enumerate(zip(headers, widths), start=1):
        ws.column_dimensions[get_column_letter(idx)].width = max(ws.column_dimensions[get_column_letter(idx)].width or 0, w)
        c = ws.cell(start_row, idx, h)
        c.fill = fill or _NAVY_FILL
        c.font = _HEADER_FONT
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        c.border = _BORDER
    cur = start_row + 1
    actual_rows = list(rows) or [["暂无记录"] + ["-"] * (len(headers) - 1)]
    for ri, row in enumerate(actual_rows):
        zebra = ri % 2 == 1
        max_ln = 1
        for ci, val in enumerate(row, start=1):
            clean_val = (
                re.sub(r"\*\*([^*\n]{1,120})\*\*", r"\1", sanitize_scope_copy(val))
                if isinstance(val, str)
                else (val if val not in (None, "") else "-")
            )
            c = ws.cell(cur, ci, clean_val)
            txt = str(c.value)
            c.fill = _ZEBRA_FILL if zebra else _WHITE_FILL
            c.font = _BOLD_FONT if ci == 1 else _BODY_FONT
            horiz = "right" if (ci in num_cols or isinstance(val, (int, float))) else "left"
            c.alignment = Alignment(horizontal=horiz, vertical="top" if ci in wrap_cols else "center", wrap_text=(ci in wrap_cols))
            c.border = _BORDER
            if ci in wrap_cols:
                usable = max(10.0, widths[ci - 1] - 2.5)
                lns = max(1, sum(max(1, math.ceil((_vw(ln) * 1.08) / usable)) for ln in txt.split("\n")))
                max_ln = max(max_ln, lns)
        ws.row_dimensions[cur].height = max(21, min(96, max_ln * 15 + 7))
        cur += 1
    return cur + 1


def _xl_report_copy(value: Any) -> str:
    text = sanitize_scope_copy(value)
    phrases = {
        "核心商业议题与叙事主线": "主要报道主题",
        "活跃头部玩家与生态共现": "常见企业及共同提及情况",
        "信源权威度与风险信号提示": "媒体来源与供应链报道",
        "独立深度样本": "独立报道",
        "样本中声量最集中的头部玩家与产业链主体包括：": "样本中提及较多的企业和品牌包括",
        "同题共现关系检出 ": "同一报道共同提及 ",
        "组，典型联动包括": "组企业或品牌，例如",
        "等，反映大模型/运营商/整机厂正加速生态协同。": "。",
        "当前报道以单企业独立发布进展为主，建议持续跟踪跨企业联合商用签约动态。": "样本多为单家企业的进展报道。",
        "T1/T2 权威财经科技媒体占比": "主流媒体及主要财经科技媒体的报道占比",
        "T2 头部财经科技媒体": "T2 财经科技媒体",
        "窗口累计月度切片": "按月统计共",
        " 登峰": " 报道最多",
        " 观察窗口内，按自然月切片统计此主题公开报道合计 ": "，按自然月统计公开报道共 ",
        "热度峰值出现在 ": "报道最多的月份为 ",
        "。建议结合波峰月重点事件与当月政策/展催化节奏安排跟踪频次。": "。",
        "经跨通道去重与按主题筛选后保留 ": "按主题筛选并去重后共 ",
        "覆盖媒体渠道 ": "样本来自 ",
        " 家，头部渠道包括 ": " 家媒体，报道较多的有 ",
        "时间窗口为 ": "统计期间为 ",
        "深度内容分析覆盖多页采样去重后的 ": "分析采用去重后的 ",
        "窗口单次查询命中总量 ": "整段期间单次查询返回 ",
        "月度总量与明细样本分层：月度热度曲线采用逐自然月独立切片统计（规避单次查询 500 条上限截断）；主题聚类、玩家声量与共现基于多页深度采样的去重样本计算。": "按自然月分别统计报道量（单次查询最多 500 篇）。报道主题、提及企业和同篇共同出现情况按去重后的样本计算。",
        "样本检出": "样本包含",
        "，建议重点关注量产成本、核心零部件瓶颈与商业化回款验证。": "。",
        "公开行业新闻资讯检索、专题资讯跟踪通道、媒体权威层级词典与标题商业信号规则模型。": "来源为公开行业报道及相关专题。按媒体类别和报道标题进行归类。",
        "公开性边界：基于公开新闻资讯渠道检索形成，未公开的闭门融资、保密合作协议与非公开产线交付数据不在覆盖范围内。": "使用公开报道。未披露的融资、合作协议及产线交付情况未纳入。",
        "月度总量与明细样本分层：月度热度展示各自然月独立查询披露的资讯量，达到单次查询上限的月份按至少披露量解读；主题聚类、玩家声量与共现基于已取得的去重样本。": "每个自然月分别统计。达到查询上限的月份，表中篇数为已知下限。按主题或企业统计时，以去重后的报道为准。",
        "时效说明：观察窗口末月如未满自然月（如截至 12-08），已标注为「进行中不完整月」，月度环比比较仅在完整自然月间执行。": "未覆盖整月的月份单独标注。环比按两个完整月计算。",
        "逐月自然月切片热度": "月度报道量",
        "对行业资讯、月度精选与关联专题返回的相同或高度一致标题进行归一化折叠，保留真实多媒转载频次与完整来源媒体列表。": "同题报道合并计数。转载次数和媒体来源另列。",
        "标题信号词情绪与主题归类": "报道倾向与主题",
        "行业与专题公开资讯未附带预置情感标签，报告基于公开标题中的商业动向与风险信号词透明标注「偏正面 / 偏中性 / 偏谨慎风险」及六大商业主题。": "按报道标题中的关键词判断倾向并归类主题。",
        "行业与专题公开接口不返回模型情感枚举，报告基于公开标题中的商业动向与风险信号词透明标注「偏正面 / 偏中性 / 偏谨慎风险」及六大商业主题。": "按报道标题中的关键词判断倾向并归类主题。",
        "高频主体提取与同题共现": "企业及品牌共同提及",
    }
    # Quoted titles and names are source text.
    pieces = re.split(r"(「[^」]*」|“[^”]*”)", text)
    for index in range(0, len(pieces), 2):
        for before, after in phrases.items():
            if "「" not in before:
                pieces[index] = pieces[index].replace(before, after)
    text = "".join(pieces)
    for before, after in phrases.items():
        if "「" in before:
            text = text.replace(before, after)
    return text


def _append_caliber_sheet(
    wb: Workbook,
    *,
    subject_name: str,
    cf: Mapping[str, Any],
    hyg: Mapping[str, Any],
    glossary: Sequence[Tuple[str, str]],
) -> None:
    _ = hyg  # Omit internal data-hygiene disclosure from visible V3 deliverables
    ws = wb.create_sheet("数据口径与术语")
    ws.views.sheetView[0].showGridLines = True
    ws["A1"] = f"{subject_name} · 数据口径与专业术语说明"
    ws["A1"].font = _TITLE_FONT
    ws.merge_cells("A1:C1")
    ws.row_dimensions[1].height = 28
    r = _xl_table(
        ws, 3,
        ["口径项", "说明"],
        [
            ["数据范围", _xl_report_copy(cf.get("data_scope", "-"))],
            ["参考依据", _xl_report_copy(cf.get("reference_basis", "-"))],
            ["需要注意的点", _xl_report_copy(cf.get("attention_text", "-"))],
        ],
        [24, 84],
        wrap_cols={2},
    )
    ws.cell(r, 1, "专业术语与口径注释").font = _BOLD_FONT
    _xl_table(
        ws, r + 1,
        ["术语 / 指标", "定义"],
        [[_xl_report_copy(t), _xl_report_copy(d)] for t, d in glossary],
        [24, 84],
        wrap_cols={2},
    )


def build_track_workbook(payload: Mapping[str, Any], output_path: pathlib.Path) -> pathlib.Path:
    m = (payload.get("core_analysis") or {}).get("track_intelligence") or {}
    kw = str(m.get("keyword") or "行业资讯")
    wb = Workbook()

    # Sheet 1: 行业报道月度统计
    ws1 = wb.active
    ws1.title = "行业报道月度统计"
    ws1.views.sheetView[0].showGridLines = True
    ws1["A1"] = f"{kw} · 行业报道统计与主要发现（{m.get('pub_start', '-')} ~ {m.get('pub_end', '-')}）"
    ws1["A1"].font = _TITLE_FONT
    ws1.merge_cells("A1:D1")
    ws1.row_dimensions[1].height = 28
    r = _xl_table(
        ws1, 3,
        ["主题", "主要发现", "数据与说明"],
        [[_xl_report_copy(c.get("tag")), _xl_report_copy(c.get("title")), _xl_report_copy(c.get("body"))] for c in (m.get("executive_highlights") or [])],
        [24, 34, 64],
        wrap_cols={2, 3},
    )
    ws1.cell(r, 1, "按月统计报道量").font = _BOLD_FONT
    r = _xl_table(
        ws1, r + 1,
        ["月份", "统计起止日期", "公开报道量", "覆盖情况"],
        [[x["month"], x["date_range"], x["count"] if x.get("count") is not None else "-", _track_month_status(x)] for x in (m.get("monthly_trend") or [])],
        [16, 26, 18, 18],
        fill=_SUB_FILL,
        num_cols={3},
    )
    ws1.cell(r, 1, "报道倾向（按标题关键词划分）").font = _BOLD_FONT
    _xl_table(
        ws1, r + 1,
        ["情绪倾向", "独立报道篇数", "样本占比(%)"],
        [[s["label"], s["count"], s["share_pct"]] for s in (m.get("sentiment_dist") or [])],
        [20, 18, 18],
        num_cols={2, 3},
    )
    ws1.freeze_panes = "A4"

    # Sheet 2: 企业与品牌提及
    ws2 = wb.create_sheet("企业与品牌提及")
    ws2.views.sheetView[0].showGridLines = True
    ws2["A1"] = f"{kw} · 提及较多的企业与品牌"
    ws2["A1"].font = _TITLE_FONT
    ws2.merge_cells("A1:G1")
    ws2.row_dimensions[1].height = 28
    r2 = _xl_table(
        ws2, 3,
        ["排名", "企业 / 品牌主体", "曝光篇数", "样本占比(%)", "主要议题", "最新日期", "代表动态标题"],
        [[i, p["player"], p["mentions"], p["share_pct"], p["main_themes"], p["latest_date"], p["sample_title"]] for i, p in enumerate(m.get("mentioned_players") or [], start=1)],
        [8, 22, 12, 14, 28, 14, 48],
        wrap_cols={5, 7},
        num_cols={1, 3, 4},
    )
    ws2.cell(r2, 1, "同一报道中共同提及的企业与品牌").font = _BOLD_FONT
    _xl_table(
        ws2, r2 + 1,
        ["主体 A", "主体 B", "共现次数", "典型共现标题"],
        [[c["entity_a"], c["entity_b"], c["count"], c["example_title"]] for c in (m.get("cooccurrence_pairs") or [])],
        [20, 20, 12, 58],
        fill=_SUB_FILL,
        wrap_cols={4},
        num_cols={3},
    )
    ws2.freeze_panes = "A4"

    # Sheet 3: 报道主题与媒体来源
    ws3 = wb.create_sheet("报道主题与媒体来源")
    ws3.views.sheetView[0].showGridLines = True
    ws3["A1"] = f"{kw} · 报道主题与媒体来源"
    ws3["A1"].font = _TITLE_FONT
    ws3.merge_cells("A1:E1")
    ws3.row_dimensions[1].height = 28
    r3 = _xl_table(
        ws3, 3,
        ["商业主题", "独立篇数", "占比(%)", "含转载总量", "代表标题"],
        [[t["theme"], t["count"], t["share_pct"], t["total_mentions"], t["sample_title"]] for t in (m.get("theme_clusters") or [])],
        [24, 12, 12, 14, 54],
        wrap_cols={5},
        num_cols={2, 3, 4},
    )
    ws3.cell(r3, 1, "报道量最多的 12 家媒体").font = _BOLD_FONT
    r3 = _xl_table(
        ws3, r3 + 1,
        ["媒体来源", "权威层级", "报道篇数", "占比(%)"],
        [[s["source"], _xl_report_copy(s["tier"]), s["count"], s["share_pct"]] for s in (m.get("top_sources") or [])],
        [24, 28, 12, 12],
        fill=_SUB_FILL,
        num_cols={3, 4},
    )
    ws3.cell(r3, 1, "按媒体类别统计报道量").font = _BOLD_FONT
    _xl_table(
        ws3, r3 + 1,
        ["权威层级", "篇数", "占比(%)"],
        [[_xl_report_copy(t["tier"]), t["count"], t["share_pct"]] for t in (m.get("media_tiers") or [])],
        [32, 14, 14],
        num_cols={2, 3},
    )
    ws3.freeze_panes = "A4"

    # Sheet 4: sampled evidence
    ws4 = wb.create_sheet("行业资讯样本明细")
    ws4.views.sheetView[0].showGridLines = True
    _xl_table(
        ws4, 1,
        ["发布日期", "来源通道", "商业主题", "情绪倾向", "资讯标题", "媒体来源", "权威层级", "涉及主体", "转载数", "原文链接"],
        [
            [a["pub_date"], a["channel_display"], a["theme"], a["sentiment"], a["title"], a["source"], _xl_report_copy(a["media_tier"]), a["players_display"], a["reprint_count"], a["url"]]
            for a in (m.get("articles") or [])
        ],
        [13, 18, 22, 14, 48, 16, 22, 24, 10, 36],
        wrap_cols={5, 8, 10},
        num_cols={9},
    )
    ws4.freeze_panes = "A2"

    # Sheet 5: 口径清洗与术语注释
    _append_caliber_sheet(wb, subject_name=kw, cf=m.get("caliber_formal") or {}, hyg=m.get("data_hygiene") or {}, glossary=_SCENARIO_GLOSSARY["track"])

    output_path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(str(output_path))
    return output_path


def build_compare_workbook(payload: Mapping[str, Any], output_path: pathlib.Path) -> pathlib.Path:
    m = (payload.get("core_analysis") or {}).get("peer_compare") or {}
    sname = str(m.get("subject_name") or "多企业对标")
    peers = list(m.get("peers") or [])
    wb = Workbook()

    # Sheet 1: 对标总览与核心结论
    ws1 = wb.active
    ws1.title = "对标总览与核心结论"
    ws1.views.sheetView[0].showGridLines = True
    ws1["A1"] = f"{sname} · 报道量、经营动向与司法风险横向对标总览"
    ws1["A1"].font = _TITLE_FONT
    ws1.merge_cells("A1:I1")
    ws1.row_dimensions[1].height = 28
    r = _xl_table(
        ws1, 3,
        ["对标企业", "全量舆情", "正面(%)", "负面(%)", "净情感(%)", "权威媒体(%)", "活跃动向数", "融资轮次", "近期司法记录"],
        [
            [p["name"], p["news_total"], p["pos_pct"], p["neg_pct"], p["net_ratio"], p["authority_pct"], p["trend_tag_count"], p["financing_count"], p["risk_dual"]["current_redlines"]]
            for p in peers
        ],
        [32, 12, 11, 11, 12, 13, 12, 11, 14],
        num_cols={2, 3, 4, 5, 6, 7, 8, 9},
    )
    ws1.cell(r, 1, "企业对照要点").font = _BOLD_FONT
    _xl_table(
        ws1, r + 1,
        ["分析主题", "结论标题", "核心依据与建议"],
        [[c.get("tag", "-"), c.get("title", "-"), sanitize_scope_copy(c.get("body", "-"))] for c in (m.get("executive_highlights") or [])],
        [24, 34, 66],
        fill=_SUB_FILL,
        wrap_cols={2, 3},
    )
    ws1.freeze_panes = "A4"

    # Sheet 2: 月度趋势与经营融资
    ws2 = wb.create_sheet("月度趋势与经营融资")
    ws2.views.sheetView[0].showGridLines = True
    ws2["A1"] = f"{sname} · 近12个月月度曝光走势与经营融资明细"
    ws2["A1"].font = _TITLE_FONT
    ws2.merge_cells("A1:F1")
    ws2.row_dimensions[1].height = 28
    months = list(m.get("shared_months") or [])
    r2 = _xl_table(
        ws2, 3,
        ["月份"] + [f"{p['short_name']}(总/负)" for p in peers],
        [
            [mo] + [f"{p['trend_map'].get(mo, {}).get('total', 0)} / 负{p['trend_map'].get(mo, {}).get('negative', 0)}" for p in peers]
            for mo in months
        ],
        [14] + [20] * len(peers),
    )
    ws2.cell(r2, 1, "经营动向标签与最新融资对比").font = _BOLD_FONT
    _xl_table(
        ws2, r2 + 1,
        ["对标企业", "近3–12月活跃动向标签", "历史融资轮次", "最新融资记录"],
        [[p["name"], p["trend_tags_display"], p["financing_count"], p["latest_financing"]] for p in peers],
        [32, 48, 14, 34],
        fill=_SUB_FILL,
        wrap_cols={2, 4},
        num_cols={3},
    )
    ws2.freeze_panes = "A4"

    # Sheet 3: 近期与历史司法记录
    ws3 = wb.create_sheet("近期与历史司法记录")
    ws3.views.sheetView[0].showGridLines = True
    ws3["A1"] = f"{sname} · 司法诉讼风险时效分层对比（当前存续/近12月 vs 历史已结）"
    ws3["A1"].font = _TITLE_FONT
    ws3.merge_cells("A1:I1")
    ws3.row_dimensions[1].height = 28
    _xl_table(
        ws3, 3,
        ["对标企业", "失信", "限高", "近12月被执行", "历史被执行(12月前)", "历史被执行最新日", "近12月文书/公告/开庭", "累计开庭/文书", "案件情况"],
        [
            [
                p["name"],
                p["judicial_totals"]["dishonest"],
                p["judicial_totals"]["limited"],
                p["risk_dual"]["current_enforcement"],
                p["judicial_totals"]["enforcement"],
                p["risk_dual"]["historical_enforcement_latest"],
                f"文书{p['risk_dual']['current_judgments']} / 公告{p['risk_dual']['current_announcements']} / 开庭{p['risk_dual']['current_hearings']}",
                f"开庭{p['judicial_totals']['hearings']} / 文书{p['judicial_totals']['judgements']}",
                p["risk_dual"]["verdict"],
            ]
            for p in peers
        ],
        [30, 8, 8, 14, 18, 16, 26, 22, 36],
        wrap_cols={7, 9},
        num_cols={2, 3, 4, 5},
    )
    ws3.freeze_panes = "A4"

    # Sheet 4: 共现生态与近期资讯
    ws4 = wb.create_sheet("共现生态与近期资讯")
    ws4.views.sheetView[0].showGridLines = True
    ws4["A1"] = f"{sname} · 共同关联生态实体与近期资讯明细"
    ws4["A1"].font = _TITLE_FONT
    ws4.merge_cells("A1:F1")
    ws4.row_dimensions[1].height = 28
    r4 = _xl_table(
        ws4, 3,
        ["共同提及主体", "实体类型", "各企业共现次数", "合计共现"],
        [[o["entity"], o["type"], o["breakdown_display"], o["total_mentions"]] for o in (m.get("overlapping_entities") or [])],
        [34, 14, 36, 12],
        num_cols={4},
    )
    ws4.cell(r4, 1, "近期去重资讯明细台账").font = _BOLD_FONT
    _xl_table(
        ws4, r4 + 1,
        ["企业", "发布日期", "情感", "主题", "资讯标题", "媒体来源", "转载数"],
        [[r["peer"], r["pub_date"], r["sentiment"], r["topic"], r["title"], r["source"], r["reprint_count"]] for r in (m.get("recent_ledger") or [])],
        [14, 13, 10, 20, 48, 18, 10],
        fill=_SUB_FILL,
        wrap_cols={5},
        num_cols={7},
    )
    ws4.freeze_panes = "A4"

    # Sheet 5: 口径清洗与术语注释
    _append_caliber_sheet(wb, subject_name=sname, cf=m.get("caliber_formal") or {}, hyg=m.get("data_hygiene") or {}, glossary=_SCENARIO_GLOSSARY["compare"])

    output_path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(str(output_path))
    return output_path


# --------------------------------------------------------------------------- #
# 3. Editable Word Report (.docx) with 2x Retina Figures
# --------------------------------------------------------------------------- #

_C_NAVY = RGBColor(0x0B, 0x37, 0x68)
_C_INK = RGBColor(0x1E, 0x29, 0x3B)
_C_MUTED = RGBColor(0x64, 0x74, 0x8B)
_TONE_HEX = {
    "navy": ("0F3A6E", "F1F6FC"),
    "accent": ("0284C7", "F0F9FF"),
    "ok": ("15803D", "F0FDF4"),
    "warn": ("D97706", "FFFBEB"),
}


def _run_style(run, *, size: float = 9.5, bold: bool = False, color: RGBColor = _C_INK) -> None:
    run.font.name = "PingFang SC"
    run.font.size = Pt(size)
    run.bold = bold
    run.font.color.rgb = color
    rpr = run._element.get_or_add_rPr()
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = OxmlElement("w:rFonts")
        rpr.insert(0, rfonts)
    rfonts.set(qn("w:eastAsia"), "PingFang SC")


def _shade_cell(cell, hex_color: str) -> None:
    cell._tc.get_or_add_tcPr().append(parse_xml(f'<w:shd {nsdecls("w")} w:fill="{hex_color}"/>'))


def _set_cell_margins(cell, top: int = 75, bottom: int = 75, left: int = 110, right: int = 110) -> None:
    tcPr = cell._tc.get_or_add_tcPr()
    tcMar = OxmlElement("w:tcMar")
    for side, val in (("top", top), ("bottom", bottom), ("left", left), ("right", right)):
        el = OxmlElement(f"w:{side}")
        el.set(qn("w:w"), str(val))
        el.set(qn("w:type"), "dxa")
        tcMar.append(el)
    tcPr.append(tcMar)


def _clean_docx_text(val: Any) -> str:
    txt = sanitize_scope_copy(val if val not in (None, "") else "-")
    return re.sub(r"\*\*([^*\n]{1,120})\*\*", r"\1", txt)


def _add_sec_h(doc: docx.Document, title: str, subtitle: str = "") -> None:
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(12)
    p.paragraph_format.space_after = Pt(4)
    p.paragraph_format.keep_with_next = True
    _run_style(p.add_run(_clean_docx_text(title)), size=13.0, bold=True, color=_C_NAVY)
    pPr = p._p.get_or_add_pPr()
    pPr.append(parse_xml(f'<w:pBdr {nsdecls("w")}><w:bottom w:val="single" w:sz="10" w:space="4" w:color="0B3768"/></w:pBdr>'))
    if subtitle:
        ps = doc.add_paragraph()
        ps.paragraph_format.space_before = Pt(0)
        ps.paragraph_format.space_after = Pt(6)
        _run_style(ps.add_run(_clean_docx_text(subtitle)), size=8.5, color=_C_MUTED)


def _add_callout_box(doc: docx.Document, title: str, body: str, tone: str = "navy") -> None:
    bd_hex, bg_hex = _TONE_HEX.get(tone, _TONE_HEX["navy"])
    tbl = doc.add_table(rows=1, cols=1)
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    cell = tbl.cell(0, 0)
    cell.width = Cm(17.0)
    _shade_cell(cell, bg_hex)
    _set_cell_margins(cell, 95, 95, 160, 140)
    tcPr = cell._tc.get_or_add_tcPr()
    tcPr.append(parse_xml(
        f'<w:tcBorders {nsdecls("w")}>'
        f'<w:left w:val="single" w:sz="24" w:space="0" w:color="{bd_hex}"/>'
        f'<w:top w:val="single" w:sz="4" w:space="0" w:color="DBE5F0"/>'
        f'<w:right w:val="single" w:sz="4" w:space="0" w:color="DBE5F0"/>'
        f'<w:bottom w:val="single" w:sz="4" w:space="0" w:color="DBE5F0"/>'
        '</w:tcBorders>'
    ))
    p = cell.paragraphs[0]
    p.paragraph_format.space_before = Pt(0)
    p.paragraph_format.space_after = Pt(3)
    _run_style(p.add_run(_clean_docx_text(title)), size=10.0, bold=True, color=_C_NAVY)
    p2 = cell.add_paragraph()
    p2.paragraph_format.space_before = Pt(0)
    p2.paragraph_format.space_after = Pt(0)
    _run_style(p2.add_run(_clean_docx_text(body)), size=9.0, color=_C_INK)
    sp = doc.add_paragraph()
    sp.paragraph_format.space_before = Pt(0)
    sp.paragraph_format.space_after = Pt(4)


def _add_sub_h(doc: docx.Document, title: str) -> None:
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(7)
    p.paragraph_format.space_after = Pt(3)
    p.paragraph_format.keep_with_next = True
    _run_style(p.add_run(_clean_docx_text(title)), size=10.0, bold=True, color=RGBColor(0x03, 0x69, 0xA1))


def _add_docx_table(doc: docx.Document, headers: Sequence[str], rows: Sequence[Sequence[Any]], col_widths_cm: Sequence[float]) -> None:
    deduped: List[List[str]] = []
    seen_rows: set[Tuple[str, ...]] = set()
    for row in rows:
        cleaned = [_clean_docx_text(val) for val in row]
        key = tuple(cleaned)
        if key not in seen_rows:
            seen_rows.add(key)
            deduped.append(cleaned)
    actual = deduped or [["暂无记录"] + ["-"] * (len(headers) - 1)]
    tbl = doc.add_table(rows=1 + len(actual), cols=len(headers))
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    tbl.autofit = False
    tblPr = tbl._tbl.tblPr
    tblPr.append(parse_xml(
        f'<w:tblBorders {nsdecls("w")}>'
        '<w:top w:val="single" w:sz="6" w:space="0" w:color="0B3768"/>'
        '<w:bottom w:val="single" w:sz="6" w:space="0" w:color="0B3768"/>'
        '<w:insideH w:val="single" w:sz="4" w:space="0" w:color="DCE6F2"/>'
        '<w:left w:val="none"/><w:right w:val="none"/><w:insideV w:val="none"/>'
        '</w:tblBorders>'
    ))
    tbl.rows[0]._tr.get_or_add_trPr().append(OxmlElement("w:tblHeader"))
    for ci, (h, w) in enumerate(zip(headers, col_widths_cm)):
        cell = tbl.rows[0].cells[ci]
        cell.width = Cm(w)
        _shade_cell(cell, "0B3768")
        _set_cell_margins(cell, 80, 80, 90, 90)
        p = cell.paragraphs[0]
        p.paragraph_format.space_before = Pt(0)
        p.paragraph_format.space_after = Pt(0)
        _run_style(p.add_run(_clean_docx_text(h)), size=8.8, bold=True, color=RGBColor(0xFF, 0xFF, 0xFF))
    for ri, row in enumerate(actual):
        tbl.rows[ri + 1]._tr.get_or_add_trPr().append(OxmlElement("w:cantSplit"))
        bg = "F8FAFC" if ri % 2 == 1 else "FFFFFF"
        for ci, (val, w) in enumerate(zip(row, col_widths_cm)):
            cell = tbl.rows[ri + 1].cells[ci]
            cell.width = Cm(w)
            _shade_cell(cell, bg)
            _set_cell_margins(cell, 65, 65, 90, 90)
            p = cell.paragraphs[0]
            p.paragraph_format.space_before = Pt(0)
            p.paragraph_format.space_after = Pt(0)
            _run_style(p.add_run(val), size=8.4, bold=(ci == 0), color=_C_INK)
    sp = doc.add_paragraph()
    sp.paragraph_format.space_before = Pt(0)
    sp.paragraph_format.space_after = Pt(5)


def _extract_echarts_svgs(cockpit_html: str) -> List[Tuple[str, str, str]]:
    """Extract (chart_id, chart_title, svg_markup) from rendered scenario or enterprise HTML."""
    out: List[Tuple[str, str, str]] = []
    pattern = re.compile(
        r'<div class="chart-card">.*?<div class="panel-title">(.*?)</div>.*?<div class="chart-static">(<svg\b.*?</svg>)</div>',
        flags=re.S | re.I,
    )
    for idx, m in enumerate(pattern.finditer(cockpit_html or ""), start=1):
        raw_t = html.unescape(re.sub(r"<[^>]+>", " ", m.group(1)))
        title = " ".join(raw_t.replace("可视化图", "").split()) or f"统计图表 {idx}"
        svg = m.group(2)
        out.append((f"chart_{idx}", title, svg))
    return out[:6]


from chart_evidence import bind_chart_sources, launch_chart_browser


@bind_chart_sources
def _rasterize_svgs(items: Sequence[Tuple[str, str, str]]) -> Dict[str, bytes]:
    if not items:
        return {}
    try:
        from playwright.sync_api import sync_playwright
    except Exception:
        return {}
    blocks = []
    for cid, _title, svg in items:
        blocks.append(f'<div id="{cid}" style="width:960px;background:#fff;padding:6px;">{svg}</div>')
    html_page = "<!doctype html><html><body style='margin:0;background:#fff;'>" + "\n".join(blocks) + "</body></html>"
    with tempfile.NamedTemporaryFile("w", suffix=".html", encoding="utf-8", delete=False) as tf:
        tf.write(html_page)
        tmp = pathlib.Path(tf.name)
    out: Dict[str, bytes] = {}
    try:
        with sync_playwright() as p:
            browser = launch_chart_browser(p)
            page = browser.new_page(viewport={"width": 1080, "height": 900}, device_scale_factor=2)
            page.goto(f"file://{tmp.resolve()}", wait_until="load")
            for cid, _title, _svg in items:
                el = page.locator(f"#{cid}")
                if el.count() > 0:
                    out[cid] = el.screenshot(type="png")
            browser.close()
    except Exception:
        return out
    finally:
        tmp.unlink(missing_ok=True)
    return out


def build_info_scenario_docx(
    payload: Mapping[str, Any],
    output_path: pathlib.Path,
    *,
    cockpit_html: str,
) -> pathlib.Path:
    mode = resolve_scenario_mode(payload)
    meta = get_scenario_meta(mode)
    core = payload.get("core_analysis") or {}
    ds = payload.get("data_source") or {}
    gen_date = str(ds.get("generated_at") or "")[:10] or "-"
    mode_lbl = "样例演示" if ds.get("dry_run") else "实时公开数据"

    doc = docx.Document()
    sec = doc.sections[0]
    sec.page_width = Cm(21.0)
    sec.page_height = Cm(29.7)
    sec.top_margin = Cm(1.8)
    sec.bottom_margin = Cm(1.8)
    sec.left_margin = Cm(2.0)
    sec.right_margin = Cm(2.0)
    sec.different_first_page_header_footer = True

    svg_items = _extract_echarts_svgs(cockpit_html)
    png_map = _rasterize_svgs(svg_items)

    def _add_cover(subject_title: str, sub_line: str) -> None:
        tbl = doc.add_table(rows=1, cols=1)
        tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
        cell = tbl.cell(0, 0)
        cell.width = Cm(17.0)
        _shade_cell(cell, "0B3768")
        _set_cell_margins(cell, 320, 320, 260, 260)
        p0 = cell.paragraphs[0]
        p0.paragraph_format.space_after = Pt(8)
        _run_style(p0.add_run(meta["cover_tag"]), size=10.5, bold=True, color=RGBColor(0x93, 0xC5, 0xFD))
        p1 = cell.add_paragraph()
        p1.paragraph_format.space_after = Pt(10)
        _run_style(p1.add_run(f"{subject_title} · {meta['docx_prefix']}"), size=20.0, bold=True, color=RGBColor(0xFF, 0xFF, 0xFF))
        p2 = cell.add_paragraph()
        p2.paragraph_format.space_after = Pt(0)
        _run_style(p2.add_run(f"{sub_line}  ｜  数据模式：{mode_lbl}  ｜  生成日期：{gen_date}"), size=9.5, color=RGBColor(0xE2, 0xE8, 0xF0))
        sp = doc.add_paragraph()
        sp.paragraph_format.space_after = Pt(8)

    def _add_figures() -> None:
        for idx, (cid, ctitle, _svg) in enumerate(svg_items, start=1):
            img_b = png_map.get(cid)
            if not img_b:
                continue
            p_img = doc.add_paragraph()
            p_img.alignment = WD_ALIGN_PARAGRAPH.CENTER
            p_img.paragraph_format.space_before = Pt(4)
            p_img.paragraph_format.space_after = Pt(2)
            p_img.add_run().add_picture(io.BytesIO(img_b), width=Cm(15.8))
            p_cap = doc.add_paragraph()
            p_cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
            p_cap.paragraph_format.space_after = Pt(8)
            _run_style(p_cap.add_run(f"图 {idx}：{ctitle}"), size=8.5, color=_C_MUTED)

    if mode == "track":
        m = core.get("track_intelligence") or {}
        kw = str(m.get("keyword") or "行业资讯")
        monthly = list(m.get("monthly_trend") or [])
        themes = list(m.get("theme_clusters") or [])
        sent_dist = list(m.get("sentiment_dist") or [])
        top_srcs = list(m.get("top_sources") or [])
        players = list(m.get("mentioned_players") or [])
        cooccur = list(m.get("cooccurrence_pairs") or [])
        events = list(m.get("key_events") or [])
        articles = list(m.get("articles") or [])
        _add_cover(kw, f"观察窗口：{m.get('pub_start', '-')} ~ {m.get('pub_end', '-')}")
        _run_style(sec.header.paragraphs[0].add_run(f"{kw} · {meta['docx_prefix']}"), size=8.0, color=_C_MUTED)

        _add_sec_h(
            doc,
            "一、月度报道量、主题、倾向与来源",
            f"覆盖 {m.get('pub_start', '-')} 至 {m.get('pub_end', '-')} 逐月切片热度与去重报道多维结构统计",
        )
        sub1 = 1
        if monthly:
            _add_sub_h(doc, f"1.{sub1} 观察窗口逐月切片资讯热度（共 {len(monthly)} 个自然月）")
            sub1 += 1
            _add_docx_table(
                doc,
                ["自然月", "观察区间", "切片资讯量", "统计口径状态"],
                [[mo.get("month"), mo.get("date_range"), _track_month_count(mo), _track_month_status(mo)] for mo in monthly],
                [3.0, 5.4, 3.8, 4.8],
            )
        if themes:
            _add_sub_h(doc, f"1.{sub1} 报道主题分布（共 {len(themes)} 大主题）")
            sub1 += 1
            _add_docx_table(
                doc,
                ["商业主题", "去重篇数", "含转载曝光", "样本占比(推算)", "代表性报道标题"],
                [[t.get("theme"), f"{int(t.get('count') or 0)} 篇", f"{int(t.get('total_mentions') or 0)} 次", f"约 {float(t.get('share_pct') or 0):.1f}%", str(t.get("sample_title") or "-")[:42]] for t in themes],
                [3.4, 1.8, 2.0, 2.2, 7.6],
            )
        if sent_dist or top_srcs:
            _add_sub_h(doc, f"1.{sub1} 报道倾向与媒体来源")
            sub1 += 1
            if sent_dist:
                _add_docx_table(
                    doc,
                    ["情感倾向分类", "独立报道篇数", "样本占比（推算）"],
                    [[s.get("label"), f"{int(s.get('count') or 0)} 篇", f"约 {float(s.get('share_pct') or 0):.1f}%"] for s in sent_dist],
                    [6.6, 5.2, 5.2],
                )
            if top_srcs:
                _add_docx_table(
                    doc,
                    ["媒体来源", "媒体权威层级", "独立报道篇数", "样本占比（推算）"],
                    [[s.get("source"), s.get("tier"), f"{int(s.get('count') or 0)} 篇", f"约 {float(s.get('share_pct') or 0):.1f}%"] for s in top_srcs[:10]],
                    [4.2, 5.6, 3.6, 3.6],
                )
        if svg_items:
            _add_sub_h(doc, f"1.{sub1} 报道量曲线、主题格局与活跃主体可视化图谱")
            _add_figures()

        _add_sec_h(
            doc,
            "二、高频提及核心玩家声量排行与同题共现关系",
            f"识别报道中高频出现的主体 {len(players)} 家及在同一主题报道中共同出现的主体 {len(cooccur)} 组",
        )
        if players:
            _add_sub_h(doc, f"2.1 核心玩家声量排行（Top {min(len(players), 15)} / 共 {len(players)} 家）")
            _add_docx_table(
                doc,
                ["#", "企业 / 品牌主体", "篇数", "占比", "主要议题", "最新代表标题"],
                [[str(i), p["player"], str(p["mentions"]), f"{p['share_pct']:.1f}%", p["main_themes"], p["sample_title"]] for i, p in enumerate(players[:15], start=1)],
                [0.9, 2.8, 1.2, 1.4, 3.8, 6.9],
            )
        if cooccur:
            _add_sub_h(doc, f"2.2 核心玩家同题共现生态关系（共 {len(cooccur)} 组）")
            _add_docx_table(
                doc,
                ["#", "同题共现主体对", "共现篇次", "代表性共现报道标题"],
                [[str(i), c.get("pair_label"), f"{int(c.get('count') or 0)} 篇", c.get("example_title")] for i, c in enumerate(cooccur[:12], start=1)],
                [1.0, 4.4, 2.0, 9.6],
            )

        if events:
            seen_ev: set[Tuple[str, str]] = set()
            ev_uniq: List[Mapping[str, Any]] = []
            for e in events:
                ek = (str(e.get("pub_date") or ""), str(e.get("title") or "").strip())
                if ek[1] and ek not in seen_ev:
                    seen_ev.add(ek)
                    ev_uniq.append(e)
            _add_sec_h(
                doc,
                f"三、主要事件（共 {len(ev_uniq)} 条）",
                "按多通道共现与商业里程碑信号遴选近期重点行业动态",
            )
            _add_docx_table(
                doc,
                ["发布日期", "商业主题", "情感", "关键事件标题", "来源/转载"],
                [[e.get("pub_date"), e.get("theme"), e.get("sentiment"), e.get("title"), f"{e.get('source')}（{e.get('reprint_count', 1)}次）"] for e in ev_uniq[:18]],
                [2.2, 3.0, 1.6, 7.6, 2.6],
            )

        if articles:
            # Top 25 track intelligence articles ledger (deduped cleanly, prioritizing T1/T2 & high-reprint / diverse themes)
            art_ranked = sorted(
                articles,
                key=lambda a: (
                    0 if str(a.get("media_tier") or "").startswith("T1") else (1 if str(a.get("media_tier") or "").startswith("T2") else 2),
                    -int(a.get("reprint_count") or 1),
                    "" if not a.get("pub_date") else str(a.get("pub_date")),
                ),
            )
            seen_art: set[str] = set()
            top_arts: List[Mapping[str, Any]] = []
            for a in art_ranked:
                tt = str(a.get("title") or "").strip()
                if tt and tt not in seen_art:
                    seen_art.add(tt)
                    top_arts.append(a)
                if len(top_arts) >= 25:
                    break
            _add_sec_h(
                doc,
                f"四、代表性报道（精选前 {len(top_arts)} / 共 {len(articles)} 篇）",
                "优先收录央媒/头部财经科技信源及高传播度原创深度报道，全量明细详见同目录 Excel 台账",
            )
            _add_docx_table(
                doc,
                ["#", "发布日期", "商业主题", "情感", "报道标题", "媒体来源", "涉及主体"],
                [[str(i), a.get("pub_date"), a.get("theme"), a.get("sentiment"), a.get("title"), a.get("source"), a.get("players_display") or "-"] for i, a in enumerate(top_arts, start=1)],
                [0.8, 2.0, 2.8, 1.5, 5.8, 2.0, 2.1],
            )

        cf = m.get("caliber_formal") or {}
        _add_sec_h(doc, "附录一：口径与边界", "数据范围、参考依据与注意事项")
        _add_docx_table(doc, ["口径项", "详细说明"], [["数据范围", cf.get("data_scope", "-")], ["参考依据", cf.get("reference_basis", "-")], ["需要注意的点", cf.get("attention_text", "-")]], [3.4, 13.6])
        _add_sec_h(doc, "附录二：指标口径与专业术语注释", "")
        _add_docx_table(doc, ["专业术语 / 指标", "口径定义与解读提示"], [[t, d] for t, d in _SCENARIO_GLOSSARY["track"]], [4.2, 12.8])

    elif mode == "compare":
        m = core.get("peer_compare") or {}
        sname = str(m.get("subject_name") or "多企业对标")
        peers = list(m.get("peers") or [])
        shared_months = list(m.get("shared_months") or [])
        tot_series = list(m.get("monthly_total_series") or [])
        neg_series = list(m.get("monthly_neg_series") or [])
        overlaps = list(m.get("overlapping_entities") or [])
        recent_ledger = list(m.get("recent_ledger") or [])
        _add_cover(sname, f"对标主体：{'、'.join(m.get('full_names') or [])}")
        _run_style(sec.header.paragraphs[0].add_run(f"{sname} · {meta['docx_prefix']}"), size=8.0, color=_C_MUTED)

        _add_sec_h(
            doc,
            "一、同行全景舆情指标矩阵与四维可视化对比",
            "融合全量报道量、正负面占比、媒体权威度、经营动向与近期司法记录对比",
        )
        _add_sub_h(doc, "1.1 企业报道量、经营与司法记录对照表")
        _add_docx_table(
            doc,
            ["企业简称", "全量舆情", "正/负占比", "权威媒体", "活跃动向", "融资轮次", "失信、限高及近期执行 / 历史执行"],
            [
                [p["short_name"], f"{p['news_total']:,}", f"{p['pos_pct']:.1f}% / {p['neg_pct']:.1f}%", f"{p['authority_pct']:.1f}%", f"{p['trend_tag_count']}项", f"{p['financing_count']}轮", f"{p['risk_dual']['current_redlines']} / {p['judicial_totals']['enforcement']}"]
                for p in peers
            ],
            [2.4, 1.9, 2.5, 1.9, 1.8, 1.8, 4.7],
        )
        if svg_items:
            _add_sub_h(doc, f"1.2 四维舆情与司法记录横向对标可视化图谱（共 {len(svg_items)} 图）")
            _add_figures()

        _add_sec_h(
            doc,
            f"二、近 {len(shared_months) or 12} 个月月度曝光走势与经营融资对照",
            "逐月对比各方媒体总曝光量与负面舆情波动，结合活跃经营动向标签与最新融资核验基本面",
        )
        if shared_months and tot_series:
            _add_sub_h(doc, f"2.1 近 {len(shared_months)} 个月月度总声量与负面舆情明细对照（总篇数 / 负面篇数）")
            tot_map = {str(s.get("name")): list(s.get("data") or []) for s in tot_series}
            neg_map = {str(s.get("name")): list(s.get("data") or []) for s in neg_series}
            peer_names = [p["short_name"] for p in peers] or [str(s.get("name")) for s in tot_series]
            w_p = round(14.0 / max(1, len(peer_names)), 2)
            mo_rows = []
            for idx_m, mo in enumerate(shared_months):
                row_m = [str(mo)]
                for pn in peer_names:
                    tv = tot_map.get(pn, [])
                    nv = neg_map.get(pn, [])
                    t_cnt = tv[idx_m] if idx_m < len(tv) else 0
                    n_cnt = nv[idx_m] if idx_m < len(nv) else 0
                    row_m.append(f"{t_cnt} 篇 / 负 {n_cnt} 篇")
                mo_rows.append(row_m)
            _add_docx_table(doc, ["月份"] + [f"{pn}（总/负）" for pn in peer_names], mo_rows, [3.0] + [w_p] * len(peer_names))
        if peers:
            _add_sub_h(doc, "2.2 活跃经营动向标签与最新公开融资对比")
            _add_docx_table(
                doc,
                ["对标企业", "近3–12月活跃经营动向标签", "历史融资", "最新公开融资记录"],
                [[p["short_name"], p.get("trend_tags_display", "-"), f"{p.get('financing_count', 0)} 轮", p.get("latest_financing", "-")] for p in peers],
                [2.2, 7.6, 1.8, 5.4],
            )

        _add_sec_h(
            doc,
            "三、司法记录与共同提及主体",
            "明确剥离 12 个月前历史被执行陈案，同步识别跨企业高频共现的产业链生态主体",
        )
        _add_sub_h(doc, "3.1 当前与历史司法记录对照")
        _add_docx_table(
            doc,
            ["对标企业", "失信、限高及近期执行", "近12月常规涉诉", "12月前历史被执行", "风险记录类别"],
            [
                [
                    p["short_name"],
                    f"失信{p['judicial_totals']['dishonest']}/限高{p['judicial_totals']['limited']}/近12月被执行{p['risk_dual']['current_enforcement']}",
                    f"文书{p['risk_dual']['current_judgments']}/公告{p['risk_dual']['current_announcements']}/开庭{p['risk_dual']['current_hearings']}",
                    f"{p['judicial_totals']['enforcement']}条(最新{p['risk_dual']['historical_enforcement_latest']})",
                    p["risk_dual"]["verdict"],
                ]
                for p in peers
            ],
            [2.2, 3.8, 3.6, 3.4, 4.0],
        )
        if overlaps:
            _add_sub_h(doc, f"3.2 共同关联生态主体共现矩阵（Top {min(len(overlaps), 20)} / 共 {len(overlaps)} 家）")
            _add_docx_table(
                doc,
                ["#", "共同关联生态实体", "类型", "各方共现次数对照", "合计"],
                [[str(i), o["entity"], o["type"], o["breakdown_display"], f"{o['total_mentions']}次"] for i, o in enumerate(overlaps[:20], start=1)],
                [0.9, 5.4, 1.7, 7.4, 1.6],
            )

        if recent_ledger:
            # Balanced Top 25 comparative news ledger across all peers (prioritizing T1/T2 and negative/key events)
            by_peer: Dict[str, List[Mapping[str, Any]]] = {}
            for item in recent_ledger:
                by_peer.setdefault(str(item.get("peer") or "-"), []).append(item)
            for pk_list in by_peer.values():
                pk_list.sort(
                    key=lambda r: (
                        0 if "负" in str(r.get("sentiment") or "") else 1,
                        0 if str(r.get("media_tier") or "").startswith(("T1", "T2")) else 1,
                        "" if not r.get("pub_date") else str(r.get("pub_date")),
                    )
                )
            queues = [by_peer[p["short_name"]] for p in peers if p["short_name"] in by_peer]
            for k_p, v_p in by_peer.items():
                if v_p not in queues:
                    queues.append(v_p)
            picked_news: List[Mapping[str, Any]] = []
            seen_news: set[Tuple[str, str]] = set()
            while len(picked_news) < 25 and any(queues):
                nxt = []
                for q in queues:
                    if not q or len(picked_news) >= 25:
                        continue
                    it = q.pop(0)
                    nk = (str(it.get("peer") or ""), str(it.get("title") or "").strip())
                    if nk[1] and nk not in seen_news:
                        seen_news.add(nk)
                        picked_news.append(it)
                    if q:
                        nxt.append(q)
                queues = nxt
            _add_sec_h(
                doc,
                f"四、多企业近期代表性对比资讯台账（精选前 {len(picked_news)} / 共 {len(recent_ledger)} 篇）",
                "均衡抽取各方近期负面风险预警与 T1/T2 权威信源重点商业报道，便于直观对比舆论焦点",
            )
            _add_docx_table(
                doc,
                ["#", "企业", "发布日期", "情感", "商业主题", "资讯标题", "媒体来源"],
                [[str(i), r.get("peer"), r.get("pub_date"), r.get("sentiment"), r.get("topic"), r.get("title"), r.get("source")] for i, r in enumerate(picked_news, start=1)],
                [0.8, 1.8, 2.1, 1.3, 2.8, 6.2, 2.0],
            )

        cf = m.get("caliber_formal") or {}
        _add_sec_h(doc, "附录一：口径与边界", "数据范围、参考依据与注意事项")
        _add_docx_table(doc, ["口径项", "详细说明"], [["数据范围", cf.get("data_scope", "-")], ["参考依据", cf.get("reference_basis", "-")], ["需要注意的点", cf.get("attention_text", "-")]], [3.4, 13.6])
        _add_sec_h(doc, "附录二：指标口径与专业术语注释", "")
        _add_docx_table(doc, ["专业术语 / 指标", "口径定义与解读提示"], [[t, d] for t, d in _SCENARIO_GLOSSARY["compare"]], [4.2, 12.8])

    else:  # enterprise (single-enterprise multi-source news, sentiment, forensics & risk dual-track)
        from info_feed_model import build_info_feed_model
        from info_forensics import build_info_forensics

        subj = payload.get("subject") or {}
        en = ds.get("enabled_modules") or {}
        deep_on = bool(en.get("deep_probe_enabled", True))
        dry_run = bool(ds.get("dry_run"))
        feed = core.get("info_feed") if isinstance(core.get("info_feed"), Mapping) else build_info_feed_model(payload, dry_run=dry_run)
        fore = core.get("info_forensics") if isinstance(core.get("info_forensics"), Mapping) else build_info_forensics(payload, dry_run=dry_run, deep_probe_enabled=deep_on)
        fk = fore.get("summary_kpis") or {}
        td = fore.get("temporal_density") or {}
        cc = (fore.get("consistency_check") or {}) if deep_on else {}
        dual = (payload.get("risk_dual_track") or {}) if deep_on else {}

        ent_name = str(subj.get("enterprise") or feed.get("subject_name") or subj.get("matchKeyword") or subj.get("match_raw") or "目标企业")
        sub_bits = [
            f"去重独立报道 {fk.get('unique_stories', len(feed.get('all_feeds') or []))} 篇",
            f"T1+T2 权威媒体占比 {fk.get('authority_media_share', '-')}",
            f"近期活跃度：{td.get('status', '-')}",
        ]
        _add_cover(ent_name, " · ".join(sub_bits))
        _run_style(sec.header.paragraphs[0].add_run(f"{ent_name} · {meta['docx_prefix']}"), size=8.0, color=_C_MUTED)

        # Chapter 1: Core Monitoring KPIs & High-DPI Visual Charts
        _add_sec_h(doc, "一、核心监测指标与情感趋势全景", "汇总企业资讯声量、情感结构、多源通道命中与核心统计图谱")
        kpi_rows: List[List[Any]] = []
        for m_item in (payload.get("metrics") or [])[:8]:
            if not isinstance(m_item, Mapping):
                continue
            val_str = str(m_item.get("value") or "-")
            if m_item.get("delta"):
                val_str = f"{val_str}（{m_item.get('delta')}）"
            kpi_rows.append([m_item.get("label") or "-", val_str, m_item.get("hint") or "-"])
        kpi_rows.append([
            "去重独立报道 / 权威媒体占比",
            f"{fk.get('unique_stories', '-')} 篇 / {fk.get('authority_media_share', '-')}",
            f"头部商业议题：{fk.get('top_topic', '-')}；近 7/30/90 天曝光 {td.get('last_7d', 0)}/{td.get('last_30d', 0)}/{td.get('last_90d', 0)} 篇（最新 {td.get('latest_date', '-')}）",
        ])
        if cc.get("verdict"):
            kpi_rows.append([
                "经营与司法记录对照",
                str(cc.get("verdict")),
                f"经营动向标签 {len(cc.get('trend_tags') or [])} 项 · 历史融资 {cc.get('financing_count', 0)} 轮 · 近期及历史风险：{cc.get('risk_dual_verdict') or dual.get('verdict') or '-'}",
            ])
        _add_docx_table(doc, ["核心指标", "统计结果", "口径与补充说明"], kpi_rows, [4.2, 4.4, 8.4])
        _add_figures()

        # Chapter 2: Multi-source Channel, Topic Clusters & Media Authority T1-T4 Breakdown
        _add_sec_h(doc, "二、多源通道构成、商业议题聚类与媒体权威度分层", "跨通道独立计量，禁止跨产品直接相加替代独立事件总数")
        comp_rows = list(feed.get("company_rows") or [])
        ind_rows = list(feed.get("industry_rows") or [])
        top_rows = list(feed.get("topic_rows") or [])

        def _latest_dt(rows_list: Sequence[Mapping[str, Any]]) -> str:
            dts = sorted([str(r.get("pub_time") or "")[:10] for r in rows_list if str(r.get("pub_time") or "").strip() not in ("", "-")], reverse=True)
            return dts[0] if dts else "-"

        ch_table_rows = [
            ["企业主体资讯", f"{len(comp_rows)} 条（当前分页样本）", _latest_dt(comp_rows), "按企业主体精准匹配返回，附带上游情感模型标签"],
            ["全文 / 行业检索", f"{len(ind_rows)} 条", _latest_dt(ind_rows), "按主体名称/关键词全网行业资讯检索，独立口径"],
            ["主题跟踪资讯", f"{len(top_rows)} 条", _latest_dt(top_rows), "按专题线索跟踪命中，与行业检索可能存在同题转载"],
        ]
        _add_docx_table(doc, ["信息通道", "样本收录量", "最新日期", "通道口径与定位说明"], ch_table_rows, [3.2, 3.4, 2.4, 8.0])

        topic_clusters = list(fore.get("topic_clusters") or [])
        tot_unique = max(1, sum(int(x.get("unique_count") or 0) for x in topic_clusters))
        topic_focus_map = {
            "新品发布与技术突破": "追踪产品迭代、技术路线验证与量产商业化节奏",
            "战略合作与生态签约": "核查头部客户/供应链绑定深度与落地交付节点",
            "融资扩产与资本运作": "对照工商融资与产能公告，验证资本开支与资金实力",
            "财报业绩与经营数据": "结合定期报告核实营收利润增速与盈利质量",
            "争议风险与负面舆情": "优先溯源官方回应及司法进展，评估声誉与履约影响",
            "高管与组织变动": "关注核心高管变动对公司治理与战略连续性的影响",
            "市场中标与榜单荣誉": "结合招投标公开记录验证订单增量与行业地位",
            "常规企业/行业动态": "常规跟踪作为行业景气与市场能见度背景参考",
        }
        if topic_clusters:
            _add_docx_table(
                doc,
                ["商业议题分类", "去重篇数", "含转载曝光", "样本占比(推算)", "后续核查事项"],
                [
                    [
                        str(x.get("topic") or "-"),
                        f"{int(x.get('unique_count') or 0)} 篇",
                        f"{int(x.get('total_mentions') or 0)} 次",
                        f"约 {int(x.get('unique_count') or 0) * 100.0 / tot_unique:.1f}%",
                        topic_focus_map.get(str(x.get("topic") or ""), "结合原文来源与时效窗口持续跟踪"),
                    ]
                    for x in topic_clusters
                ],
                [3.6, 1.9, 2.0, 2.4, 7.1],
            )

        media_tiers = list(fore.get("media_tiers") or [])
        tier_note_map = {
            "T1": "最高公信力，优先作为核心决策与定性参考依据",
            "T2": "主流商业与科技财经媒体，反映资本与产业界核心叙事",
            "T3": "细分行业与区域垂直媒体，补充产业链落地与区域动态",
            "T4": "聚合分发与自媒体渠道，仅作传播热度辅助，重大结论须回溯原文",
        }
        if media_tiers:
            mt_rows = []
            for mt in media_tiers:
                t_lbl = str(mt.get("tier") or "-")
                t_prefix = t_lbl[:2].upper()
                mt_rows.append([
                    t_lbl,
                    f"{int(mt.get('count') or 0)} 篇",
                    f"约 {float(mt.get('share_pct') or 0.0):.1f}%",
                    tier_note_map.get(t_prefix, "按来源公信力分级加权解读"),
                ])
            _add_docx_table(doc, ["媒体权威层级", "报道篇数", "样本占比(推算)", "信源特征与核验权重"], mt_rows, [4.6, 2.0, 2.4, 8.0])

        # Chapter 3: Top Signal Events & Risk / Opportunity Highlights
        _add_sec_h(doc, "三、高传播信号事件排行与风险/机会重点动态", "聚焦多媒高频转载焦点、负面/涉诉预警及最新跨通道战略动态")
        prop_list = list(fore.get("propagation_ranking") or [])[:12]
        if prop_list:
            _add_docx_table(
                doc,
                ["#", "核心传播事件标题", "商业主题", "媒体层级", "转载", "发布日期"],
                [
                    [
                        str(i),
                        str(p.get("title") or "-"),
                        str(p.get("topic") or "-"),
                        str(p.get("media_tier") or "-"),
                        f"{int(p.get('reprint_count') or 1)}次",
                        str(p.get("pub_time") or "-")[:10],
                    ]
                    for i, p in enumerate(prop_list, start=1)
                ],
                [0.8, 6.8, 3.0, 2.8, 1.3, 2.3],
            )

        # Build Risk/Negative & Opportunity/Cross-channel highlights table
        all_feeds = list(feed.get("all_feeds") or [])
        sig_rows: List[List[str]] = []
        seen_titles: set[str] = set()
        # 1) Negative / risk-tagged signals first
        neg_items = [r for r in all_feeds if "负" in str(r.get("sentiment") or "")]
        for r in neg_items[:6]:
            t_str = str(r.get("title") or "-").strip()
            if t_str in seen_titles:
                continue
            seen_titles.add(t_str)
            snip = str(r.get("snippet") or "").strip()
            from docx_report_kit import _fit_complete_clauses

            desc = f"{t_str}（摘要：{_fit_complete_clauses(snip, max_chars=110, end_period=False)}）" if snip and snip != "-" else t_str
            sig_rows.append(["风险/负面预警", str(r.get("pub_time") or "-")[:10], desc, str(r.get("source") or "-")])
        # 2) Latest cross-channel industry/topic opportunity signals
        for r in (ind_rows + top_rows):
            t_str = str(r.get("title") or "-").strip()
            if t_str in seen_titles:
                continue
            seen_titles.add(t_str)
            sig_rows.append(["跨通道热点动态", str(r.get("pub_time") or "-")[:10], t_str, str(r.get("source") or "-")])
            if len(sig_rows) >= 10:
                break
        # 3) Fill with top positive company news if sparse
        if len(sig_rows) < 6:
            pos_items = [r for r in comp_rows if "正" in str(r.get("sentiment") or "")]
            for r in pos_items:
                t_str = str(r.get("title") or "-").strip()
                if t_str in seen_titles:
                    continue
                seen_titles.add(t_str)
                sig_rows.append(["正向机会动态", str(r.get("pub_time") or "-")[:10], t_str, str(r.get("source") or "-")])
                if len(sig_rows) >= 8:
                    break
        if sig_rows:
            _add_docx_table(doc, ["信号类别", "发布日期", "重点资讯标题与关键线索", "来源媒体"], sig_rows, [2.7, 2.3, 9.4, 2.6])

        # Chapter 4 (Opt-in): Operational Momentum, Financing & Judicial Risk Dual-Track Cross-Verification
        if deep_on:
            _add_sec_h(doc, "四、经营、融资与司法记录对照", "对照公开报道、经营情况和近 12 个月司法记录")
            chk_rows = [
                [c.get("dimension", "-"), c.get("media_signal", "-"), c.get("cross_mcp_fact", "-"), c.get("status", "-")]
                for c in (cc.get("checks") or [])
                if isinstance(c, Mapping)
            ]
            if chk_rows:
                _add_docx_table(doc, ["核验维度", "媒体侧舆情信号", "经营与司法记录", "核对判定"], chk_rows, [3.2, 3.6, 7.2, 3.0])

            probe_info = cc.get("probe") if isinstance(cc.get("probe"), Mapping) else {}
            fin_samples = list(probe_info.get("financing_samples") or [])[:5]
            if fin_samples:
                _add_docx_table(
                    doc,
                    ["融资轮次", "披露日期", "融资金额", "参与投资方（公开披露）"],
                    [[f.get("round", "-"), f.get("date", "-"), f.get("amount", "-"), f.get("investors", "-")] for f in fin_samples],
                    [2.6, 2.5, 3.4, 8.5],
                )

            if dual.get("current_items") or dual.get("historical_items"):
                cur_txt = "\n".join(f"• {x.get('category', '')}：{x.get('label', '')}" for x in (dual.get("current_items") or [])) or "当前存续及近12个月内未检出新增实质风险"
                hist_txt = "\n".join(f"• {x.get('category', '')}：{x.get('label', '')}" for x in (dual.get("historical_items") or [])) or "未检出12个月前历史风险记录"
                _add_docx_table(
                    doc,
                    ["风险时效轨道", f"核查明细（切分点：{dual.get('cutoff_date', '-')} ｜ {wording(str(dual.get('verdict', '-')))}）"],
                    [
                        ["当前存续 / 近12个月新增（优先核验）", cur_txt],
                        ["历史已结 / 12个月前记录（背景参考）", hist_txt],
                    ],
                    [4.8, 12.2],
                )

        # Chapter 5 (or 4 when deep_on=False): Co-occurring Entities & Actionable Tracking Recommendations
        ch_co = "五" if deep_on else "四"
        ch_app1 = "六" if deep_on else "五"
        ch_app2 = "七" if deep_on else "六"
        _add_sec_h(doc, f"{ch_co}、高频共现生态主体与后续定向追踪建议", "识别新闻高频伴生上下游/竞品主体，输出可执行的分层情报监测方案")
        rel_ents = list(feed.get("related_enterprises") or [])[:12]
        if rel_ents:
            _add_docx_table(
                doc,
                ["#", "共现关联主体名称", "主体类型", "共现频次", "追踪监测定位"],
                [
                    [
                        str(i),
                        str(e.get("name") or "-"),
                        str(e.get("type") or "企业"),
                        f"{int(e.get('count') or 0)} 次",
                        "高频生态/行业共现方，建议纳入产业链联动监测名单" if int(e.get("count") or 0) >= 5 else "常规关联提及方，按季度复核合作或竞争动向",
                    ]
                    for i, e in enumerate(rel_ents, start=1)
                ],
                [0.8, 6.2, 1.8, 1.8, 6.4],
            )

        # Actionable Tracking Recommendations table
        top_topic_name = str(fk.get("top_topic") or "核心主营业务动态")
        top_rel_names = "、".join(str(e.get("name") or "") for e in rel_ents[:3] if e.get("name")) or "头部关联生态方"
        neg_metric_val = next((m.get("value") for m in (payload.get("metrics") or []) if "负面" in str(m.get("label") or "")), "-")
        if deep_on:
            trend_tags_str = "、".join(str(t) for t in (cc.get("trend_tags") or [])[:4]) or "日常经营与产能动态"
            rec_rows = [
                [
                    "权威信源与主议题定向盯盘",
                    f"当前头部议题为「{top_topic_name}」，T1+T2 权威媒体占比 {fk.get('authority_media_share', '-')}",
                    "以周度频率定向监测 T1/T2 财经媒体及官方披露渠道，过滤低权威聚合转载噪音，优先跟踪重大产品发布与战略签约落地。",
                ],
                [
                    "近12个月涉诉与负面信号复核",
                    f"全量负面资讯标签 {neg_metric_val} 条，司法记录核查：{dual.get('verdict') or '常规监测'}",
                    "对负面/知识产权争议及近 12 个月新增裁判文书、法院公告与开庭动态逐项核验原被告角色与涉案标的，剥离历史已结陈案干扰。",
                ],
                [
                    "经营与融资事件核对",
                    f"经营侧检出近期动向（{trend_tags_str}）与历史融资 {cc.get('financing_count', 0)} 轮",
                    "将外部扩产、签约及融资报道与工商变更、中标公示及定期财报交叉比对，识别仅停留在公关层面的预期炒作与实质业务增长。",
                ],
                [
                    "高频共现生态圈联动监测",
                    f"高频共现主体包括 {top_rel_names}",
                    "将 Top 共现供应链伙伴、大客户与同业竞品纳入同步观察池，提前捕捉产业链订单转移、技术合作升级与专利竞争态势。",
                ],
            ]
        else:
            rec_rows = [
                [
                    "权威信源与主议题定向盯盘",
                    f"当前头部议题为「{top_topic_name}」，T1+T2 权威媒体占比 {fk.get('authority_media_share', '-')}",
                    "以周度频率定向监测 T1/T2 财经媒体及官方披露渠道，过滤低权威聚合转载噪音，优先跟踪重大产品发布与战略签约落地。",
                ],
                [
                    "负面舆情信号溯源复核",
                    f"全量负面资讯标签 {neg_metric_val} 条",
                    "对负面报道优先溯源首发媒体、官方公告与企业公开回应，核验事件进展、传播范围与同题转载脉络。",
                ],
                [
                    "高频共现生态圈联动监测",
                    f"高频共现主体包括 {top_rel_names}",
                    "将 Top 共现供应链伙伴、大客户与同业竞品纳入同步观察池，提前捕捉产业链订单转移、技术合作升级与市场竞争动向。",
                ],
            ]
        _add_docx_table(doc, ["优先追踪方向", "数据触发依据", "建议监测动作与复核频次"], rec_rows, [3.6, 5.4, 8.0])

        # Appendix 1: Caliber & Boundaries (strictly 口径与边界 ONLY — ZERO hygiene/cleaning disclosure)
        cal = payload.get("caliber") or {}
        scope_txt = str(
            cal.get("data_scope")
            or (
                "企业资讯查询、企业资讯监控、资讯全文检索、资讯主题跟踪及关联经营/司法公开核查。"
                if deep_on
                else "企业资讯查询、企业资讯监控、资讯全文检索与资讯主题跟踪。"
            )
        )
        ref_txt = str(cal.get("reference_basis") or (DOMAIN_REF_BASIS if deep_on else DOMAIN_REF_BASIS_BASIC))
        attn_txt = str(
            cal.get("limit")
            or (
                "各通道数据来自公开新闻与合规公示渠道，跨通道记录数不可直接相加，重大决策建议核验原文与官方公告。"
                if deep_on
                else "各通道数据来自公开新闻资讯渠道，跨通道记录数不可直接相加，重大决策建议核验原文与官方公告。"
            )
        )
        _add_sec_h(doc, f"{ch_app1}、口径与边界", "明确数据范围、公开参考依据与使用边界")
        _add_docx_table(
            doc,
            ["口径项", "详细说明"],
            [
                ["数据范围", scope_txt],
                ["参考依据", ref_txt],
                ["需要注意的点", attn_txt],
            ],
            [3.4, 13.6],
        )

        # Appendix 2: Glossary
        _add_sec_h(doc, f"{ch_app2}、指标口径与专业术语注释", "")
        _add_docx_table(doc, ["专业术语 / 指标", "口径定义与解读提示"], [[t, d] for t, d in get_domain_glossary(payload)], [4.2, 12.8])

    output_path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(output_path))
    return output_path


# --------------------------------------------------------------------------- #
# 4. Executive IM Markdown Brief (`track` & `compare`)
# --------------------------------------------------------------------------- #

def render_info_scenario_brief_markdown(payload: Mapping[str, Any]) -> str:
    mode = resolve_scenario_mode(payload)
    core = payload.get("core_analysis") or {}
    ds = payload.get("data_source") or {}
    gen_date = str(ds.get("generated_at") or "")[:10] or "-"

    if mode == "track":
        m = core.get("track_intelligence") or {}
        kw = str(m.get("keyword") or "行业资讯")
        cf = m.get("caliber_formal") or {}
        hyg = m.get("data_hygiene") or {}
        kpis = m.get("kpis") or {}
        lines: List[str] = [
            f"# 赛道舆情速报 · {kw}",
            "",
            f"> 观察窗口：{m.get('pub_start', '-')} ~ {m.get('pub_end', '-')} ｜ 生成日期：{gen_date}",
            "",
            "## 一、赛道主要发现",
            "",
        ]
        for c in (m.get("executive_highlights") or [])[:4]:
            lines.append(f"- **【{c.get('tag', '-')}】{c.get('title', '-')}**：{highlight_conclusion_markdown(c.get('body', '-'))}")
        lines.extend([
            "",
            "## 二、口径与边界",
            "",
            f"- **数据范围**：{sanitize_scope_copy(cf.get('data_scope', '-'))}",
            f"- **参考依据**：{sanitize_scope_copy(cf.get('reference_basis', '-'))}",
            f"- **需要注意的点**：{sanitize_scope_copy(cf.get('attention_text', '-'))}",
            "",
            "## 三、核心量化指标与月度热度",
            "",
            f"- **各月披露资讯量**：{_track_sum_display(kpis)}（可核对月份峰值 {kpis.get('peak_month', '-')}，环比 {kpis.get('mom_label', '-')}）",
            f"- **去重报道样本**：`{kpis.get('clean_articles', 0)}` 篇（覆盖 `{kpis.get('unique_sources', 0)}` 家信源，权威媒体占比 `约 {kpis.get('authority_share_pct', 0):.1f}%`）",
            f"- **高频提及玩家主体**：`{kpis.get('unique_players', 0)} 家`（同题共现 `{kpis.get('cooccur_pairs', 0)}` 组，主导主题：`{kpis.get('top_theme', '-')}`）",
            "",
            "| 自然月 | 切片资讯量 | 状态 |",
            "| --- | ---: | --- |",
        ])
        for mo in (m.get("monthly_trend") or []):
            lines.append(f"| `{mo['month']}` | {_track_month_count(mo)} | {_track_month_status(mo)} |")
        lines.extend(["", "## 四、头部提及玩家与关键事件精选", ""])
        for p in (m.get("mentioned_players") or [])[:8]:
            lines.append(f"- **玩家声量**：`{p['player']}`（{p['mentions']}篇 / 约 {p['share_pct']:.1f}%）｜主议题：{p['main_themes']}｜最新：{p['latest_date']}")
        lines.append("")
        for ev in (m.get("key_events") or [])[:6]:
            lines.append(f"- **[{ev['pub_date']} · {ev['theme']}]** {ev['title']}（{ev['source']}）")
        lines.extend([
            "",
            "## 五、数据问题发现以及处理方式",
            "",
            f"- **核查总览**：{highlight_conclusion_markdown(hyg.get('summary_text', '-'))}",
        ])
        for fa in (hyg.get("findings_and_actions") or []):
            lines.append(f"- **{fa.get('问题类型', '-')}**：{fa.get('发现情况', '-')} → 处理方式：{fa.get('处理方式', '-')}")
        lines.extend(["", "## 六、指标口径与专业术语注释", ""])
        for t, d in _SCENARIO_GLOSSARY["track"]:
            lines.append(f"- **{t}**：{d}")
        lines.extend(["", "---", f"注：完整交互式赛道看板、图表与可编辑文档请查看同目录 `.html`、`.pdf`、`.xlsx` 与 `.docx` 文件（生成日期：{gen_date}）。"])
        return "\n".join(lines).rstrip() + "\n"

    # compare
    m = core.get("peer_compare") or {}
    sname = str(m.get("subject_name") or "多企业对标")
    cf = m.get("caliber_formal") or {}
    hyg = m.get("data_hygiene") or {}
    kpis = m.get("kpis") or {}
    peers = list(m.get("peers") or [])
    dual = m.get("risk_dual_track") or {}
    lines = [
        f"# 多企业舆情对标速报 · {sname}",
        "",
        f"> 对标主体：{'、'.join(m.get('full_names') or [])} ｜ 生成日期：{gen_date}",
        "",
        "## 一、核心对标研判",
        "",
    ]
    for c in (m.get("executive_highlights") or [])[:4]:
        lines.append(f"- **【{c.get('tag', '-')}】{c.get('title', '-')}**：{highlight_conclusion_markdown(c.get('body', '-'))}")
    lines.extend([
        "",
        "## 二、口径与边界",
        "",
        f"- **数据范围**：{sanitize_scope_copy(cf.get('data_scope', '-'))}",
        f"- **参考依据**：{sanitize_scope_copy(cf.get('reference_basis', '-'))}",
        f"- **需要注意的点**：{sanitize_scope_copy(cf.get('attention_text', '-'))}",
        "",
        "## 三、核心指标与舆情结构横向对照",
        "",
        f"- **对标企业数**：`{kpis.get('peer_count', len(peers))} 家` ｜ **舆情总条数**：`{int(kpis.get('combined_news_total') or 0):,}` 条 ｜ **声量领先企业**：`{kpis.get('vol_leader', '-')}` ｜ **失信、限高及近期执行**：`{kpis.get('current_redlines_total', 0)} 条`",
        "",
        "| 企业简称 | 全量舆情 | 正/负占比 | 净情感 | 权威媒体 | 经营动向 | 融资 | 失信、限高及近期执行 / 历史执行 |",
        "| --- | ---: | --- | ---: | ---: | --- | ---: | --- |",
    ])
    for p in peers:
        lines.append(
            f"| **{p['short_name']}** | `{p['news_total']:,}` | `{p['pos_pct']:.1f}% / {p['neg_pct']:.1f}%` | `{p['net_ratio']:+.1f}%` | `约 {p['authority_pct']:.1f}%` | `{p['trend_tag_count']}项` | `{p['financing_count']}轮` | `{p['risk_dual']['current_redlines']} / {p['judicial_totals']['enforcement']}` |"
        )
    lines.extend([
        "",
        "## 四、当前与历史司法记录（当前存续/近12月 vs 历史已结）",
        "",
        f"- **双轨综合结论**：{wording(str(dual.get('verdict', '-')))}（窗口切分点：{dual.get('cutoff_date', '-')}）",
    ])
    for p in peers:
        rd = p["risk_dual"]
        lines.append(
            f"- **{p['short_name']}**：失信、限高及近期执行 {rd['current_redlines']} 条（失信 {p['judicial_totals']['dishonest']} / 限高 {p['judicial_totals']['limited']} / 近12月被执行 {rd['current_enforcement']}）；"
            f"近12月常规涉诉（文书 {rd['current_judgments']} / 公告 {rd['current_announcements']} / 开庭样本 {rd['current_hearings']}）；"
            f"12月前历史被执行 {p['judicial_totals']['enforcement']} 条（最新 {rd['historical_enforcement_latest']}）。"
        )
    overlaps = list(m.get("overlapping_entities") or [])
    if overlaps:
        lines.extend(["", f"### 跨企业共同关联生态实体（共 {len(overlaps)} 家）", ""])
        for o in overlaps[:8]:
            lines.append(f"- `{o['entity']}`（{o['type']}）｜{o['breakdown_display']}")
    lines.extend([
        "",
        "## 五、数据问题发现以及处理方式",
        "",
        f"- **核查总览**：{highlight_conclusion_markdown(hyg.get('summary_text', '-'))}",
    ])
    for fa in (hyg.get("findings_and_actions") or []):
        lines.append(f"- **{fa.get('问题类型', '-')}**：{fa.get('发现情况', '-')} → 处理方式：{fa.get('处理方式', '-')}")
    lines.extend(["", "## 六、指标口径与专业术语注释", ""])
    for t, d in _SCENARIO_GLOSSARY["compare"]:
        lines.append(f"- **{t}**：{d}")
    lines.extend(["", "---", f"注：完整交互式对比看板、图表与可编辑文档请查看同目录 `.html`、`.pdf`、`.xlsx` 与 `.docx` 文件（生成日期：{gen_date}）。"])
    return "\n".join(lines).rstrip() + "\n"
