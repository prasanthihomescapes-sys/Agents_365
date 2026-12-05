import unittest

from studio_literal_builder import edit_plan, rewrite


class LiteralBuilderTests(unittest.TestCase):
    def test_only_the_literal_is_replaced_and_never_executed(self):
        raw = ("raise RuntimeError('not executed')\n"
               "LABEL: 'é' = \"review\"  # retained\n").encode()
        edit = {"path": "studio_app.py", "name": "LABEL", "previous": "review",
                "replacement": "reviewer's candidate"}
        before, after = rewrite(raw, edit)
        self.assertEqual(after, before.replace('"review"', '"reviewer\'s candidate"', 1))

    def test_stale_dynamic_duplicate_or_chained_assignment_fail(self):
        edit = {"name": "LABEL", "previous": "review", "replacement": "candidate"}
        cases = [b'LABEL = "old"\n', b'LABEL = render()\n',
                 b'LABEL = "review"\nLABEL = "review"\n', b'LABEL = OTHER = "review"\n']
        for raw in cases:
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                rewrite(raw, edit)

    def test_plan_rejects_out_of_scope_file_and_type_change(self):
        edit = {"path": "studio_app.py", "name": "LABEL", "previous": "review", "replacement": "candidate"}
        ref = {"path": "studio_app.py", "state": "tracked_at_base", "blob_oid": "a" * 40}
        contract = {"context": {"authority": {"allow_paths": ["studio_app.py"]},
                                "evidence": {"base_source_refs": [ref]}}}
        self.assertEqual(edit_plan(edit, contract)["blob_oid"], ref["blob_oid"])
        for change in ({"path": "other.py"}, {"replacement": False}, {"replacement": "bad\nvalue"}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                edit_plan({**edit, **change}, contract)
