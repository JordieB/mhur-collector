"""Offline adapter for the accepted result locator. No live entrypoint."""

import json
from typing import Any
from pathlib import Path

from mhur_collector import owned
from mhur_collector import retention as r
from mhur_collector import results_v3 as parser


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


def replay(source: Path, side: Path, recover: bool, *, root=None):
    root = root or r.ROOT
    for path in (source, side):
        r.check(
            not str(path.absolute()).startswith("\\\\")
            and not str(path.resolve()).startswith("\\\\"),
            "local files only",
        )
    journal = source.is_dir()
    r.check(side.is_file() and (journal or source.is_file()), "missing input")
    r.check(not (recover and journal), "recovery requires raw")
    dest = None
    raw_hash = side_hash = key = ""
    audit: dict[str, Any] = {}
    note: dict[str, Any] = evidence(source)
    if recover:
        # A deterministic separate directory avoids writing into original evidence.
        raw_hash, side_hash = owned.sha(source), owned.sha(side)
        key = r.digest(r.encoded([raw_hash, side_hash, source.name]))
        dest = root / "recovery" / key
        owned.store(source, owned.Scope.read(side), dest)
        audit = r.audit(dest)
        r.check(not audit["orphan_parts"] and audit["checkpointed"] > 0, "projection incomplete")
        r.check(
            all(
                isinstance(g, dict)
                and g.get("reason")
                in {"partial block", "partial block header", "truncated raw records"}
                for g in audit["gaps"]
            ),
            "damaged projection",
        )
        print("Projection", dest, flush=True)
    report = parser.run(source, side)
    if recover:
        check = parser.run(dest, side)
        r.check(
            report["raw_sha256"] == raw_hash
            and report["ownership_sha256"] == side_hash
            and all(
                report.get(k) == check.get(k)
                for k in (
                    "ownership_sha256",
                    "stream_sha256",
                    "owned",
                    "candidates",
                    "result",
                    "truncated",
                    "gap",
                    "ownership_gaps",
                )
            ),
            "inconsistent replay",
        )
        note.update(verified_projection=key, audit_gaps=audit["gaps"])
    out = normalize(report, "journal" if journal else "raw", note)
    code = Path(__file__).parent
    out["reader_sha256"] = r.digest(
        b"".join(
            (code / name).read_bytes()
            for name in (
                "match_export.py",
                "results_v3.py",
                "personal_v2.py",
                "collector.py",
                "framing.py",
                "owned.py",
                "retention.py",
            )
        )
    )
    blob = r.encoded(out)
    directory = root / "exports"
    directory.mkdir(exist_ok=True)
    path = directory / (r.digest(blob) + ".json")
    r.publish(path, blob)
    print(out["status"], path)
    if out.get("gap") or out.get("truncated") or out["ownership_gaps"]:
        print("Coverage warning. Review gaps before using these values.")
    for field in out["fields"]:
        print(field["name"], field["value"] if field["value"] is not None else field["reason"])
    return 2 if out["status"] == "abstain" else 0
