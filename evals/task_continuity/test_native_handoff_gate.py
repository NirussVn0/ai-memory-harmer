"""Optional actual native transport, synthetic receiver coverage."""
import os
from pathlib import Path
import unittest

from native_handoff_gate import CASES, run_case


BINARY = os.environ.get("AI_MEMORY_NATIVE_HANDOFF_BINARY")


@unittest.skipUnless(BINARY, "set AI_MEMORY_NATIVE_HANDOFF_BINARY to a trusted stock binary")
class NativeHandoffGate(unittest.TestCase):
    def check_case(self, name):
        result = run_case(Path(BINARY).resolve(strict=True), name)
        self.assertEqual((result["source"], result["next_step"]), CASES[name])
        self.assertEqual(result["distinct_server_processes"], 3)
        for evidence in ("wrong_owner_refused", "one_claim",
                         "retry_empty_after_restart", "history_preserved"):
            self.assertTrue(result[evidence], evidence)

    def test_changed_decision(self):
        self.check_case("changed")

    def test_older_decision_still_applies(self):
        self.check_case("older-active")

    def test_missing_authority_blocks(self):
        self.check_case("missing")


if __name__ == "__main__":
    unittest.main()
