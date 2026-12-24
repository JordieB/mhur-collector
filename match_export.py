"""Offline adapter for the accepted result locator. No live entrypoint."""

import json
from typing import Any
from pathlib import Path

import owned
import retention as r
import results_v3 as parser


def normalize(report, kind, evidence) -> dict[str, Any]:
    result = report["result"]
    fields = []
    for name, value in result["values"].items():
        fields.append(
            dict(
                name=name,
                value=value,
                reason=result["reasons"].get(name),
                source=result.get("source", {}).get(name),
            )
        )
    provenance = {
        k: result[k]
        for k in ("frames", "sequences", "ns", "span_ms", "entry_cost_present", "rank_sum_checked")
        if k in result
    }
    return dict(
        schema="personal-match/1",
        source_kind=kind,
        status=result["status"],
        fields=fields,
        evidence=evidence,
        message=provenance,
        **{k: v for k, v in report.items() if k not in ("result", "separate_sockets")},
    )


def evidence(source):
    root = source.parent
    if not (root / "session.json").is_file():
        return {"termination": "external or unknown"}
    events = [json.loads(p.read_bytes()) for p in root.glob("event-*.json")]
    terminal = [event for event in events if "exit_code" in event]
    if len(terminal) != 1:
        return {"termination": "unconfirmed"}
    event = terminal[0]
    return dict(
        termination=event["reason"],
        sample_errors=event["sample_errors"],
        journal_warning=any("error" in e or "timeout" in e["status"] for e in events),
    )
