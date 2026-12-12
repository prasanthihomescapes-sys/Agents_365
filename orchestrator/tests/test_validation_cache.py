import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import jsonschema
from jsonschema.exceptions import SchemaError

from core import Contract, Orchestrator, Registry, encode, fingerprint
from evals.gates import grade
from evals.golden_domains import CASES
from signal_bus import Client

SCHEMA = {
    "type": "object",
    "properties": {"value": {"type": "integer"}},
    "required": ["value"],
    "additionalProperties": False,
}

STRICT_SCHEMA = {
    "type": "object",
    "properties": {"value": {"type": "integer", "minimum": 100}},
    "required": ["value"],
    "additionalProperties": False,
}


class ValidationCacheTests(unittest.TestCase):
    def test_registry_precompiles_validators_and_rejects_invalid_schemas(self):
        reg = Registry()
        contract = Contract("alpha", "1", ("test",), SCHEMA, SCHEMA, "1", "exact")
        reg.register(contract, lambda p: dict(p), lambda p, out: {"passed": p == out})

        self.assertIn(contract.identity, reg.validators)
        in_v, out_v = reg.validators[contract.identity]
        self.assertTrue(hasattr(in_v, "validate"))
        self.assertTrue(hasattr(out_v, "validate"))
        self.assertIs(reg.output_validator(contract.identity), out_v)

        # Contract.manifest() stays serializable and free of validator objects.
        manifest = contract.manifest()
        self.assertEqual(set(manifest.keys()), {
            "name", "version", "kinds", "input_schema", "output_schema",
            "rubric_version", "success_metric", "effects", "max_seconds",
            "max_attempts", "steps",
        })
        self.assertIsInstance(encode(manifest), str)

        # Invalid input or output schemas fail at registration time.
        bad_schema = {"type": "not-a-valid-json-schema-type"}
        with self.assertRaises(SchemaError):
            reg.register(
                Contract("bad-in", "1", ("test",), bad_schema, SCHEMA, "1", "x"),
                lambda p: p,
                lambda p, o: {"passed": True},
            )
        self.assertNotIn("bad-in@1", reg.entries)

        with self.assertRaises(SchemaError):
            reg.register(
                Contract("bad-out", "1", ("test",), SCHEMA, bad_schema, "1", "x"),
                lambda p: p,
                lambda p, o: {"passed": True},
            )
        self.assertNotIn("bad-out@1", reg.entries)

    def test_publish_and_run_one_executes_exactly_two_validation_calls(self):
        domain, kind, payload, _ = CASES["life-management"]
        with tempfile.TemporaryDirectory() as tmp:
            client = Client(tmp, "count-test", "enterprise")
            try:
                o = client.domains[domain]
                contract = o.registry.entries["life-management@1"][0]
                in_calls = []
                out_calls = []
                uncompiled_calls = []

                orig_validate = jsonschema.Draft202012Validator.validate
                orig_fn = jsonschema.validate

                def spy_compiled(validator_self, instance, *args, **kwargs):
                    if validator_self.schema is contract.input_schema:
                        in_calls.append(instance)
                    elif validator_self.schema is contract.output_schema:
                        out_calls.append(instance)
                    return orig_validate(validator_self, instance, *args, **kwargs)

                def spy_uncompiled(instance, schema, *args, **kwargs):
                    uncompiled_calls.append(schema)
                    return orig_fn(instance, schema, *args, **kwargs)

                with patch.object(jsonschema.Draft202012Validator, "validate", spy_compiled), \
                     patch("evals.gates.validate", spy_uncompiled):
                    task_id = client.publish(domain, "fixture", "occ-1", kind, payload)
                    self.assertEqual(o.run_one(), task_id)

                self.assertEqual(o.get(task_id)["status"], "review")
                self.assertEqual(len(uncompiled_calls), 0)
                self.assertEqual(len(in_calls), 1)
                self.assertEqual(len(out_calls), 1)
            finally:
                client.close()

    def test_recover_and_direct_dispatch_revalidate_with_precompiled_validator(self):
        domain, kind, payload, _ = CASES["life-management"]
        with tempfile.TemporaryDirectory() as tmp:
            client = Client(tmp, "recover-test", "enterprise")
            try:
                o = client.domains[domain]
                sid = fingerprint([domain, "fixture", "crash-occ", kind])
                encoded = encode(payload)
                with o.tx():
                    o.db.execute(
                        "INSERT INTO signals VALUES (?,?,?,?,?,?,NULL,?)",
                        (sid, "fixture", "crash-occ", fingerprint(payload), kind, encoded, 1.0),
                    )
                in_calls = []
                orig_validate = jsonschema.Draft202012Validator.validate

                def spy_compiled(validator_self, instance, *args, **kwargs):
                    in_calls.append(validator_self.schema)
                    return orig_validate(validator_self, instance, *args, **kwargs)

                with patch.object(jsonschema.Draft202012Validator, "validate", spy_compiled):
                    client.recover()

                # recover() calls dispatch() without a verified token -> runs compiled input validation once.
                self.assertEqual(len(in_calls), 1)
                row = o.db.execute("SELECT task_id FROM signals WHERE id=?", (sid,)).fetchone()
                self.assertIsNotNone(row["task_id"])

                # Corrupted/invalid undispatched signal is rejected on recover().
                bad_sid = fingerprint([domain, "fixture", "bad-occ", kind])
                bad_payload = {"as_of": "not-a-date", "tasks": []}
                with o.tx():
                    o.db.execute(
                        "INSERT INTO signals VALUES (?,?,?,?,?,?,NULL,?)",
                        (bad_sid, "fixture", "bad-occ", fingerprint(bad_payload), kind, encode(bad_payload), 1.0),
                    )
                with self.assertRaises(ValueError):
                    client.recover()
            finally:
                client.close()

    def test_schema_change_between_submit_and_run_one_forces_revalidation(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "state.db"
            handler_calls = []
            reg = Registry()
            reg.register(
                Contract("alpha", "1", ("test",), SCHEMA, SCHEMA, "1", "exact"),
                lambda p: (handler_calls.append(p) or dict(p)),
                lambda p, out: {"passed": p == out},
            )
            o = Orchestrator(db_path, "client-a", reg)
            try:
                task_id = o.submit("test", {"value": 5}, "k1")
                self.assertIn(task_id, o._validation_attestations)

                # Mutate the registered contract's input_schema before run_one.
                del reg.entries["alpha@1"]
                del reg.validators["alpha@1"]
                reg.register(
                    Contract("alpha", "1", ("test",), STRICT_SCHEMA, SCHEMA, "1", "exact"),
                    lambda p: (handler_calls.append(p) or dict(p)),
                    lambda p, out: {"passed": p == out},
                )

                self.assertEqual(o.run_one(), task_id)
                row = o.get(task_id)
                self.assertEqual(row["status"], "blocked")
                self.assertEqual(row["error"], "AdapterStopped")
                self.assertEqual(handler_calls, [])
            finally:
                o.db.close()

    def test_restarted_orchestrator_without_attestation_revalidates(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "state.db"
            reg1 = Registry()
            reg1.register(
                Contract("alpha", "1", ("test",), SCHEMA, SCHEMA, "1", "exact"),
                lambda p: dict(p),
                lambda p, out: {"passed": p == out},
            )
            o1 = Orchestrator(db_path, "client-a", reg1)
            try:
                task_id = o1.submit("test", {"value": 5}, "k1")
            finally:
                o1.db.close()

            # Restart with a stricter contract schema and fresh in-memory state.
            handler_calls = []
            reg2 = Registry()
            reg2.register(
                Contract("alpha", "1", ("test",), STRICT_SCHEMA, SCHEMA, "1", "exact"),
                lambda p: (handler_calls.append(p) or dict(p)),
                lambda p, out: {"passed": p == out},
            )
            o2 = Orchestrator(db_path, "client-a", reg2)
            try:
                self.assertEqual(o2.run_one(), task_id)
                self.assertEqual(o2.get(task_id)["status"], "blocked")
                self.assertEqual(handler_calls, [])
            finally:
                o2.db.close()

    def test_disable_adapter_after_submit_still_blocks_in_run_one(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "state.db"
            handler_calls = []
            reg = Registry()
            reg.register(
                Contract("alpha", "1", ("test",), SCHEMA, SCHEMA, "1", "exact"),
                lambda p: (handler_calls.append(p) or dict(p)),
                lambda p, out: {"passed": p == out},
            )
            o = Orchestrator(db_path, "client-a", reg)
            try:
                task_id = o.submit("test", {"value": 42}, "k1")
                self.assertIn(task_id, o._validation_attestations)
                o.set_adapter("alpha@1", False, "owner", "emergency stop")
                self.assertEqual(o.run_one(), task_id)
                self.assertEqual(o.get(task_id)["status"], "blocked")
                self.assertEqual(handler_calls, [])
            finally:
                o.db.close()

    def test_standalone_grade_fallback_without_output_validator(self):
        contract = Contract("alpha", "1", ("test",), SCHEMA, SCHEMA, "1", "exact")
        plan = {"steps": ["execute"]}
        actual = [{"step": "execute", "phase": "started"}, {"step": "execute", "phase": "completed"}]

        ok = grade(contract, plan, actual, {"value": 1}, {"value": 1}, lambda p, o: {"passed": p == o})
        self.assertTrue(ok["passed"])
        self.assertTrue(ok["checks"]["output_schema"])

        bad = grade(contract, plan, actual, {"value": 1}, {"value": "wrong"}, lambda p, o: {"passed": True})
        self.assertFalse(bad["passed"])
        self.assertFalse(bad["checks"]["output_schema"])


if __name__ == "__main__":
    unittest.main()
