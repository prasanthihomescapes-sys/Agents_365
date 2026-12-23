"""Small deterministic coding recipe for the offline dispatch proof, not an LLM."""

TARGET = "orchestrator/studio_dispatch_probe.py"
GOAL = "Create a local draft helper that lists outstanding acceptance checks."
CRITERIA = ["List missing and failed checks in original order.", "Do not list passed checks or grant authority."]


class OfflineBuilder:
    adapter_id = "offline_checklist_recipe_v1"

    def propose(self, request):
        context = request["context"]
        task, authority, evidence = (context[key] for key in ("task", "authority", "evidence"))
        if (task["goal"] != GOAL or task["acceptance_criteria"] != CRITERIA
                or authority["allow_paths"] != [TARGET] or authority["effect"] != "produce_patch_draft_only"
                or evidence["base_source_refs"] != [{"path": TARGET, "state": "absent_at_base", "blob_oid": None}]):
            return None
        # Fixed, reviewable recipe; free-form brief text is never interpolated into code.
        body = (
            '"""Return unresolved checks for review; not an authorization decision."""\n'
            '\n'
            'def outstanding(checks):\n'
            '    return [item["id"] for item in checks if item["status"] != "passed"]\n'
        )
        lines = body.splitlines(keepends=True)
        header = (f"diff --git a/{TARGET} b/{TARGET}\nnew file mode 100644\n--- /dev/null\n"
                  f"+++ b/{TARGET}\n@@ -0,0 +1,{len(lines)} @@\n")
        return (header + "".join("+" + line for line in lines)).encode("utf-8")
