# Synthetic coding pilot

Target baseline: Agents_365 main at `f15994f5185900f5debeabacfc7201913c9f51f9`.
This additive review patch does not require the open release branch. Use a
fresh, dedicated, local SQLite file. Run only one CLI process per file.

```sh
pilot_dir="$(mktemp -d)"
python3 orchestrator/coding_pilot.py --db "$pilot_dir/pilot.sqlite"
python3 orchestrator/coding_pilot.py --db "$pilot_dir/pilot.sqlite"
(cd orchestrator && python3 -m unittest discover -s tests -p test_coding_pilot.py -v)
```

See the root README for dependency installation. The two CLI runs should
return the same four receipt IDs and the same patch and verification checks.
The patch is a draft against the fixture named `invoice.py`; the CLI never
applies it or edits a checkout. No model, credentials, network, paid inference,
customer data, GitHub writes, promotion, or deployment are involved.

## Control and evidence

1. Triage records the issue and fixed path.
2. Plan declares exactly one effect, a draft patch, and a behavior check.
3. Build returns a unified diff and the SHA-256 of its UTF-8 bytes.
4. Verify checks the entire hunk against the fixture, independently interprets
   the permitted arithmetic expression, and compares three actual and expected
   values. It does not execute submitted Python.

All four are versioned contracts registered in the existing SQLite
orchestrator. The orchestrator freezes plans before execution and records
operations and grades. The pilot rechecks contract, source and upstream
receipts, adapter generation, exact start/complete trace, output schema and
grade before sealing each handoff. A receipt binds the logical action ID,
attempt, input source, upstream receipts, plan, grade and output digest. It
adds a receipt and audit event in one transaction; receipt rows reject updates
and deletes. Restart first reconciles an already completed task; an expired
lease gets a bounded retry under the same logical ID. Internal evidence checks
permit the next synthetic stage, but no result is marked owner-accepted.

This demonstrates one local synthetic workflow, not production isolation,
signed provenance, authenticated audit storage, or exactly-once external
effects. A database administrator can still replace the SQLite file. No real
credential broker, three-layer memory/context service, production drift loop,
or improvement-proposal path is enabled. The pilot does not change release CI,
the public dashboard, existing routes, or data migrations.
