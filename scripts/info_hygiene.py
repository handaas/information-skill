#!/usr/bin/env python3
"""First-step MCP data hygiene for information-skill.

Collapses syndicated multi-media duplicate headlines within each channel while
preserving exact propagation/reprint counts and outlet lists, normalizes
publish dates/timestamps, and emits a structured audit for data_source.data_hygiene.
"""
from __future__ import annotations

import datetime as dt
import re
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

_SENTINELS = {"", "-", "—", "--", "null", "none", "n/a", "暂无", "无", "未知"}


def norm_headline(val: Any) -> str:
    if val in (None, ""):
        return ""
    s = str(val).strip().replace("（", "(").replace("）", ")").replace("　", " ")
    s = re.sub(r"\s+", " ", s).strip()
    s = re.sub(r"[。！？!?,，、；;：:\s]+$", "", s).strip()
    return "" if s.casefold() in _SENTINELS else s.casefold()


def normalize_pub_date(val: Any) -> Tuple[str, Optional[str]]:
    if val in (None, "", [], {}):
        return "", None
    now_year = dt.datetime.now().year
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        iv = int(val)
        if abs(iv) >= 100_000_000_000:
            try:
                d = dt.datetime.fromtimestamp(iv / 1000.0)
                s = d.strftime("%Y-%m-%d")
                if 1950 <= d.year <= now_year + 5:
                    return s, None
                return s, f"时间戳年份越界({d.year})"
            except (OverflowError, OSError, ValueError):
                return "-", f"非法时间戳({iv})"
    s_raw = str(val).strip()
    if s_raw.casefold() in _SENTINELS:
        return "", None
    m = re.search(r"(\d{4})[-/.年](\d{1,2})[-/.月](\d{1,2})", s_raw)
    if m:
        y, mo, da = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if not (1950 <= y <= now_year + 5) or not (1 <= mo <= 12) or not (1 <= da <= 31):
            return f"{y:04d}-{mo:02d}-{da:02d}", f"日期越界({s_raw})"
        return f"{y:04d}-{mo:02d}-{da:02d}", None
    return s_raw, None


def _extract_list_container(payload: Any) -> Tuple[Optional[str], List[Any], bool]:
    if isinstance(payload, list):
        return None, payload, True
    if isinstance(payload, Mapping):
        for k in ("resultList", "list", "items", "records", "data"):
            v = payload.get(k)
            if isinstance(v, list):
                return k, v, True
        res = payload.get("result")
        if isinstance(res, Mapping):
            for k in ("resultList", "list", "items", "records", "data"):
                v = res.get(k)
                if isinstance(v, list):
                    return f"result.{k}", v, True
        elif isinstance(res, list):
            return "result", res, True
    return None, [], False


def _write_back_container(payload: Any, container_key: Optional[str], cleaned: List[Any]) -> Any:
    if isinstance(payload, list) or container_key is None:
        return cleaned
    out = dict(payload)
    if container_key == "result":
        out["result"] = cleaned
    elif container_key.startswith("result."):
        sub_k = container_key.split(".", 1)[1]
        sub = dict(out.get("result") or {})
        sub[sub_k] = cleaned
        out["result"] = sub
    else:
        out[container_key] = cleaned
    return out


def clean_info_payload(payload: Any, *, dataset: str) -> Tuple[Any, Dict[str, Any]]:
    """Collapse syndicated multi-media duplicate headlines while preserving exact propagation counts."""
    empty_audit = {
        "dataset": dataset,
        "raw_count": 0,
        "dedup_removed": 0,
        "clean_count": 0,
        "syndicated_groups": 0,
        "max_reprint_count": 0,
        "anomaly_count": 0,
        "anomalies": [],
        "reprint_map": {},
    }
    if payload is None or (isinstance(payload, Mapping) and ("_error" in payload or payload.get("error"))):
        return payload, empty_audit

    ckey, rows, found = _extract_list_container(payload)
    if not found:
        return payload, empty_audit

    raw_count = 0
    dedup_removed = 0
    anomalies: List[Dict[str, str]] = []
    grouped: Dict[str, Dict[str, Any]] = {}
    ordered_keys: List[str] = []
    unkeyed: List[Dict[str, Any]] = []

    for raw in rows:
        if not isinstance(raw, Mapping):
            continue
        raw_count += 1
        row = dict(raw)

        title_raw = row.get("informationTitle") or row.get("newsTitle") or row.get("title") or row.get("标题") or ""
        src_raw = str(row.get("informationSource") or row.get("newsSource") or row.get("source") or row.get("mediaName") or row.get("来源") or "").strip()
        pub_field = next((k for k in ("informationPublishTime", "newsPublishTime", "publishTime", "pubDate", "pubTime", "发布时间") if row.get(k) not in (None, "")), None)
        pub_norm = ""
        if pub_field:
            pub_norm, err = normalize_pub_date(row[pub_field])
            if pub_norm:
                row[pub_field] = pub_norm
            if err:
                anomalies.append({"dataset": dataset, "item": str(title_raw)[:36] or "-", "issue": err})

        hkey = norm_headline(title_raw)
        if not hkey:
            row["_reprint_count"] = 1
            row["_reprint_sources"] = [src_raw] if src_raw else []
            unkeyed.append(row)
            continue

        if hkey not in grouped:
            row["_reprint_count"] = 1
            row["_reprint_sources"] = [src_raw] if src_raw else []
            row["_first_pub_date"] = pub_norm
            row["_last_pub_date"] = pub_norm
            grouped[hkey] = row
            ordered_keys.append(hkey)
        else:
            dedup_removed += 1
            canon = grouped[hkey]
            canon["_reprint_count"] = int(canon.get("_reprint_count") or 1) + 1
            if src_raw and src_raw not in canon["_reprint_sources"]:
                canon["_reprint_sources"].append(src_raw)
            if pub_norm:
                if not canon.get("_first_pub_date") or pub_norm < canon["_first_pub_date"]:
                    canon["_first_pub_date"] = pub_norm
                if not canon.get("_last_pub_date") or pub_norm > canon["_last_pub_date"]:
                    canon["_last_pub_date"] = pub_norm

    cleaned = [grouped[k] for k in ordered_keys] + unkeyed
    reprint_map: Dict[str, Dict[str, Any]] = {}
    syndicated_groups = 0
    max_reprint = 1 if cleaned else 0
    for item in cleaned:
        rc = int(item.get("_reprint_count") or 1)
        if rc > 1:
            syndicated_groups += 1
            max_reprint = max(max_reprint, rc)
        ttl = str(item.get("informationTitle") or item.get("newsTitle") or item.get("title") or item.get("标题") or "").strip()
        if ttl:
            reprint_map[norm_headline(ttl)] = {
                "title": ttl,
                "reprint_count": rc,
                "sources": list(item.get("_reprint_sources") or []),
            }

    audit = {
        "dataset": dataset,
        "raw_count": raw_count,
        "dedup_removed": dedup_removed,
        "clean_count": len(cleaned),
        "syndicated_groups": syndicated_groups,
        "max_reprint_count": max_reprint,
        "anomaly_count": len(anomalies),
        "anomalies": anomalies[:8],
        "reprint_map": reprint_map,
    }
    return _write_back_container(payload, ckey, cleaned), audit


def summarize_info_hygiene(audits: Sequence[Mapping[str, Any]]) -> Tuple[Dict[str, Any], Dict[str, Dict[str, Any]]]:
    """Return (public_audit_for_data_source, merged_reprint_map)."""
    raw_total = sum(int(a.get("raw_count") or 0) for a in audits)
    dedup_total = sum(int(a.get("dedup_removed") or 0) for a in audits)
    clean_total = sum(int(a.get("clean_count") or 0) for a in audits)
    syn_groups = sum(int(a.get("syndicated_groups") or 0) for a in audits)
    max_rep = max((int(a.get("max_reprint_count") or 0) for a in audits), default=0)
    anoms: List[Dict[str, str]] = []
    merged_map: Dict[str, Dict[str, Any]] = {}
    public_ds: List[Dict[str, Any]] = []

    for a in audits:
        anoms.extend(a.get("anomalies") or [])
        public_ds.append({k: v for k, v in a.items() if k != "reprint_map"})
        for k, info in (a.get("reprint_map") or {}).items():
            if k not in merged_map:
                merged_map[k] = {
                    "title": info.get("title", ""),
                    "reprint_count": int(info.get("reprint_count") or 1),
                    "sources": list(info.get("sources") or []),
                }
            else:
                merged_map[k]["reprint_count"] = max(merged_map[k]["reprint_count"], int(info.get("reprint_count") or 1))
                for s in info.get("sources") or []:
                    if s and s not in merged_map[k]["sources"]:
                        merged_map[k]["sources"].append(s)

    parts = [f"核查多源资讯原始条数 {raw_total} 条，分通道折叠多媒同题转载后保留 {clean_total} 篇"]
    if dedup_total:
        parts.append(f"折叠同题通稿 {dedup_total} 篇（{syn_groups} 组，最高单题转载 {max_rep} 次，均保留精确传播计数）")
    if anoms:
        parts.append(f"标注日期异常 {len(anoms)} 处")

    public_audit = {
        "raw_records": raw_total,
        "dedup_removed": dedup_total,
        "clean_records": clean_total,
        "syndicated_groups": syn_groups,
        "max_reprint_count": max_rep,
        "anomaly_count": len(anoms),
        "anomalies": anoms[:10],
        "datasets": public_ds,
        "summary_text": "；".join(parts) + "。",
    }
    return public_audit, merged_map
