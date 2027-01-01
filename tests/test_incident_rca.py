"""Offline parity checks. Run with python3 -m unittest discover -s tests (requires pwsh)."""

import json
import runpy
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
# Load the actual reward without installing SkillOpt or enabling rollout.
with patch.dict("sys.modules", {
    "skillopt.datasets.base": SimpleNamespace(BatchSpec=object),
    "skillopt.envs.base": SimpleNamespace(EnvAdapter=object),
    "skillopt.envs.incidentrca.loader": SimpleNamespace(IncidentRCALoader=None),
    "skillopt.model": SimpleNamespace(chat_target_messages=None),
}):
    grade_note = runpy.run_path(ROOT / "skillopt-env/incidentrca/adapter.py")["grade_note"]


def note(actions, gap="Signal absent.", lessons="## Lessons\nMeasure queue age."):
    return f"""## Summary
Worker stopped.
## Impact
Jobs delayed.
## Timeline
10:00 UTC
## Root Cause
Worker offline.
## Detection Gap
{gap}
{actions}
{lessons}"""


class ActionTests(unittest.TestCase):
    def check_note(self, text, *expected):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "synthetic.md"
            path.write_bytes(text.encode())
            process = subprocess.run(
                ["pwsh", "-NoProfile", "-NonInteractive", "-File",
                 ROOT / "scripts/grade-incident-rca.ps1", "-Path", path],
                text=True, capture_output=True, timeout=15,
            )
        self.assertEqual(process.stderr, "")
        result = json.loads(process.stdout)
        passed, soft, fails = grade_note(text)
        self.assertEqual((result["pass"], result["fails"]), (passed, fails))
        self.assertEqual(process.returncode, int(bool(expected)))
        self.assertEqual((passed, fails), (not expected, list(expected)))
        self.assertEqual(soft, (14 - len(expected)) / 14)

    def test_unrelated_evidence(self):
        actions = "## Corrective Actions\nPending: follow up."
        for gap in ("No alert", "Did not investigate", "See OPS-42 and PR #7."):
            with self.subTest(gap=gap):
                self.check_note(note(actions, gap), "actions-not-owned")
        for tail in ("## Lessons\nPR #7", "Lessons: PR #7", "**Lessons:** PR #7",
                     "- `Lessons`: See PR #7.", "- `Lessons` — See PR #7.",
                     "1. **Lessons** – See PR #7.", "Lessons - See PR #7.",
                     "Lessons Learned:\nPR #7", "## Appendix\nPR #7\n## Lessons",
                     "## Pending discussions\nPR #7\n## Lessons",
                     "## Pending-notes\nPR #7\n## Lessons"):
            with self.subTest(tail=tail):
                self.check_note(note(actions, lessons=tail), "actions-not-owned")

    def test_fenced_examples(self):
        for example in ("```\nPR #7\n```", "~~~text\nPR #7\n~~~",
                        "````md\n```\nPR #7\n```\n````", "Example: ```PR #7```",
                        "- ```text\n  PR #7\n  ```", "1. ~~~text\n   PR #7\n   ~~~"):
            with self.subTest(example=example):
                self.check_note(note(f"## Corrective Actions\nPending: follow up.\n{example}"),
                                "actions-not-owned")
        self.check_note(note("## Corrective Actions\n~~~\n## Lessons\n~~~~\nPending: PR #7."))
        self.check_note(note("## Corrective Actions\n- ```text\n  ## Lessons\n  ```\nPending: PR #7."))

    def test_quoted_fences(self):
        for example in ("> ```text\n> Completed: PR #7\n> ```",
                        "> > ~~~\n> > Pending: OPS-42\n> > ~~~",
                        "> - ```text\n>   Pending: PR #7\n>   ```",
                        "> ```text\n> > ```\n> Completed: PR #7\n> > ```\n> ```",
                        "> ```text\n> > ```\n> ```",
                        "> > ~~~\n> ~~~\n> > Pending: OPS-42\n> ~~~\n>> ~~~~",
                        "```\n> ```\nCompleted: PR #7\n> ```\n```"):
            actions = f"## Corrective Actions\nExample only:\n{example}"
            with self.subTest(example=example, real_action=False):
                self.check_note(note(actions), "actions-not-split", "actions-not-owned")
            with self.subTest(example=example, real_action=True):
                self.check_note(note(actions + "\nDeferred: OPS-51."))

    def test_missing_action_evidence(self):
        for text, expected in (
            (note("- Pending OPS-42"),
             ["missing-heading:Corrective Actions", "actions-not-split", "actions-not-owned"]),
            (note("## Corrective Actions\nPR #7", gap="Review completed."), ["actions-not-split"]),
            (note("## Corrective Actions\nUncompleted PR #7."), ["actions-not-split"]),
            (note("Discuss Corrective Actions in pending PR #7."),
             ["actions-not-split", "actions-not-owned"]),
            (note("Corrective Actions-related reading: Pending PR #7."),
             ["actions-not-split", "actions-not-owned"]),
            (note("## Corrective Actions", lessons="## Lessons\nPending: PR #7."),
             ["actions-not-split", "actions-not-owned"]),
        ):
            with self.subTest(text=text):
                self.check_note(text, *expected)

    def test_false_references(self):
        for action in ("Investigate.", "Improve monitoring.", "No alert.", "Add a gate.",
                       "No alert for delays.", "Alert: TBD.", "Gate (TBD).", "PR #", "docs/",
                       "Add a gate (pending).", "Add a gate (after lunch).",
                       "Gate (1.5).", "Gate (`pending`).", "Gate (`TBD`).", "Gate: Pending. Follow up.",
                       "Added alert (p95(latency)).", "Added alert (later). Retry if latency > 300 ms.",
                       "Add an alert (details TBD).", "Add a gate (after 1.5 hours).",
                       "Add a gate. Review timing (after lunch).",
                       "Add a gate. Review [timing](schedule.md).",
                       "Add a gate.\n- Review timing (after lunch).",
                       "XOPS-1 OPS-2x APR #3 mydocs/page"):
            with self.subTest(action=action):
                self.check_note(note(f"## Corrective Actions\nPending: {action}"), "actions-not-owned")

    def test_status_is_not_a_target(self):
        for status in ("Pending", "Completed", "Deferred", "Pending (TBD)",
                       "Pending (details TBD)", "`Pending` (details TBD)"):
            with self.subTest(status=status):
                self.check_note(note(f"## Corrective Actions\nGate: {status}."), "actions-not-owned")
        self.check_note(note("## Corrective Actions\nPending: Gate: TBD (details)."), "actions-not-owned")

    def test_owned(self):
        for action in ("Merged PR #7.", "Filed OPS-42.", "Updated docs/jobs.md.",
                       "Updated the `restart` runbook.", "Edited [runbook](jobs.md).",
                       "Added queue-age alert.", "Enabled monitor `job_lag`.",
                       "Set a monitor for job delay.", "Created DLQ: failed-jobs.",
                       "Added gate on worker readiness."):
            with self.subTest(action=action):
                self.check_note(note(f"## Corrective Actions\n### Completed\n- {action}"))
        self.check_note(note("**Corrective Actions:** Deferred: OPS-42.").replace("\n", "\r\n"))
        self.check_note(note("corrective actions\nPending: pr#7.", lessons="",
                             gap="Signal absent.\n## Lessons\nMeasure queue age."))

    def test_rubric_examples(self):
        for action in ("Updated [Worker restart runbook](https://example.org/runbooks/worker).",
                       "Updated runbook: [Worker restart](https://example.org/runbooks/worker).",
                       "Added an alert when queue age exceeds 5 minutes.",
                       "Added queue age alert (oldest job > 5 min).",
                       "Added alert (queue_age_seconds).", "Updated runbook (`restart`).",
                       "Updated runbook (https://example.org/queues).",
                       "Updated runbook ([Worker restart](jobs.md)).",
                       "Added monitor (worker.queue.age).", "Added alert (queue-age-p95).",
                       "Tracked gate (OPS-42).", "Added monitor (latency >= 300 ms).",
                       "Added alert (p95(latency) > 300 ms).",
                       "Monitor for pending jobs.", "Gate: Pending (TBD). Monitor for job delay.",
                       "Monitor: pending-jobs."):
            with self.subTest(action=action):
                self.check_note(note(f"## Corrective Actions\nCompleted: {action}"))

    def test_standard_shape(self):
        self.check_note("""- `Summary`: Worker stopped.
- `Impact`: Jobs delayed.
- `Timeline`: 10:00 UTC
- `Root Cause`: Worker offline.
- `Detection Gap`: Signal absent.
- `Corrective Actions`: Completed: Merged PR #7.
- `Lessons`: Measure queue age.""")

    def test_status_subheading(self):
        self.check_note(note("## Corrective Actions\n### Completed actions\n- Merged PR #7."))
        self.check_note(note("- `Corrective Actions` — Pending: PR #7."))

    def test_line_endings(self):
        text = note("## Corrective Actions\nCompleted: Merged PR #7.")
        for ending in ("\n", "\r\n", "\r"):
            with self.subTest(ending=ending):
                self.check_note(text.replace("\n", ending))
