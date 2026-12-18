#!/usr/bin/env python3
"""Offline interactive Information Feed Stream, L3 Forensics & Opt-In L4 Consistency Board HTML."""
from __future__ import annotations

import html
import json
import pathlib
from typing import Any, Dict, List, Mapping

from info_feed_model import build_info_feed_model
from info_forensics import build_info_forensics
from static_charts import embed_static_charts


def _esc(val: Any) -> str:
    return html.escape("" if val is None else str(val), quote=True)


def _chart_block(title: str, chart_type: str, spec: Dict[str, Any]) -> str:
    spec_json = html.escape(json.dumps(spec, ensure_ascii=False), quote=True)
    return (
        '<div class="chart-card">'
        f'<div class="panel-title">{_esc(title)}</div>'
        f'<div class="chart-canvas" data-chart="{_esc(chart_type)}" data-spec="{spec_json}"></div>'
        '</div>'
    )


def render_info_feed_html(payload: Mapping[str, Any]) -> str:
    """Render standalone offline Multi-Source Information Feed Explorer HTML."""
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

    vendor_path = pathlib.Path(__file__).resolve().parents[1] / "assets" / "vendor" / "echarts.min.js"
    vendor_js = vendor_path.read_text(encoding="utf-8") if vendor_path.exists() else ""

    charts: List[str] = []
    if model.get("sentiment_dist"):
        charts.append(
            _chart_block(
                "企业主体资讯情感分布",
                "pie",
                {"type": "pie", "donut": True, "data": [{"name": s["category"], "value": s["count"]} for s in model["sentiment_dist"]]},
            )
        )
    if model.get("trend_rows"):
        tr = model["trend_rows"]
        charts.append(
            _chart_block(
                "资讯情感月度趋势（负面 / 正面 / 中性）",
                "line",
                {
                    "type": "line",
                    "area": False,
                    "x": [t["period"] for t in tr],
                    "series": [
                        {"name": "负面", "data": [t["neg"] for t in tr]},
                        {"name": "正面", "data": [t["pos"] for t in tr]},
                        {"name": "中性", "data": [t["neu"] for t in tr]},
                    ],
                },
            )
        )
    if forensics.get("topic_clusters"):
        top_t = list(forensics["topic_clusters"])[:8][::-1]
        charts.append(
            _chart_block(
                "核心商业议题聚类分布（去重独立报道篇数）",
                "bar",
                {
                    "type": "bar",
                    "orient": "h",
                    "names": [str(t.get("topic") or "-")[:16] for t in top_t],
                    "values": [int(t.get("unique_count") or 0) for t in top_t],
                },
            )
        )
    if model.get("related_enterprises"):
        top_e = model["related_enterprises"][:8][::-1]
        charts.append(
            _chart_block(
                "共现关联企业频次 TOP",
                "bar",
                {"type": "bar", "orient": "h", "names": [e["name"][:16] for e in top_e], "values": [e["count"] for e in top_e]},
            )
        )
    if not charts:
        qr = ds.get("quality_report") or {}
        cov = int(qr.get("coverage_pct") or 0)
        pop, tot = qr.get("populated_sections", 0), qr.get("total_sections", 0)
        charts.append(
            _chart_block(
                "资讯维度证据覆盖度（低覆盖时需扩大检索窗口）",
                "gauge",
                {"type": "gauge", "value": cov, "max": 100, "level": f"覆盖 {cov}%（{pop}/{tot} 节）"},
            )
        )
    charts_html = f'<div class="chart-grid">{"".join(charts)}</div>'

    fk = forensics.get("summary_kpis") or {}
    td = forensics.get("temporal_density") or {}
    kpis = list(model.get("kpis") or [])
    kpis.append({"label": "核心主题 / 权威媒体", "value": f"{fk.get('authority_media_share', '-')}", "hint": f"主主题：{fk.get('top_topic', '-')} ｜ 7/30/90d：{td.get('last_7d', 0)}/{td.get('last_30d', 0)}/{td.get('last_90d', 0)}"})
    if deep_on:
        cc = forensics.get("consistency_check") or {}
        if cc:
            kpis.append({"label": "经营与风险交叉核对", "value": str(cc.get("verdict", "-")), "hint": "跨经营动向/融资与风控诉讼交叉验证"})
    kpi_html = "".join(
        f'<div class="kpi"><div class="kl">{_esc(k["label"])}</div>'
        f'<div class="kv">{_esc(k["value"])}</div>'
        f'<div class="kh">{_esc(k["hint"])}</div></div>'
        for k in kpis
    )
    disc_html = '<div class="notice">' + "".join(f'<div>• {_esc(d)}</div>' for d in model.get("disclosures") or []) + "</div>"
    hygiene_bar = f'<div class="hygiene-bar"><strong>首步数据核查（同题转载归并）：</strong>{_esc(hygiene_text)}</div>' if hygiene_text else ""

    # L3 Forensics Card: Topic Clusters + Media Tiers + Propagation Ranking
    topic_chips = "".join(
        f'<span class="badge" style="margin:0 6px 6px 0;">{_esc(c["topic"])} ({c["unique_count"]}篇/含转载{c["total_mentions"]})</span>'
        for c in (forensics.get("topic_clusters") or [])
    )
    prop_trs = "".join(
        f'<tr><td><strong>{_esc(p["title"])}</strong></td>'
        f'<td><span class="badge">{_esc(p["topic"])}</span></td>'
        f'<td>{_esc(p["media_tier"])}</td>'
        f'<td><strong>{p["reprint_count"]}</strong></td>'
        f'<td><code>{_esc(p["pub_time"])}</code></td></tr>'
        for p in (forensics.get("propagation_ranking") or [])[:10]
    ) or '<tr><td colspan="5" style="color:#64748b;">暂无传播排行样本。</td></tr>'
    l3_html = (
        '<div class="card">'
        f'<div class="panel-title">情报主题聚类、媒体权威分层与传播排行（时间密度：{_esc(td.get("status", "-"))}）</div>'
        f'<div style="margin-bottom:10px;">{topic_chips}</div>'
        '<table><thead><tr><th>标题</th><th>主题归类</th><th>媒体层级</th><th>转载数</th><th>日期</th></tr></thead>'
        f'<tbody>{prop_trs}</tbody></table></div>'
    )

    # L4 Cross-MCP Consistency Card — STRICTLY omitted when deep_on=False
    l4_html = ""
    if deep_on:
        cc = forensics.get("consistency_check") or {}
        chk_trs = "".join(
            f'<tr><td><strong>{_esc(c["dimension"])}</strong></td>'
            f'<td>{_esc(c["media_signal"])}</td>'
            f'<td>{_esc(c["cross_mcp_fact"])}</td>'
            f'<td><span class="badge">{_esc(c["status"])}</span></td></tr>'
            for c in (cc.get("checks") or [])
        )
        if chk_trs:
            l4_body = f'<table><thead><tr><th>核验维度</th><th>媒体侧信号</th><th>经营与风控对照事实</th><th>判定</th></tr></thead><tbody>{chk_trs}</tbody></table>'
        else:
            l4_body = '<p style="margin:0;color:var(--muted);font-size:12.5px;">当前为纯关键词/主题模式或经营与风控维度暂未返回企业对照记录。</p>'
        l4_html = (
            '<div class="card">'
            f'<div class="panel-title">经营与司法记录对照：{_esc(cc.get("verdict", "待对照"))}</div>'
            f'{l4_body}</div>'
        )

    feed_rows = "".join(
        f'<tr data-feed="{_esc(f["feed"])}">'
        f'<td><span class="badge">{_esc(f["feed"])}</span></td>'
        f'<td><strong>{_esc(f["title"])}</strong></td>'
        f'<td>{_esc(f["source"])}</td><td><code>{_esc(f["pub_time"])}</code></td>'
        f'<td>{_esc(f["sentiment"])}</td><td>{_esc(f["snippet"])}</td></tr>'
        for f in model.get("all_feeds") or []
    ) or '<tr><td colspan="6" style="color:#64748b;">当前未返回多源资讯明细记录。</td></tr>'

    html_doc = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{_esc(model.get('subject_name'))} · 多源资讯监测与共现追踪流</title>
<style>
:root{{--bg:#f4f7fb;--card:#fff;--ink:#0f172a;--muted:#475569;--navy:#0b3768;--accent:#0284c7;--border:#dbe3ef;--amber-bg:#fef3c7;--amber-fg:#92400e;--badge:#e8f1fa;--badge-fg:#0b3768;--ok-bg:#ecfdf5;--ok-fg:#065f46;}}
body.theme-dark{{--bg:#0b1220;--card:#111a2e;--ink:#e2e8f0;--muted:#94a3b8;--navy:#1e3a5f;--accent:#38bdf8;--border:#24324d;--amber-bg:#3b2d12;--amber-fg:#fcd34d;--badge:#1b2c48;--badge-fg:#93c5fd;--ok-bg:#0d2f24;--ok-fg:#6ee7b7;}}
*{{box-sizing:border-box;}}body{{margin:0;background:var(--bg);color:var(--ink);font-family:-apple-system,BlinkMacSystemFont,'PingFang SC','Microsoft YaHei',sans-serif;line-height:1.55;}}
.topbar{{background:var(--navy);color:#fff;padding:18px 28px;display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:12px;}}
.topbar h1{{margin:0;font-size:20px;}}.topbar .sub{{font-size:12px;opacity:.85;margin-top:4px;}}
.actions{{display:flex;gap:8px;}}.btn{{border:1px solid rgba(255,255,255,.3);background:rgba(255,255,255,.12);color:#fff;padding:6px 12px;border-radius:6px;cursor:pointer;font-size:12px;}}
.wrap{{max-width:1280px;margin:0 auto;padding:20px;display:flex;flex-direction:column;gap:16px;}}
.notice{{background:var(--amber-bg);color:var(--amber-fg);border-left:4px solid #d97706;padding:10px 14px;border-radius:8px;font-size:12.5px;}}
.hygiene-bar{{background:var(--ok-bg);color:var(--ok-fg);border-left:4px solid #10b981;padding:9px 14px;border-radius:8px;font-size:12.5px;}}
.kpi-grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:12px;}}
.kpi{{background:var(--card);border:1px solid var(--border);border-radius:10px;padding:14px;}}
.kl{{font-size:12px;color:var(--muted);}}.kv{{font-size:19px;font-weight:700;color:var(--navy);margin:4px 0;}}body.theme-dark .kv{{color:var(--accent);}}.kh{{font-size:11.5px;color:var(--muted);}}
.chart-grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(360px,1fr));gap:16px;}}
.chart-card,.card{{background:var(--card);border:1px solid var(--border);border-radius:10px;padding:15px;}}
.panel-title{{font-weight:700;color:var(--navy);font-size:14px;margin-bottom:10px;border-bottom:2px solid var(--border);padding-bottom:6px;}}
body.theme-dark .panel-title{{color:var(--accent);}}
.chart-canvas{{width:100%;height:280px;}}
.filter-bar{{display:flex;gap:10px;margin-bottom:10px;}}.filter-bar input,.filter-bar select{{padding:6px 10px;border:1px solid var(--border);border-radius:6px;background:var(--card);color:var(--ink);font-size:13px;}}
table{{width:100%;border-collapse:collapse;font-size:13px;}}th{{background:var(--navy);color:#fff;text-align:left;padding:8px 10px;}}td{{padding:8px 10px;border-bottom:1px solid var(--border);vertical-align:top;}}
.badge{{display:inline-block;padding:2px 8px;border-radius:999px;background:var(--badge);color:var(--badge-fg);font-size:11.5px;white-space:nowrap;}}
@media print{{.actions,.filter-bar{{display:none !important;}}}}
</style>
</head>
<body>
<div class="topbar">
  <div>
    <h1>{_esc(model.get('subject_name'))} · 多源资讯监测与共现追踪看板</h1>
    <div class="sub">生成时间：{_esc(model.get('generated_at'))} | 跨产品条目独立口径，严禁直接合并计数 | 离线自包含</div>
  </div>
  <div class="actions">
    <button class="btn" onclick="document.body.classList.toggle('theme-dark')">深浅切换</button>
    <button class="btn" onclick="window.print()">打印/导出 PDF</button>
  </div>
</div>
<div class="wrap">
  {disc_html}
  {hygiene_bar}
  <div class="kpi-grid">{kpi_html}</div>
  {charts_html}
  {l3_html}
  {l4_html}
  <div class="card">
    <div class="panel-title">分来源实时资讯流（企业资讯 / 全文检索 / 主题跟踪）</div>
    <div class="filter-bar">
      <input id="fQ" type="search" placeholder="筛选资讯标题或来源..." oninput="filterFeeds()">
      <select id="fFeed" onchange="filterFeeds()"><option value="">全部来源通道</option><option value="企业主体资讯">企业主体资讯</option><option value="全文/行业检索">全文/行业检索</option><option value="主题跟踪资讯">主题跟踪资讯</option></select>
    </div>
    <table><thead><tr><th>来源通道</th><th>资讯标题</th><th>媒体</th><th>发布时间</th><th>情感</th><th>内容简介</th></tr></thead><tbody id="feedBody">{feed_rows}</tbody></table>
  </div>
</div>
<script>{vendor_js}</script>
<script>
function filterFeeds(){{
  var q=(document.getElementById('fQ').value||'').trim().toLowerCase();
  var fd=document.getElementById('fFeed').value||'';
  document.querySelectorAll('#feedBody tr[data-feed]').forEach(function(tr){{
    var ok=(!q||tr.textContent.toLowerCase().indexOf(q)>=0)&&(!fd||tr.getAttribute('data-feed')===fd);
    tr.style.display=ok?'':'none';
  }});
}}
(function(){{
  if(typeof echarts==='undefined'||typeof handaasChartOption!=='function')return;
  var charts=[];
  document.querySelectorAll('.chart-frame').forEach(function(frame){{
    var c=frame.querySelector('.chart-canvas');if(!c)return;
    try{{
      var opt=handaasChartOption(JSON.parse(c.getAttribute('data-spec')||'null'));
      if(!opt)return;
      var ch=echarts.init(c);ch.setOption(opt);
      frame.setAttribute('data-chart-state','ready');
      charts.push(ch);
    }}catch(e){{}}
  }});
  if(charts.length){{
    window.addEventListener('resize',function(){{charts.forEach(function(ch){{try{{ch.resize();}}catch(e){{}}}});}});
  }}
}})();
</script>
</body>
</html>"""
    if 'class="chart-canvas"' in html_doc:
        return embed_static_charts(html_doc, vendor_path)
    return html_doc


def write_info_feed_html(payload: Mapping[str, Any], output_path: str | pathlib.Path) -> pathlib.Path:
    out = pathlib.Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render_info_feed_html(payload), encoding="utf-8")
    return out
