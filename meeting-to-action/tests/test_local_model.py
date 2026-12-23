import unittest
from unittest.mock import patch

from chain import extract_items, local_transport
from local_model import require_local_model


class LocalModelTests(unittest.TestCase):
    def test_local_tags_are_accepted(self):
        self.assertEqual(require_local_model("qwen2.5:3b"), "qwen2.5:3b")
        self.assertEqual(require_local_model("gpt-oss:120b"), "gpt-oss:120b")

    def test_cloud_and_remote_tags_are_rejected(self):
        for tag in ("qwen2.5:cloud", "gpt-oss:120b-cloud", "https://example.invalid/model", "library/qwen"):
            with self.subTest(tag=tag):
                with self.assertRaisesRegex(ValueError, "Cloud or remote"):
                    require_local_model(tag)

    def test_live_extract_rejects_cloud_model_without_calling_ollama(self):
        with patch("chain.build_opener") as opener:
            with self.assertRaisesRegex(ValueError, "Cloud or remote"):
                extract_items("Maya: hello", [], {}, "gpt-oss:cloud")
            with self.assertRaisesRegex(ValueError, "Cloud or remote"):
                local_transport(None, "qwen2.5:cloud", {})
            opener.assert_not_called()


if __name__ == "__main__":
    unittest.main()
