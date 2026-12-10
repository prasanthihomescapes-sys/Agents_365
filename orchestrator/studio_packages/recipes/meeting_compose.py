"""Compose one current action per ID, retaining the source of every amendment."""
SKILL = "meeting-action-composer@1"


def compose(rows):
    actions, unresolved = {}, []
    for row in rows:
        key = row["id"]
        source = row["source"]
        if row["kind"] == "ACTION" and key in actions:
            unresolved.append({"line": source["line"], "reason": "duplicate_action_id"})
            continue
        if row["kind"] == "AMEND" and key not in actions:
            unresolved.append({"line": source["line"], "reason": "amendment_without_action"})
            continue
        refs = actions[key]["sources"] if key in actions else []
        actions[key] = {**{k: row[k] for k in ("id", "owner", "due", "task")}, "sources": [*refs, source]}
    return {"actions": list(actions.values()), "unresolved": unresolved}
