---
name: information-skill
description: >-
  基于公开企业新闻、官网动态与行业资讯数据的多源资讯监测工具，支持分通道通稿去重折叠、媒体权威分级、商业主题聚类、高频共现企业识别，以及与企业经营融资、司法风控记录的交叉核对。
  输出交互式 HTML 资讯看板（支持 A4 打印与 PDF 导出）、多工作表 Excel 资讯台账、Markdown 晨报摘要与结构化 data.json。
  触发词：行业资讯、新闻动态、情报晨报、竞品动态监控、媒体报道、舆论监测、共现监测。
---

# 行业多源资讯动态与共现监测（information-skill）

基于公开企业新闻、官网动态及行业专题资讯，提供通稿去重、媒体权威分层、热点主题聚类与经营风控交叉核对，服务竞品追踪与大客户日常动态监测。

## 1. 适用业务场景

- **竞品与重点客户日常监测**：按时间范围与情感倾向筛选企业新闻与官网动态，自动折叠跨平台一稿多发通稿并保留真实传播转载量。
- **主题聚类与生态共现分析**：按新品、扩产、合作、融资、出海等主题聚合动态，统计 T1–T4 媒体权威层级分布与高频共现伙伴/竞品企业。
- **公关信息与经营风控交叉核对**：按需对照企业经营融资及司法风控公开记录，核验报道动向与实际经营风险状态的一致性。

## 2. 支持的查询模式与命令参数示例

```bash
# 按企业追踪多源资讯、传播排行与经营风控交叉核对
python3 <SKILL_DIR>/scripts/collect_data.py \
  --enterprise "<企业全称>" \
  --max-pages 1 \
  --output-dir <输出目录> \
  --build

# 指定日期范围与情感过滤，并同步导出 PDF
python3 <SKILL_DIR>/scripts/collect_data.py \
  --enterprise "<企业全称>" \
  --pub-start 2025-01-01 \
  --pub-end 2025-12-31 \
  --sentiment negative \
  --max-pages 3 \
  --output-dir <输出目录> \
  --build --pdf

# 可选参数：
#   --view <视角>       切换资讯监测视角
#   --no-deep-probe    关闭经营动向与司法风控交叉核对（输出自动省略对应章节与工作表）
#   --probe-top N      控制交叉核对上限（默认 10）

# 离线样例验证（不消耗接口额度）
python3 <SKILL_DIR>/scripts/collect_data.py \
  --enterprise "示例科技有限公司" \
  --dry-run \
  --output-dir <输出目录> \
  --build
```

已有 `data.json` 时可单独编译与复检：

```bash
python3 <SKILL_DIR>/scripts/build_deliverables.py --input <输出目录>/data.json --output-dir <输出目录> [--pdf]
python3 <SKILL_DIR>/scripts/verify_gate.py --dir <输出目录>
```

## 3. 交付物清单及用途

| 文件名 | 用途 |
| --- | --- |
| `多源资讯监测与共现看板_<主体>.html` | 离线交互式 HTML 看板，展示主题聚类、媒体权威分级、传播排行与交叉核对，支持 A4 打印 |
| `多源资讯与共现台账_<主体>.xlsx` | 3–4 工作表 Excel 台账（含 `情报摘要总览`、`企业动态与传播排行`、`行业与专题资讯`、`经营与风险交叉核对`（启用时）） |
| `行业情报晨报_<主体>.md` / `多源情报与舆论晨报_<主体>.md` | 适合每日/每周群聊分发的 Markdown 晨报摘要 |
| `data.json` | 清洗后的结构化资讯数据与 `quality_report` |
| `多源资讯监测与共现看板_<主体>.pdf` | 传入 `--pdf` 时导出的 A4 PDF |

## 4. 数据口径与边界

- **情感与传播口径**：情感倾向采用舆情模型标注标签，月度条数在样本量较小时波动较大，解读时需结合具体事件原文与转载去重情况。
- **时效与核实边界**：资讯按发布时间倒序展示，重大商业合作或投融资进展建议溯源企业官方公告确认。
- **空值约定**：`-` 表示未披露，`0` 表示确认为零。

## 5. 运行依赖与配置说明

- **运行环境**：Python 3.10+、Node.js（预渲染离线 SVG 图表）；导出 PDF 需 Chromium 或 Playwright。执行 `pip install -r information-skill/requirements.txt` 安装依赖。
- **服务配置**：远程模式配置专属环境变量 `INFORMATION_MCP_URL` 与 `INFORMATION_MCP_TOKEN`；未配置时自动连接本地 `handaas-mcp-server/information-mcp-server/server/mcp_server.py`。
- **凭证安全**：令牌仅通过受控环境变量或客户端密钥设置注入，切勿提交到 Git 仓库、写入 URL 或打印到日志中。

详见 [交付物规范](references/deliverable-spec.md) 与 [接口参考](references/mcp-tools-reference.md)。
