"""Durable, explicit retry limits for one approved local Studio QA run."""
from core import fingerprint
from studio_maya_inbox import read_record, write_record
from studio_packet_verify import is_digest

VERSION = "studio-qa-retry-v1"
MAX_CHECK_FAILURES = 3
MAX_UNAVAILABLE = 2
MAX_ATTEMPTS = MAX_CHECK_FAILURES + MAX_UNAVAILABLE


def marker(run_id, index, state):
    if not is_digest(run_id) or type(index) is not int or not 1 <= index <= MAX_ATTEMPTS:
        raise ValueError("The exact QA run and bounded attempt are required.")
    return f"qa-{run_id}-{index}-{state}.json"


def reservation(run_id, index):
    return {"version": VERSION, "run_id": run_id, "attempt": index}


def history(root, repo, run_id):
    failures = []
    unavailable = 0
    next_index = None
    for index in range(1, MAX_ATTEMPTS + 1):
        try:
            start = read_record(root, repo, marker(run_id, index, "start"))
        except FileNotFoundError:
            # An empty journal starts at 1; a hole in a known journal is not a new attempt.
            for later in range(index, MAX_ATTEMPTS + 1):
                for state in (("end",) if later == index else ("start", "end")):
                    try:
                        read_record(root, repo, marker(run_id, later, state))
                    except FileNotFoundError:
                        continue
                    raise ValueError("QA attempt history has a missing reservation.")
            next_index = index
            break
        if start != reservation(run_id, index):
            raise ValueError("QA reservation evidence does not match this attempt.")
        try:
            envelope = read_record(root, repo, marker(run_id, index, "end"))
        except FileNotFoundError:
            return {"blocked": "An earlier QA attempt has no verified outcome. Investigate before running QA again."}
        result = envelope["outcome"]
        kind, signature, output = result["kind"], result["signature"], result["output_sha256"]
        if (set(envelope) != {"outcome", "outcome_sha256"} or envelope["outcome_sha256"] != fingerprint(result)
                or result != {**start, "kind": kind, "signature": signature, "output_sha256": output}
                or kind not in {"passed", "check_failed", "unavailable"}
                or (kind == "check_failed" and not (is_digest(signature) and is_digest(output)))
                or (kind != "check_failed" and (signature is not None or output is not None))):
            raise ValueError("QA outcome evidence does not match this attempt.")
        if kind == "passed":
            return {"blocked": "This exact QA run already finished successfully. No repeat was started."}
        if kind == "unavailable":
            unavailable += 1
            if unavailable >= MAX_UNAVAILABLE:
                return {"blocked": "The runner was unavailable twice. Restore it and obtain a fresh QA work order."}
        else:
            same = bool(failures and signature == failures[-1])
            failures.append(signature)
            if same or len(failures) >= MAX_CHECK_FAILURES:
                reason = ("The same independent check failed twice. Revise the candidate before trying again." if same
                          else "Three independent check attempts failed. Revise the candidate before trying again.")
                return {"blocked": reason, "output_sha256": output}
    if next_index is None:
        raise ValueError("QA attempt history exhausted without a recorded disposition.")
    return {"next": next_index}


def reserve(root, repo, run_id):
    state = history(root, repo, run_id)
    if "blocked" in state:
        raise ValueError(state["blocked"])
    attempt = state["next"]
    # A competing session claiming the same attempt must not treat an existing record as permission.
    write_record(root, repo, marker(run_id, attempt, "start"), reservation(run_id, attempt), immutable=True)
    return attempt


def finish(root, repo, run_id, attempt, *, result=None, handoff=None, unavailable=False):
    start = reservation(run_id, attempt)
    if read_record(root, repo, marker(run_id, attempt, "start")) != start:
        raise ValueError("QA attempt was not reserved.")
    if unavailable is True and result is None and handoff is None:
        kind, output, signature = "unavailable", None, None
    elif result and handoff and handoff["steps"]["operations"]["outcome"] == "reconciled":
        if handoff["status"] == "ready_for_human_review" and result["test_suite_passed"] is True:
            kind, output, signature = "passed", None, None
        elif handoff["status"] == "independent_qa_failed" and result["status"] == "verification_failed":
            output = result["output_sha256"]
            signature = result.get("failure_sha256") or output
            if not (is_digest(signature) and is_digest(output)):
                raise ValueError("QA failure evidence is missing.")
            kind = "check_failed"
        else:
            raise ValueError("QA has no verified result to record.")
    else:
        raise ValueError("QA has no verified result to record.")
    event = {**start, "kind": kind, "signature": signature, "output_sha256": output}
    write_record(root, repo, marker(run_id, attempt, "end"),
                 {"outcome": event, "outcome_sha256": fingerprint(event)}, immutable=True)
