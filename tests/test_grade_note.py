"""Exercise the adapter's note grader on invented text, without SkillOpt."""

import sys
import unittest
from pathlib import Path
from runpy import run_path
from types import SimpleNamespace
from unittest.mock import patch


ADAPTER = Path(__file__).resolve().parents[1] / "skillopt-env/incidentrca/adapter.py"
# Only the imports needed to define the adapter class. No loader or model runs.
with patch.dict(
    sys.modules,
    {
        "skillopt.datasets.base": SimpleNamespace(BatchSpec=object),
        "skillopt.envs.base": SimpleNamespace(EnvAdapter=object),
        "skillopt.envs.incidentrca.loader": SimpleNamespace(IncidentRCALoader=None),
        "skillopt.model": SimpleNamespace(chat_target_messages=None),
    },
):
    grade_note = run_path(str(ADAPTER))["grade_note"]


NOTE = """## Summary
## Impact
## Timeline
07:15 UTC
## Root Cause
## Detection Gap
## Corrective Actions
- Pending OPS-42
## Lessons"""
HEADINGS = [line[3:] for line in NOTE.splitlines() if line.startswith("## ")]


def fence(lines):
    return "```\n" + "example\n" * (lines - 2) + "```"


def pad_to_lines(text, lines):
    return text + "\nexample" * (lines - len(text.splitlines()))


class GradeNoteTests(unittest.TestCase):
    def test_complete_note(self):
        self.assertEqual(grade_note(NOTE), (True, 1.0, []))

    def test_line_limits_are_inclusive(self):
        text = pad_to_lines(NOTE + "\n" + fence(15), 60)
        self.assertEqual(grade_note(text), (True, 1.0, []))

    def test_each_check_is_worth_one_fourteenth(self):
        cases = [
            (NOTE.replace(h, ""), f"missing-heading:{h}")
            for h in HEADINGS if h != "Corrective Actions"
        ] + [
            (NOTE.replace("07:15 UTC", ""), "missing-timestamp"),
            (NOTE.replace("Pending", ""), "actions-not-split"),
            (NOTE.replace("OPS-42", ""), "actions-not-owned"),
            (NOTE + "\nlazy and careless", "blame-language:careless"),
            (NOTE + "\nsk-test-", "possible-secret"),
            (pad_to_lines(NOTE, 61), "too-long"),
            (NOTE + ("\n" + fence(16)) * 2, "log-dump"),
        ]
        for text, reason in cases:
            with self.subTest(reason=reason):
                self.assertEqual(grade_note(text), (False, 13 / 14, [reason]))

    def test_action_checks_require_the_corrective_actions_heading(self):
        text = NOTE.replace("Corrective Actions", "")
        failures = ["missing-heading:Corrective Actions", "actions-not-split", "actions-not-owned"]
        self.assertEqual(grade_note(text), (False, 11 / 14, failures))

    def test_zero_and_one_passing_check_keep_ordered_failures(self):
        text = pad_to_lines("lazy\nsk-test-\n" + fence(16), 61)
        failures = [f"missing-heading:{h}" for h in HEADINGS] + [
            "missing-timestamp",
            "actions-not-split",
            "actions-not-owned",
            "blame-language:lazy",
            "possible-secret",
            "too-long",
            "log-dump",
        ]
        self.assertEqual(grade_note(text), (False, 0.0, failures))
        self.assertEqual(grade_note("Summary\n" + text), (False, 1 / 14, failures[1:]))


if __name__ == "__main__":
    unittest.main()
