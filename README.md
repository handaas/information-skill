# 行业多源资讯动态与共现监测（information-skill）

基于公开企业新闻、官网动态与行业资讯数据的多源监测工具，支持通稿去重折叠、媒体权威分层、主题聚类与经营风控交叉核对，输出交互式 HTML 看板、多工作表 Excel 资讯台账、Markdown 晨报与结构化 `data.json`。

## 一句话安装

```bash
pip install -r information-skill/requirements.txt
# （可选）配置远程服务专属环境变量；未配置时自动连接本地 handaas-mcp-server
export INFORMATION_MCP_URL="https://mcp.handaas.com/information/information_bigdata"
export INFORMATION_MCP_TOKEN="<你的专属令牌>"
```

> **令牌安全提示**：专属 `INFORMATION_MCP_TOKEN` 由你妥善保管，仅通过受控环境变量或客户端密钥设置注入，**切勿提交到 Git 代码仓库、写入 URL、日志或对话记录中**；如发生泄露请立即轮换。

## 快速上手

### 1. 环境检查与离线样例验通（不消耗接口额度）

`--dry-run` 仅使用内置示例数据验证脚本与输出流程，不调用真实数据接口：

```bash
python3 information-skill/scripts/validate_config.py --allow-placeholders
python3 information-skill/scripts/collect_data.py \
  --enterprise "示例科技有限公司" \
  --dry-run \
  --output-dir information-skill/output/dry_demo \
  --build
```

### 2. 真实企业资讯监测（含可选 PDF）

```bash
python3 information-skill/scripts/collect_data.py \
  --enterprise "<企业全称>" \
  --max-pages 1 \
  --output-dir information-skill/output/case1 \
  --build --pdf

# 基于已有 data.json 重编译与质量复检
python3 information-skill/scripts/build_deliverables.py \
  --input information-skill/output/case1/data.json \
  --output-dir information-skill/output/case1 \
  --pdf

python3 information-skill/scripts/verify_gate.py --dir information-skill/output/case1
```

## 交付物清单

| 文件 | 用途 |
| --- | --- |
| `多源资讯监测与共现看板_<主体>.html` | 离线交互式资讯看板（内嵌 SVG 图表，支持 A4 打印） |
| `多源资讯与共现台账_<主体>.xlsx` | 3–4 工作表 Excel 台账（总览、企业动态与传播排行、行业专题资讯、经营与风险交叉核对） |
| `行业情报晨报_<主体>.md` / `多源情报与舆论晨报_<主体>.md` | 适合群聊分发的 Markdown 晨报摘要 |
| `data.json` | 清洗后的结构化资讯数据与 `quality_report` |
| `多源资讯监测与共现看板_<主体>.pdf` | 传入 `--pdf` 时导出的 A4 PDF |
