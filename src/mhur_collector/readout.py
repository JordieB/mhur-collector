"""Human-readable presentation of the same filtered history snapshot."""

import datetime as dt
import re


PERSONAL_SUMMARY = ("damage", "KOs", "teammates_recovered", "place", "Rating")
PERSONAL_LABELS = {
    "damage": "Damage",
    "KOs": "KOs",
    "survival_seconds": "Survival",
    "level_ups": "Level ups",
    "items_acquired": "Items acquired",
    "team_items_used": "Team items used",
    "teammates_recovered": "Teammates recovered",
    "place": "Place",
    "ranked_points_delta": "Net RP",
    "Rating": "Rating",
}
CARD_LABELS = {"damage": "Damage", "kos": "K.O.", "recovered": "Recovered", "rescued": "Rescued"}
FAILURE_TEXT = {
    "ranked_sum_mismatch": "ranked sum mismatch",
    "missing_entry_cost": "entry cost missing",
    "conflicting_entry_costs": "conflicting entry costs",
    "invalid_entry_unit": "entry cost unit invalid",
    "nonnegative_entry_cost": "entry cost is not negative",
    "unknown_ranked_key": "unrecognized ranked row",
}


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
    print(args.profile, "| matches |", args.category or "all card categories")
    print(f"UTC [{start}, {stop})")
    if "summary" in result:
        s = result["summary"]
        print("Last Phase leaderboard cards summary")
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
        print("#", game["id"], utc(game["ns"]))
        delta = game["fields"]["ranked_points_delta"]["value"]
        if delta is not None:
            print(f"  Ranked | Net RP {delta:+d}")
        else:
            mode = "Ranked (entry cost)" if game["is_rank"] else "Mode unknown"
            failures = game.get("rank_failures", [])
            if failures:
                explanation = "; ".join(FAILURE_TEXT[code] for code in failures)
            elif game["fields"]["ranked_points_delta"]["reason"] == "unchecked":
                explanation = "unchecked, reason unavailable"
            else:
                explanation = "absent"
            print(f"  {mode} | Net RP unknown ({explanation})")
        print("  Personal stats")
        names = (
            [*PERSONAL_SUMMARY, *(key for key in game["fields"] if key not in PERSONAL_SUMMARY)]
            if args.command == "detail"
            else PERSONAL_SUMMARY
        )
        unavailable = []
        for key in names:
            if key == "ranked_points_delta":
                continue
            metric = game["fields"][key]
            if metric["value"] is None:
                unavailable.append(f"{PERSONAL_LABELS[key]} ({metric['reason']})")
                continue
            unit = " seconds" if key == "survival_seconds" else ""
            print(f"    {PERSONAL_LABELS[key]} {metric['value']}{unit}")
        if unavailable:
            print("    Unavailable:", ", ".join(unavailable))
        print("  Last Phase leaderboard cards")
        if game["quality"] == "unlinked" and all(
            state == "unknown" for state, _ in game["cards"].values()
        ):
            if game["eligibility"] == "unknown":
                print(
                    "    Eligibility unknown: unlinked personal result has no verified card owner"
                )
            else:
                print(
                    "    Eligible Last Phase layout. Card attribution unknown: "
                    "unlinked personal result"
                )
        elif game["eligibility"] == "unknown" and all(
            state == "unknown" for state, _ in game["cards"].values()
        ):
            print("    Eligibility unknown: Last Phase layout unsupported or unverified")
        else:
            for key, (state, score) in game["cards"].items():
                suffix = f" {score}" if score is not None else ""
                print(f"    {CARD_LABELS[key]}: {state}{suffix}")
