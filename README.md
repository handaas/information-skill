# 行业多源资讯动态、赛道追踪与同行对标（information-skill）

基于公开企业新闻、行业资讯、专题动态及企业经营/融资/司法公开数据的多源情报工具，支持三大高频场景：
1. **单企业多源资讯监测（`enterprise`）**：多页采集 + 通稿折叠 + 媒体权威 T1–T4 分级 + 商业议题聚类 + 经营动向/融资/司法风险双轨交叉核对，输出机构级可编辑 Word 专报与 `data.json`；
2. **细分赛道舆情全景追踪（`--mode track`）**：无需指定单一企业，逐自然月切片还原赛道热度曲线，叠加关联专题、主题聚类、标题情绪、头部信源、活跃玩家与生态共现，输出 Word 专报 + 5 工作表 Excel 台账 + `data.json`；
3. **多企业横向对标（`--compare`）**：2–6 家同行全量舆情声量、12 个月走势、经营动向、融资历程、共同关联生态及司法风险 12 个月双轨分层（当前存续 vs 历史已结），输出 Word 对标专报与 `data.json`。

## 一句话安装

### 给智能体的一句话安装指引（旷湖 SKILL 平台）

将下方整段复制给你的 AI 智能体，仅替换最后一行的 Token 即可完成安装、配置并按需正式执行真实查询：

```text
请帮我安装并配置 information-skill：
1. 阅读并遵循本 Skill 的 SKILL.md 与 README.md，仓库地址按网络环境二选一：
   国外环境：https://github.com/handaas/information-skill
   国内环境：https://gitee.com/handaas/information-skill
   按当前环境规范安装到实际包含 SKILL.md 的目录；保留已有配置，不默认全局注册。
2. 使用旷湖 SKILL 平台在线 MCP：配置 INFORMATION_MCP_URL（默认地址 https://mcp.handaas.com/information/information_bigdata，平台返回地址优先）；不部署本地 MCP，不索要 INTEGRATOR_ID / SECRET_ID / SECRET_KEY。
3. 将下方提供的完整 INFORMATION_MCP_TOKEN 仅作为本 Skill 专属环境变量 INFORMATION_MCP_TOKEN 注入运行 Python 的进程，不要配置或复用其他共享或跨 Skill 令牌变量；环境变量必须真正到达该进程，原样保留逗号等字符，不拆分、不解码、不放进 URL、不手动加 Bearer，不写入仓库、README、SKILL.md、示例配置、报告或终端历史，也不回显 Token 或原始鉴权错误。
4. 按本指引正式执行真实查询：使用 collect_data.py --build 按业务场景生成 Word 专报（.docx）、Excel 台账（.xlsx）、结构化 data.json，并通过 verify_gate.py 完成交付质量验收。安装依赖后在 Skill 目录运行 scripts/install_charts.py 校验离线 ECharts（隔离网络可用 --from-dir 指定本地资源目录），生成离线图表需要 Node.js，Word 高清图谱嵌入需本机可用 Chromium / Chrome / Edge。
5. 仅返回脱敏结果：安装目录、服务连接与工具元数据状态、真实查询数据范围与交付文件路径；缺少地址或 Token 时明确指出缺失项。

INFORMATION_MCP_TOKEN：<在此粘贴本人在旷湖 SKILL 平台获取的 information-skill 专属完整 Token>
```

### 命令行手动安装与环境变量配置

```bash
python3 -m pip install -r information-skill/requirements.txt
python3 information-skill/scripts/install_charts.py

# （可选）配置远程在线 MCP 服务地址与专属令牌；未配置时自动连接本地 handaas-mcp-server
export INFORMATION_MCP_URL="https://mcp.handaas.com/information/information_bigdata"
export INFORMATION_MCP_TOKEN="<你的专属令牌>"
```

独立检出时从 Skill 根目录运行同一组命令，路径去掉前面的 `information-skill/` 前缀即可。隔离网络可用 `python3 scripts/install_charts.py --from-dir <本地图表资源目录>` 校验并安装 ECharts 及许可证；图表生成和成品查看均支持离线。

> **令牌安全提示**：专属 `INFORMATION_MCP_TOKEN` 由你妥善保管，仅通过受控环境变量或客户端密钥设置注入，**切勿提交到 Git 代码仓库、写入 URL、日志或对话记录中**；如发生泄露请立即轮换。

## 运行环境与接入说明

- **运行依赖**：Python 3.10+（核心依赖见 [requirements.txt](requirements.txt)）；Node.js（推荐当前 LTS，用于本地 ECharts 静态 SVG 预渲染及 HTML 内联脚本校验；查看已生成成品无需 Node.js）；Word 专报依赖 `python-docx` 与 `Pillow`（本地生成 A4 场景封面插图），2x 高清图表通过 Playwright Chromium 或本机 Chrome / Edge 确定性软件渲染；若尚未安装浏览器，可执行 `python3 -m playwright install chromium`。
- **远程在线接入（推荐）**：在运行 Python 的进程中注入 `INFORMATION_MCP_URL` 与 `INFORMATION_MCP_TOKEN`；客户端直接读取进程环境变量，不从 Skill 目录配置文件读取密钥。接入后可运行 `python3 scripts/validate_config.py --allow-placeholders` 与 `python3 scripts/mcp_client.py ping` 核验连通与工具元数据。
- **本地 STDIO 联调（可选）**：未配置远程 URL 时，通过 `scripts/mcp_server_wrapper.py` 自动拉起相邻仓库 `handaas-mcp-server` 下的专属服务；网关凭据保留在服务端 `.env` 中（可用 `HANDAAS_MCP_SERVER_ROOT` 与 `HANDAAS_UNIFIED_ENV` 指定路径），本 Skill 不读取、不复制、不打印密钥。
- **查询边界与质量口径**：传入 `--dry-run` 仅使用离线样例验证链路、不消耗接口额度；省略 `--dry-run` 且连接配置就绪时将发起真实业务查询。所有示例命令中的 `output/` 路径均为本机输出目录，不包含在远端 Git 仓库中；`data.json` 在 `data_source.quality_report` 中分列章节覆盖率（`section_coverage_pct`）、各范围明细覆盖（`detail_coverage`）与字段完整率（`field_completeness`），并在 `data_source.call_usage` 记录调用统计与 `BILLING_UNKNOWN` 保护状态；分页与断点环境变量支持 `HANDAAS_TAIL_PAGES`（0–10，调整满足条件时的尾页补采上限）、`HANDAAS_STRATIFIED_PAGES=1`（超百页大样本场景按位置分段抽样）、`HANDAAS_CHECKPOINT_BATCH`（同自然日同条件复用已校验分页断点，存放在本机 `output/.page-checkpoints/`）。
- **Word 跨平台版式与零截断门禁**：Word 专报采用场景化 A4 全出血封面、跨平台无衬线字体回退链（`微软雅黑` → `PingFang SC` / `Noto Sans CJK SC`，避免 macOS/Linux 字体变形）与分句完整性保护；每次构建由 `scripts/verify_gate.py` 自动核验文件组合、图文一致、括号闭合、无截断残尾与零内部工程术语泄露。

## 快速上手

### 1. 环境检查与离线样例验通（不消耗接口额度）

```bash
python3 information-skill/scripts/validate_config.py --allow-placeholders

# 单企业样例（Word + data.json）
python3 information-skill/scripts/collect_data.py \
  --enterprise "示例科技有限公司" --dry-run \
  --output-dir information-skill/output/dry_demo --build

# 赛道追踪样例（Word + Excel + data.json）
python3 information-skill/scripts/collect_data.py \
  --mode track --enterprise "人形机器人" --pub-start 2026-06-01 --pub-end 2026-12-08 --dry-run \
  --output-dir information-skill/output/dry_track --build

# 多企业对标样例（Word + data.json）
python3 information-skill/scripts/collect_data.py \
  --compare "示例电池甲股份有限公司,示例电池乙股份有限公司,示例电池丙股份有限公司" --dry-run \
  --output-dir information-skill/output/dry_compare --build
```

### 2. 真实数据采集与交付物编译

```bash
# 1) 单企业多源监测（Word + data.json）
python3 information-skill/scripts/collect_data.py \
  --enterprise "宁德时代新能源科技股份有限公司" \
  --max-pages 6 \
  --output-dir information-skill/output/info_catl \
  --build

# 2) 细分赛道舆情全景追踪（Word + Excel + data.json）
python3 information-skill/scripts/collect_data.py \
  --mode track --enterprise "人形机器人" \
  --pub-start 2026-06-01 --pub-end 2026-12-08 --max-pages 6 \
  --output-dir information-skill/output/info_track_humanoid_robot \
  --build

# 3) 多企业舆情、经营与司法风控双轨对标（Word + data.json）
python3 information-skill/scripts/collect_data.py \
  --compare "宁德时代新能源科技股份有限公司,惠州亿纬锂能股份有限公司,比亚迪股份有限公司" \
  --output-dir information-skill/output/info_compare_battery \
  --build

# 基于已有 data.json 重编译与复核交付质量
python3 information-skill/scripts/build_deliverables.py \
  --input information-skill/output/info_catl/data.json \
  --output-dir information-skill/output/info_catl
python3 information-skill/scripts/verify_gate.py information-skill/output/info_catl
```

赛道追踪默认在原筛选窗口获取最多 6 页，每页 20 条。复采人形机器人时保留关键词和日期，使用 `--max-pages 10 --page-size 50` 可在同一窗口取足查询披露的 500 条。各自然月的热度继续单独统计，同一时间窗口共用原查询。

如果原窗口达到 500 条且跨多个自然月，可加 `--track-monthly-samples`。原窗口先查 1 页，剩余明细页预算分配到最近最多 12 个自然月。预算不足以逐月分配时，优先均匀覆盖这段时间的起止与中间月份，只有 1 页余额时选最新月。未分配明细的月份继续通过单页查询统计热度。

关联专题默认每专题最多 3 页。加 `--related-topic-pages 10 --page-size 50` 可在原窗口取得最多 500 条可见记录。再加 `--related-topic-monthly-samples` 时，原窗口达到 500 条后，从该专题的 10 页预算中扣除首页，将余下页数分配到选定月份。各月按原窗口截断起止日期，逐条核对发布日期，并在合并时按标题去重。达到上限的专题或月份只保留披露量，实际总量和覆盖率为空。

原窗口和入选月份分别记录日期、页数、返回条数与停止原因。达到单次查询上限的窗口标明披露量下限，未知总量保留为空。Excel 的「赛道资讯样本明细」保留去重后的已取得报道。

对标时可用 `--compare-news-pages '惠州亿纬锂能股份有限公司=65'` 为对标列表中的该企业设定资讯明细页数上限，取值 1 至 200。其他对标企业按普通页数预算采集。页间总量变动或计费待确认时，保留已取得的明细并停止该组翻页。

## 分场景交付物清单

全场景严格零 `.html` / `.md` / `.pdf` 冗余文件；每份 Word 专报均采用独立 A4 报告封面（首页隐藏页眉页脚，采用场景插图）、中文字体使用微软雅黑，语言设为 `zh-CN`、顶部「数据洞察」、2x 高清嵌入式图表及文末两个附录（`附录一：口径与边界` + `附录二：指标口径与专业术语注释`），并通过 `verify_gate.py` 内置交付质量校验：

| 场景模式 | 产出文件 | 核心用途 |
| --- | --- | --- |
| **单企业监测（`enterprise`）** | `企业多源资讯监测专报_<主体>.docx`、`data.json` | 含 2x 高清图表、顶部「数据洞察」、多源通道/议题/权威分层、重点信号、经营与双轨风控交叉核对及追踪建议的Word 专报 + 结构化数据包 |
| **多企业对标（`compare`）** | `多企业舆情与风控对标专报_<主体>.docx`、`data.json` | 同行声量/走势/经营/风险双轨对比 Word 专报（含 4 张高清图）+ 结构化数据包 |
| **赛道全景追踪（`track`）** | `赛道舆情与产业动态专报_<赛道>.docx`、`赛道舆情与动态台账_<赛道>.xlsx`、`data.json` | 逐月热度与玩家共现 Word 专报（含 4 张高清图）+ 5 工作表 Excel 追踪台账 + 结构化数据包 |

### 快速查看示例交付物

全部业务场景示例成品已整理在 [examples/README.md](examples/README.md)，点击下方链接可直接快速查看：

| 示例场景 | 模式 | 快速查看 |
| --- | --- | --- |
| 宁德时代新能源科技股份有限公司 资讯大数据报告 | `enterprise` | [Word](examples/info_catl/企业多源资讯监测专报_宁德时代新能源科技股份有限公司.docx) · [JSON](examples/info_catl/data.json) · [说明](examples/info_catl/README.md) |
| 宁德时代 vs 亿纬锂能 vs 比亚迪 舆情、经营动向与司法风险横向对标分析 | `compare` | [Word](examples/info_compare_battery/多企业舆情与司法记录对标专报_宁德时代_vs_亿纬锂能_vs_比亚迪.docx) · [JSON](examples/info_compare_battery/data.json) · [说明](examples/info_compare_battery/README.md) |
| 人形机器人 赛道舆情与产业动态全景分析 | `track` | [Word](examples/info_track_humanoid_robot/行业报道与产业动态报告_人形机器人.docx) · [Excel](examples/info_track_humanoid_robot/赛道舆情与动态台账_人形机器人.xlsx) · [JSON](examples/info_track_humanoid_robot/data.json) · [说明](examples/info_track_humanoid_robot/README.md) |

## 目录结构与延伸阅读

```text
information-skill/
├── README.md                      # 安装、配置与使用指南
├── PRODUCT_README.md              # 面向业务用户的产品介绍与场景说明
├── SKILL.md                       # 智能体使用契约、场景路由与写作规范
├── requirements.txt               # 本 Skill 独立运行依赖
├── agents/openai.yaml             # 智能体元数据定义
├── assets/config.example.json     # 脱敏示例配置
├── examples/                      # 业务场景示例交付物与说明（见 examples/README.md）
├── references/
│   ├── deliverable-spec.md        # 交付物规范与数据口径
│   └── mcp-tools-reference.md     # MCP 工具参考 — information-mcp-server
└── scripts/
    ├── collect_data.py            # 数据采集、清洗、建模与 data.json 生成
    ├── build_deliverables.py      # 按场景清单离线编译交付物
    ├── verify_gate.py             # 交付物结构、图文、零截断与防泄露门禁
    ├── install_charts.py          # 离线 ECharts 校验与安装
    ├── mcp_client.py              # 专属单域 MCP 客户端
    ├── validate_config.py         # 环境与配置自检
    └── mcp_server_wrapper.py      # 本地 STDIO 服务安全启动器
```

- [使用流程、意图路由与执行契约（SKILL.md）](SKILL.md)
- [产品介绍与业务场景说明（PRODUCT_README.md）](PRODUCT_README.md)
- [业务场景示例交付物总览（examples/README.md）](examples/README.md)
- [`information-skill` 交付物规范与数据口径](references/deliverable-spec.md)
- [MCP 工具参考 — information-mcp-server](references/mcp-tools-reference.md)
