"""Human-readable presentation of the same filtered history snapshot."""

import datetime as dt
import re


def bound(value):
    if value.isdecimal():
        return int(value)
    pieces = re.fullmatch(r"(\d{4}-\d\d-\d\d[T ]\d\d:\d\d:\d\d)(?:\.(\d{1,9}))?(Z|\+00:00)", value)
    if not pieces:
        raise ValueError("expected a UTC instant through nanoseconds")
    stamp = dt.datetime.fromisoformat(pieces[1] + pieces[3])
    fraction = int((pieces[2] or "0").ljust(9, "0"))
    return int(stamp.timestamp()) * 10**9 + fraction


def utc(ns):
    return (
        dt.datetime.fromtimestamp(ns // 10**9, dt.UTC).strftime("%Y-%m-%d %H:%M:%S")
        + f".{ns % 10**9:09}Z"
    )


def ratio(a, b):
    return f"{a}/{b} ({a / b:.1%})" if b else "unavailable (0/0)"


def display(result, args):
    start = utc(args.from_ns) if args.from_ns else "beginning"
    stop = utc(args.until_ns) if args.until_ns < 2**63 - 1 else "present"
    print(args.profile, "| Last Phase |", args.category or "all categories")
    print(f"UTC [{start}, {stop})")
    if "summary" in result:
        s = result["summary"]
        print(
            "Completed",
            s["completed"],
            "eligible",
            s["eligible"],
            "eligibility unknown",
            s["unknown_eligibility"],
        )
        print(
            "Positive",
            s["positive"],
            "negative",
            s["negative"],
            "unknown",
            s["unknown"],
            "own cards",
            s["cards"],
        )
        print(
            "Appearance",
            ratio(s["positive"], s["resolved"]),
            "coverage",
            ratio(s["resolved"], s["eligible"]),
        )
    for game in result.get("history", [result] if args.command == "detail" else []):
        print("#", game["id"], utc(game["ns"]), game["quality"], game["eligibility"])
        delta = game["fields"]["ranked_points_delta"]["value"]
        if game["is_rank"]:
            print(f"  Ranked | Net RP {delta:+d}")
        else:
            print("  Mode unknown | Net RP unknown")
        for key, (state, score) in game["cards"].items():
            print(" ", key, state, score if score is not None else "")
        if args.command == "detail":
            for key, metric in game["fields"].items():
                print(" ", key, metric["reason"] or metric["value"], metric["unit"])
