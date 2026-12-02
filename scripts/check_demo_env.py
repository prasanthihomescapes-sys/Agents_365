"""Run in the demo service environment to check broker and ledger configuration.

This command reads process variables only. It does not inspect service scaling,
fixture contents, database state, or Render's deployment settings.
"""
import os
import sys


def main():
    problems = []
    if os.environ.get("AGENTS365_INFERENCE_KEY"):
        problems.append("AGENTS365_INFERENCE_KEY is configured")
    for name in (
        "AGENTS365_LIVE_ENABLED",
        "AGENTS365_QUOTA_CONFIRMED",
        "AGENTS365_PERSISTENT_LEDGER_CONFIRMED",
    ):
        if os.environ.get(name) == "1":
            problems.append(f"{name} is enabled")
    if problems:
        print("\n".join(problems), file=sys.stderr)
        return 1
    print("PASS: broker key absent or empty and live/quota/ledger flags inactive in this process")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
