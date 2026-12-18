#!/usr/bin/env python3
"""Cross-MCP intelligence consistency verification probe for information-skill.

Probes target enterprise via:
  - information-mcp-server (`information_financing_info`, `information_company_trends`)
  - information-mcp-server (`enterprise_risk_insight_score`, `information_litigation_risk_profile`)
to cross-verify media intelligence signals against operation events and risk exposure.
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import os
import threading
import time
import pathlib
import sys
from typing import Any, Dict, List, Mapping, Optional, Sequence

from mcp_server_wrapper import local_stdio_env


# 单 MCP 闭环配置：生产环境严格仅连接当前 Skill 专属 MCP 服务（information-mcp-server）；
# 仅在研发测试阶段显式设置 HANDAAS_ALLOW_EXPERIMENTAL_CROSS_MCP=1 时才允许跨源实验探查。
OWN_ENV_PREFIX = 'INFORMATION'
OWN_SERVER_DIR = 'information-mcp-server'
SINGLE_MCP_ONLY = True
OWN_ALLOWED_TOOLS = frozenset(['information_company_news', 'information_company_trends', 'information_enterprise_search', 'information_financing_info', 'information_industry_news', 'information_litigation_risk_profile', 'information_monitor', 'information_search', 'information_topic'])
PRUNED_TOOLS = frozenset(['enterprise_risk_insight_score'])


def _allow_experimental_cross_mcp() -> bool:
    return os.environ.get("HANDAAS_ALLOW_EXPERIMENTAL_CROSS_MCP", "").strip().lower() in ("1", "true", "yes")


def _is_placeholder(value: str) -> bool:
    t = (value or "").strip().lower()
    return not t or "your_" in t or "example" in t or t in {"todo", "xxx"}


def _find_repo_root() -> Optional[pathlib.Path]:
    env_root = os.environ.get("HANDAAS_MCP_SERVER_ROOT", "").strip()
    if env_root:
        p = pathlib.Path(env_root).expanduser()
        if p.exists():
            return p
    here = pathlib.Path(__file__).resolve()
    for parent in here.parents:
        cand = parent / "handaas-mcp-server"
        if cand.is_dir():
            return cand
    return None


def _get_own_connection() -> Optional[Dict[str, str]]:
    url = os.environ.get(f"{OWN_ENV_PREFIX}_MCP_URL", "").strip() or os.environ.get("HANDAAS_MCP_URL", "").strip()
    if url and not _is_placeholder(url):
        tok = os.environ.get(f"{OWN_ENV_PREFIX}_MCP_TOKEN", "").strip()
        return {"mode": "remote", "url": url, "token": tok}
    repo_root = _find_repo_root()
    if repo_root:
        spath = repo_root / OWN_SERVER_DIR / "server" / "mcp_server.py"
        if spath.is_file():
            return {"mode": "local", "server_path": str(spath)}
    return None


def _get_experimental_connection(domain: str) -> Optional[Dict[str, str]]:
    if not _allow_experimental_cross_mcp():
        return None
    raw_map = os.environ.get("HANDAAS_EXPERIMENTAL_CROSS_SERVERS", "").strip()
    if not raw_map:
        return None
    try:
        mapping = json.loads(raw_map)
    except Exception:
        return None
    cfg = mapping.get(domain) if isinstance(mapping, dict) else None
    if isinstance(cfg, dict):
        url = str(cfg.get("url") or "").strip()
        if url and not _is_placeholder(url):
            return {"mode": "remote", "url": url, "token": str(cfg.get("token") or "").strip()}
        sdir = str(cfg.get("server_dir") or "").strip()
        repo_root = _find_repo_root()
        if sdir and repo_root:
            spath = repo_root / sdir / "server" / "mcp_server.py"
            if spath.is_file():
                return {"mode": "local", "server_path": str(spath)}
    return None


def _get_connection(domain: str = "own") -> Optional[Dict[str, str]]:
    if domain in ("", "own", OWN_SERVER_DIR):
        return _get_own_connection()
    return _get_experimental_connection(domain)


def _resolve_wrapper_path() -> pathlib.Path:
    return pathlib.Path(__file__).resolve().parent / "mcp_server_wrapper.py"

def _sys_exec() -> str:
    py = os.environ.get("HANDAAS_MCP_PYTHON", "").strip()
    if py:
        return py
    repo_root = _find_repo_root()
    if repo_root:
        venv_py = repo_root / "mcp_env" / "bin" / "python"
        if venv_py.is_file():
            return str(venv_py)
    return sys.executable or "python3"


def _plain(obj: Any) -> Any:
    if hasattr(obj, "model_dump"):
        return _plain(obj.model_dump())
    if isinstance(obj, dict):
        return {k: _plain(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_plain(v) for v in obj]
    return obj


def _extract_result(res: Any) -> Any:
    raw = _plain(res)
    if isinstance(raw, dict):
        sc = raw.get("structuredContent")
        if sc is not None:
            return sc
        for blk in raw.get("content") or []:
            if isinstance(blk, dict) and isinstance(blk.get("text"), str):
                txt = blk["text"].strip()
                try:
                    return json.loads(txt)
                except Exception:
                    return {"text": txt}
    return raw


def _as_result(raw: Any) -> Any:
    if isinstance(raw, dict) and isinstance(raw.get("result"), (dict, list)):
        return raw["result"]
    return raw


def _is_err(res: Any) -> bool:
    return isinstance(res, dict) and "_error" in res


def _text(v: Any, limit: int = 0) -> str:
    if v in (None, "", [], {}):
        return ""
    s = " ".join(str(v).split())
    return s[:limit] if limit and len(s) > limit else s


def _int_val(v: Any) -> Optional[int]:
    if v in (None, "", "-", "—", []) or isinstance(v, bool):
        return None
    try:
        return int(float(str(v).replace(",", "").strip()))
    except (ValueError, TypeError):
        return None


def _pick_int(d: Mapping[str, Any], *keys: str) -> int:
    for k in keys:
        if k in d and d[k] not in (None, ""):
            iv = _int_val(d[k])
            if iv is not None:
                return iv
    return 0


def _first_list(raw: Any) -> List[Dict[str, Any]]:
    obj = _as_result(raw)
    if isinstance(obj, list):
        return [x for x in obj if isinstance(x, dict)]
    if isinstance(obj, Mapping):
        for k in ("fpFinancingList", "resultList", "items", "list", "rows", "records", "data", "financingList", "trendList"):
            v = obj.get(k)
            if isinstance(v, list):
                return [x for x in v if isinstance(x, dict)]
    return []


DEFAULT_PRODUCT_QPS = 5.0

_TOOL_PRODUCT_IDS: Dict[str, tuple[str, ...]] = {
    "information_company_trends": ("67f3af2fac893a1d33dadebe",),
    "information_financing_info": ("66a0f56efc5601eba12cc2e3",),
    "information_litigation_risk_profile": ("66bb1aa834d3cd3e43928163",),
}


def _resolve_product_qps(default: float = DEFAULT_PRODUCT_QPS) -> float:
    raw = os.environ.get("HANDAAS_PRODUCT_QPS")
    if raw is None or not str(raw).strip():
        return default
    try:
        val = float(str(raw).strip())
    except ValueError:
        return default
    if val != val or val == float("inf") or val == float("-inf"):
        return default
    return val


def _product_keys_for_tool(tool: str) -> tuple[str, ...]:
    return _TOOL_PRODUCT_IDS.get(tool) or (tool,)


class _AsyncProductRateLimiter:
    """相同 product_id 的异步频率限制器（默认 5 QPS，不同商品互不阻塞）。"""

    def __init__(self, qps: Optional[float] = None) -> None:
        self._fixed_qps = qps
        self._lock = threading.Lock()
        self._next_allowed: Dict[str, float] = {}

    def _qps(self) -> float:
        return _resolve_product_qps() if self._fixed_qps is None else self._fixed_qps

    def _reserve_wait(self, product_ids: Sequence[str]) -> float:
        qps = self._qps()
        keys = tuple(dict.fromkeys(pid for pid in product_ids if pid))
        if qps <= 0 or not keys:
            return 0.0
        interval = 1.0 / qps
        with self._lock:
            now = time.monotonic()
            if len(self._next_allowed) > 1024:
                self._next_allowed = {k: v for k, v in self._next_allowed.items() if v > now}
            scheduled = max([now, *(self._next_allowed.get(k, now) for k in keys)])
            next_slot = scheduled + interval
            for k in keys:
                self._next_allowed[k] = next_slot
            return max(0.0, scheduled - now)

    async def acquire(self, *product_ids: str) -> float:
        wait = self._reserve_wait(product_ids)
        if wait > 0:
            await asyncio.sleep(wait)
        return wait

    def reset(self, product_id: Optional[str] = None) -> None:
        with self._lock:
            if product_id is None:
                self._next_allowed.clear()
            else:
                self._next_allowed.pop(product_id, None)


_PRODUCT_RATE_LIMITER = _AsyncProductRateLimiter()


class _SiblingClient:
    """Scoped cross-MCP client for enterprise-operation + enterprise-risk."""

    def __init__(self, domains: Sequence[str]) -> None:
        self._domains = list(domains)
        self._sessions: Dict[str, Any] = {}
        self._domain_locks: Dict[str, asyncio.Lock] = {}
        self._tools: Dict[str, set[str]] = {}
        self._stack = contextlib.AsyncExitStack()

    async def __aenter__(self) -> "_SiblingClient":
        await self._stack.__aenter__()
        return self

    async def __aexit__(self, *exc: Any) -> None:
        try:
            await self._stack.__aexit__(*exc)
        except BaseException:
            pass
        self._sessions.clear()

    async def ensure(self, domain: str) -> Optional[Any]:
        if domain in self._sessions:
            return self._sessions[domain]
        lock = self._domain_locks.setdefault(domain, asyncio.Lock())
        async with lock:
            return await self._ensure_locked(domain)

    async def _ensure_locked(self, domain: str) -> Optional[Any]:
        if domain in self._sessions:
            return self._sessions[domain]
        conn = _get_connection(domain)
        if not conn:
            return None
        try:
            from mcp import ClientSession, StdioServerParameters
            if conn["mode"] == "remote":
                import httpx
                from mcp.client.streamable_http import streamable_http_client

                headers: Dict[str, str] = {}
                tok = conn.get("token", "")
                if tok and "token=" not in conn["url"]:
                    headers["Authorization"] = f"Bearer {tok}"
                hc = await self._stack.enter_async_context(
                    httpx.AsyncClient(headers=headers, timeout=httpx.Timeout(60, read=120), follow_redirects=True)
                )
                streams = await self._stack.enter_async_context(streamable_http_client(url=conn["url"], http_client=hc))
                r, w, *_ = streams
            else:
                from mcp.client.stdio import stdio_client

                spath = pathlib.Path(conn["server_path"])
                cwd = str(spath.resolve().parents[1])
                wp = _resolve_wrapper_path()
                wrapper_args = [str(wp), str(spath)]
                params = StdioServerParameters(command=_sys_exec(), args=wrapper_args, env=local_stdio_env(), cwd=cwd)
                streams = await self._stack.enter_async_context(stdio_client(params))
                r, w, *_ = streams
            session = await self._stack.enter_async_context(ClientSession(r, w))
            await session.initialize()
            tlist = _plain(await session.list_tools())
            self._tools[domain] = {str(t.get("name")) for t in (tlist.get("tools") or []) if isinstance(t, dict) and t.get("name")}
            self._sessions[domain] = session
            return session
        except Exception:
            return None

    async def call(self, domain: str, tool: str, args: Dict[str, Any], *, timeout: int = 45) -> Any:
        if tool in PRUNED_TOOLS:
            return {"_pruned": True, "_error": f"已剔除低价值冗余工具: {tool}"}
        if tool in OWN_ALLOWED_TOOLS:
            target_domain = "own"
        elif _allow_experimental_cross_mcp():
            target_domain = domain
        else:
            return {"_error": f"单MCP闭环模式已禁止运行时跨源调用: {tool}"}
        sess = await self.ensure(target_domain)
        if sess is None:
            return {"_error": f"{OWN_SERVER_DIR} MCP 不可用"}
        if self._tools.get(target_domain) and tool not in self._tools[target_domain]:
            return {"_error": f"{OWN_SERVER_DIR}:{tool} 未注册"}
        try:
            await _PRODUCT_RATE_LIMITER.acquire(*_product_keys_for_tool(tool))
            res = await asyncio.wait_for(sess.call_tool(tool, args), timeout=timeout)
            return _extract_result(res)
        except Exception as exc:
            return {"_error": f"[{OWN_SERVER_DIR}:{tool}] {exc}"}


def _extract_trend_tags(raw: Any) -> List[str]:
    """Extract concise Chinese operational trend tags from information_company_trends response."""
    obj = _as_result(raw)
    tags: List[str] = []
    if isinstance(obj, Mapping):
        # 1. Explicit list-based tags (if returned in legacy/sample payloads)
        for k in ("trendTags", "tags", "labels", "companyTrends", "dynamicTags"):
            v = obj.get(k)
            if isinstance(v, list):
                for item in v:
                    t = _text(item.get("tag") or item.get("name") or item.get("trendName") or item.get("label")) if isinstance(item, Mapping) else _text(item)
                    if t and t not in tags:
                        tags.append(t)

        # 2. Live MCP structured boolean/int window flags (collapse 3m/6m/12m to tightest active window)
        def _flag(key: str) -> bool:
            val = obj.get(key)
            if isinstance(val, bool):
                return val
            iv = _int_val(val)
            return iv is not None and iv > 0

        window_groups = (
            (("isStaffExpandIn3Month", "近3月人员扩张"), ("isStaffExpandIn6Month", "近6月人员扩张"), ("isStaffExpandIn12Month", "近12月人员扩张")),
            (("isExpandNewCityIn3Month", "近3月拓展新城市"), ("isExpandNewCityIn6Month", "近6月拓展新城市"), ("isExpandNewCityIn12Month", "近12月拓展新城市")),
            (("isNewFinancingIn3Month", "近3月新增融资"), ("isNewFinancingIn6Month", "近6月新增融资"), ("isNewFinancingIn12Month", "近12月新增融资")),
            (("isDiffAreaWinBidIn3Month", "近3月异地中标"), ("isDiffAreaWinBidIn6Month", "近6月异地中标"), ("isDiffAreaWinBidIn12Month", "近12月异地中标")),
            (("isAuthorityListIn6Month", "近6月入选权威榜单"), ("isAuthorityListIn12Month", "近12月入选权威榜单")),
            (("isLegalRpAlterIn3Month", "近3月法人变更"), ("isLegalRpAlterIn6Month", "近6月法人变更"), ("isLegalRpAlterIn12Month", "近12月法人变更")),
        )
        for group in window_groups:
            for k, lbl in group:
                if _flag(k):
                    if lbl not in tags:
                        tags.append(lbl)
                    break

        single_flags = (
            ("isFoundSubsidiaryIn3Month", "近3月新设子公司"),
            ("isCancelSubsidiaryIn3Month", "近3月注销子公司"),
            ("isFoundBranchIn3Month", "近3月新设分公司"),
            ("isCancelBranchIn3Month", "近3月注销分公司"),
        )
        for k, lbl in single_flags:
            if _flag(k) and lbl not in tags:
                tags.append(lbl)

        lease_yrs = _int_val(obj.get("nYearLeaseAboutToExpire"))
        if lease_yrs is not None and lease_yrs > 0:
            tags.append(f"租约剩余{lease_yrs}年")

        quals: List[str] = []
        for qk in ("qualificationIn6MonthList", "qualificationIn12MonthList"):
            qv = obj.get(qk)
            if isinstance(qv, list):
                for q in qv:
                    qs = _text(q)
                    if qs and qs not in quals:
                        quals.append(qs)
        if quals:
            tags.append("近12月新增资质：" + "、".join(quals[:4]))

        for item in _first_list(obj):
            t = _text(item.get("tag") or item.get("name") or item.get("trendName") or item.get("type"))
            if t and t not in tags:
                tags.append(t)
    elif isinstance(obj, list):
        for item in obj:
            t = _text(item.get("tag") or item.get("name")) if isinstance(item, Mapping) else _text(item)
            if t and t not in tags:
                tags.append(t)
    return tags[:15]


def _call_own_tool_safe(tool: str, args: Dict[str, Any], timeout: int = 45) -> Any:
    if tool in PRUNED_TOOLS:
        return {"_pruned": True, "_error": f"已剔除低价值冗余工具: {tool}"}
    if tool not in OWN_ALLOWED_TOOLS:
        return {"_error": f"单MCP闭环模式已禁止运行时跨源调用: {tool}"}
    try:
        import mcp_client
        return mcp_client.call_tool(tool, args, timeout=timeout)
    except Exception as exc:
        return {"_error": f"[{OWN_SERVER_DIR}:{tool}] {exc}"}


def _probe_sync(enterprise: str) -> Dict[str, Any]:
    from concurrent.futures import ThreadPoolExecutor
    import risk_time_split

    errors: List[str] = []
    args = {"matchKeyword": enterprise, "keywordType": "name"}
    with ThreadPoolExecutor(max_workers=3) as pool:
        f_fin = pool.submit(_call_own_tool_safe, "information_financing_info", args)
        f_tr = pool.submit(_call_own_tool_safe, "information_company_trends", args)
        f_lt = pool.submit(_call_own_tool_safe, "information_litigation_risk_profile", args)
        fin_res = f_fin.result()
        tr_res = f_tr.result()
        lt_res = f_lt.result()

    for lbl, r in (("融资历程", fin_res), ("经营动向", tr_res), ("诉讼画像", lt_res)):
        if _is_err(r):
            errors.append(f"{lbl}探测失败: {r.get('_error')}")

    fin_obj = _as_result(fin_res) if not _is_err(fin_res) else {}
    fin_items = _first_list(fin_res) if not _is_err(fin_res) else []
    fin_total = _pick_int(fin_obj, "fpFinancingCount", "financingCount", "total") if isinstance(fin_obj, Mapping) else 0
    if not fin_total:
        fin_total = len(fin_items)
    fin_summary = [
        {
            "round": _text(f.get("financingSeries") or f.get("financingRound") or f.get("round") or f.get("financeRound")) or "-",
            "date": _text(f.get("financingTime") or f.get("financingDate") or f.get("pubDate") or f.get("date"), limit=10) or "-",
            "amount": _text(f.get("financingAmount") or f.get("amount")) or "-",
            "investors": "、".join(_text(x) for x in (f.get("investorList") or [])[:4] if _text(x)) or "-",
        }
        for f in fin_items[:6]
    ]
    tr_obj = _as_result(tr_res) if not _is_err(tr_res) else {}
    trend_tags = _extract_trend_tags(tr_obj) if tr_obj else []
    qualifications: List[str] = []
    if isinstance(tr_obj, Mapping):
        for qk in ("qualificationIn6MonthList", "qualificationIn12MonthList"):
            for q in (tr_obj.get(qk) or []):
                qs = _text(q)
                if qs and qs not in qualifications:
                    qualifications.append(qs)

    lt = _as_result(lt_res) if not _is_err(lt_res) else {}
    lp = lt.get("profile") if isinstance(lt, Mapping) and isinstance(lt.get("profile"), Mapping) else (lt if isinstance(lt, Mapping) else {})

    risk_dual = risk_time_split.analyze_risk_bundle_dual(litigation_profile=lp) if lp else {}

    return {
        "enterprise": enterprise,
        "probed": len(errors) < 3,
        "financing_count": fin_total,
        "financing_samples": fin_summary,
        "trend_tags": trend_tags,
        "qualifications": qualifications,
        "trend_raw": dict(tr_obj) if isinstance(tr_obj, Mapping) else {},
        "risk_dual_track": risk_dual,
        "judicial": {
            "enforcement": _pick_int(lp, "enforcementTotal", "executedCount", "bzxrCount"),
            "dishonest": _pick_int(lp, "edTotal", "dishonestCount", "sxCount"),
            "limited": _pick_int(lp, "limitedTotal", "limitHighCount", "xgCount"),
            "hearings": _pick_int(lp, "caKaitingTotal", "courtCount", "ktggCount"),
            "judgements": _pick_int(lp, "jdTotal", "judgementCount", "cpwsCount"),
            "announcements": _pick_int(lp, "caTotal", "courtAnnouncementTotal"),
        },
        "errors": errors[:6],
    }


def probe_intelligence_consistency(enterprise: str) -> Dict[str, Any]:
    """Synchronously probe own information MCP (financing, company trends, litigation profile + dual-track risk)."""
    if not enterprise or enterprise == "-":
        return {"enterprise": "", "probed": False, "financing_count": 0, "trend_tags": [], "judicial": {}, "risk_dual_track": {}, "errors": []}
    try:
        return _probe_sync(enterprise)
    except Exception as exc:
        return {
            "enterprise": enterprise,
            "probed": False,
            "financing_count": 0,
            "trend_tags": [],
            "judicial": {},
            "risk_dual_track": {},
            "errors": [f"经营与司法风控交叉核验异常: {exc}"],
        }
