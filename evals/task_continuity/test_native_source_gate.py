"""Optional real loopback coverage for Git-authoritative continuity."""
import os
from pathlib import Path
import unittest

from native_source_gate import smoke


BINARY = os.environ.get("AI_MEMORY_NATIVE_SOURCE_GATE_BINARY")


@unittest.skipUnless(BINARY, "set AI_MEMORY_NATIVE_SOURCE_GATE_BINARY to a trusted stock binary")
class NativeSourceGate(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cases = smoke(Path(BINARY))["cases"]

    def test_changed_decision(self):
        self.assertEqual(self.cases["changed-decision"]["verified_wiki_copy"], "decisions/002.md")

    def test_older_decision_still_applies(self):
        self.assertEqual(self.cases["older-still-applies"]["verified_wiki_copy"], "decisions/001.md")

    def test_missing_source_does_not_choose_history(self):
        case = self.cases["missing-source"]
        self.assertTrue(case["historical_body_available"])
        self.assertIsNone(case["stock_git_next_step"])

    def test_drifted_copy_is_not_verified(self):
        case = self.cases["wiki-body-drift"]
        self.assertEqual(case["stock_git_next_step"], "New sequence rule.")
        self.assertIsNone(case["verified_wiki_copy"])


if __name__ == "__main__":
    unittest.main()
