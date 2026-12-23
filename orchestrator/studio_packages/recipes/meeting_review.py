"""Independently reconcile candidate actions against original note text."""
SKILL = "meeting-source-reviewer@1"


def inspect(notes, source, candidate):
    expected, unresolved = {}, []
    lines = notes.split("\n")
    seen = set()
    previous = 0
    for record in source["rows"]:
        ref = record["source"]
        number = ref["line"]
        if not previous < number <= len(lines) or lines[number - 1] != ref["quote"]:
            return {"draft_matches_source": False, "unresolved": [{"reason": "invalid_source_reference"}]}
        previous = number
        seen.add(number)
        kind, key, owner, due, task = (part.strip() for part in ref["quote"].split("|"))
        if (kind == "ACTION") != (key not in expected):
            unresolved.append({"line": number, "reason": (
                "duplicate_action_id" if kind == "ACTION" else "amendment_without_action")})
            continue
        earlier = expected[key]["sources"] if key in expected else []
        expected[key] = {"id": key, "owner": owner, "due": due, "task": task, "sources": [*earlier, ref]}
    unresolved_lines = {row["line"] for row in source["unresolved"]}
    if seen & unresolved_lines or seen | unresolved_lines != {
        n for n, line in enumerate(lines, 1) if line.strip()
    }:
        return {"draft_matches_source": False, "unresolved": [{"reason": "unaccounted_source_line"}]}
    return {"draft_matches_source": candidate == {"actions": list(expected.values()), "unresolved": unresolved},
            "unresolved": sorted(source["unresolved"] + unresolved, key=lambda row: row["line"]),
            "action_count": len(expected)}
