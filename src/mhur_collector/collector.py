from mhur_collector.framing import decode as decode

LABELS = {
    1: "damage",
    5: "KOs",
    2: "survival_seconds",
    4: "level_ups",
    3: "items_acquired",
    33: "team_items_used",
    32: "teammates_recovered",
}
FIELDS = list(LABELS.values()) + ["place", "ranked_points_delta", "Rating"]
