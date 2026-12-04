#!/usr/bin/env python3
"""Cross-MCP intelligence consistency verification probe for information-skill.

Probes target enterprise via:
  - enterprise-operation-mcp-server (`operation_insight_financing_info`, `operation_insight_company_trends`)
  - enterprise-risk-mcp-server (`enterprise_risk_insight_score`, `risk_insight_litigation_risk_profile`)
to cross-verify media intelligence signals against operation events and risk exposure.
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import os
import pathlib
import sys
from typing import Any, Dict, List, Mapping, Optional, Sequence


_SERVER_MAP = {
    "enterprise-operation": ("ENTERPRISE_OPERATION", "enterprise-operation-mcp-server"),
    "enterprise-risk": ("ENTERPRISE_RISK", "enterprise-risk-mcp-server"),
}


def _find_repo_root() -> Optional[pathlib.Path]:
    env_root = os.environ.get("HANDAAS_MCP_SERVER_ROOT")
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


def _get_connection(domain: str) -> Optional[Dict[str, str]]:
    prefix, server_dir = _SERVER_MAP[domain]
    url = os.environ.get(f"{prefix}_MCP_URL", "").strip()
    tok = os.environ.get(f"{prefix}_MCP_TOKEN", "").strip()
    if url:
        return {"mode": "remote", "url": url, "token": tok}
    repo_root = _find_repo_root()
    if repo_root:
        spath = repo_root / server_dir / "server" / "mcp_server.py"
        if spath.is_file():
            return {"mode": "local", "server_path": str(spath)}
    return None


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
        for k in ("resultList", "items", "list", "rows", "records", "data", "financingList", "trendList"):
            v = obj.get(k)
            if isinstance(v, list):
                return [x for x in v if isinstance(x, dict)]
    return []


class _SiblingClient:
    """Scoped cross-MCP client for enterprise-operation + enterprise-risk."""

    def __init__(self, domains: Sequence[str]) -> None:
        self._domains = list(domains)
        self._sessions: Dict[str, Any] = {}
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
                wrapper = str(pathlib.Path(__file__).resolve().parents[2] / "assets" / "mcp_server_wrapper.py")
                params = StdioServerParameters(command=_sys_exec(), args=[wrapper, str(spath)], env=None, cwd=cwd)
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
        sess = await self.ensure(domain)
        if sess is None:
            return {"_error": f"{domain} MCP 不可用"}
        if self._tools.get(domain) and tool not in self._tools[domain]:
            return {"_error": f"{domain}:{tool} 未注册"}
        try:
            res = await asyncio.wait_for(sess.call_tool(tool, args), timeout=timeout)
            return _extract_result(res)
        except Exception as exc:
            return {"_error": f"[{domain}:{tool}] {exc}"}


def _extract_trend_tags(raw: Any) -> List[str]:
    obj = _as_result(raw)
    tags: List[str] = []
    if isinstance(obj, Mapping):
        for k in ("trendTags", "tags", "labels", "companyTrends", "dynamicTags"):
            v = obj.get(k)
            if isinstance(v, list):
                for item in v:
                    if isinstance(item, Mapping):
                        t = _text(item.get("tag") or item.get("name") or item.get("trendName") or item.get("label"))
                    else:
                        t = _text(item)
                    if t and t not in tags:
                        tags.append(t)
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


async def _probe_async(enterprise: str) -> Dict[str, Any]:
    errors: List[str] = []
    async with _SiblingClient(["enterprise-operation", "enterprise-risk"]) as cli:
        fin_res, tr_res, sc_res, lt_res = await asyncio.gather(
            cli.call("enterprise-operation", "operation_insight_financing_info", {"matchKeyword": enterprise, "keywordType": "name"}),
            cli.call("enterprise-operation", "operation_insight_company_trends", {"matchKeyword": enterprise, "keywordType": "name"}),
            cli.call("enterprise-risk", "enterprise_risk_insight_score", {"matchKeyword": enterprise, "keywordType": "name"}),
            cli.call("enterprise-risk", "risk_insight_litigation_risk_profile", {"matchKeyword": enterprise, "keywordType": "name"}),
        )
        for lbl, r in (("融资历程", fin_res), ("经营动向", tr_res), ("风险评分", sc_res), ("诉讼画像", lt_res)):
            if _is_err(r):
                errors.append(f"{lbl}探测失败: {r.get('_error')}")

        fin_items = _first_list(fin_res) if not _is_err(fin_res) else []
        fin_summary = [
            {
                "round": _text(f.get("financingRound") or f.get("round") or f.get("financeRound")) or "-",
                "date": _text(f.get("financingDate") or f.get("pubDate") or f.get("date"), limit=10) or "-",
                "amount": _text(f.get("financingAmount") or f.get("amount")) or "-",
            }
            for f in fin_items[:5]
        ]
        trend_tags = _extract_trend_tags(tr_res) if not _is_err(tr_res) else []

        sc = _as_result(sc_res) if not _is_err(sc_res) else {}
        if not isinstance(sc, Mapping):
            sc = {}
        lt = _as_result(lt_res) if not _is_err(lt_res) else {}
        lp = lt.get("profile") if isinstance(lt, Mapping) and isinstance(lt.get("profile"), Mapping) else (lt if isinstance(lt, Mapping) else {})

        return {
            "enterprise": enterprise,
            "probed": len(errors) < 4,
            "financing_count": len(fin_items),
            "financing_samples": fin_summary,
            "trend_tags": trend_tags,
            "risk_score": str(sc.get("score") or sc.get("risk_score") or "-"),
            "risk_level": _text(sc.get("riskLevel") or sc.get("risk_level") or sc.get("grade")) or "-",
            "judicial": {
                "enforcement": _pick_int(lp, "enforcementTotal", "executedCount", "bzxrCount"),
                "dishonest": _pick_int(lp, "edTotal", "dishonestCount", "sxCount"),
                "limited": _pick_int(lp, "limitedTotal", "limitHighCount", "xgCount"),
                "hearings": _pick_int(lp, "caKaitingTotal", "courtCount", "ktggCount"),
                "judgements": _pick_int(lp, "jdTotal", "judgementCount", "cpwsCount"),
            },
            "errors": errors[:6],
        }


def probe_intelligence_consistency(enterprise: str) -> Dict[str, Any]:
    """Synchronously cross-probe enterprise-operation + enterprise-risk MCPs to verify intelligence consistency."""
    if not enterprise or enterprise == "-":
        return {"enterprise": "", "probed": False, "financing_count": 0, "trend_tags": [], "judicial": {}, "errors": []}
    try:
        return asyncio.run(_probe_async(enterprise))
    except Exception as exc:
        return {
            "enterprise": enterprise,
            "probed": False,
            "financing_count": 0,
            "trend_tags": [],
            "judicial": {},
            "errors": [f"跨经营/风控MCP情报一致性核验异常: {exc}"],
        }
