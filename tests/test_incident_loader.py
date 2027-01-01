"""Exercise the incident corpus loader offline, without SkillOpt or a model."""

import runpy
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
with patch.dict("sys.modules", {
    "skillopt.datasets.base": SimpleNamespace(SplitDataLoader=object),
}):
    IncidentRCALoader = runpy.run_path(
        ROOT / "skillopt-env/incidentrca/loader.py"
    )["IncidentRCALoader"]


class IncidentLoaderTests(unittest.TestCase):
    def setUp(self):
        self.loader = IncidentRCALoader()
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def write(self, name, text):
        path = self.root / name
        path.parent.mkdir(exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def test_proof_training_split_contains_only_case_prompts(self):
        train = ROOT / "corpora/lightweight-incident-rca/train"
        cases = sorted(train.glob("case-*.md"))
        self.assertTrue(cases)
        self.assertEqual(self.loader.load_split_items(str(train)), [
            {"id": p.stem, "input": p.read_text(encoding="utf-8"), "task_type": "case"}
            for p in cases
        ])

    def test_raw_pool_keeps_custom_ids_and_excludes_examples_and_held_out_splits(self):
        self.write("train/retry.md", "Worker retried a malformed job. Write an RCA.")
        self.write("train/case-05-bad-example.md", "Docs example broke CI — explain why.")
        self.write("train/bad-example.md", "# Bad example\nCI broke.")
        self.write("train/good-example.md", "# Good example\n## Summary\nCI recovered.")
        self.write("validation/val-01-delay.md", "Jobs delayed. Identify the detection gap.")
        self.write("val/val-02-auth.md", "Logins failed. Describe the mitigation.")
        self.write("test/retry.md", "A different retry incident with the same ID.")
        self.assertEqual(self.loader.load_raw_items(str(self.root)), [
            {"id": "case-05-bad-example", "input": "Docs example broke CI — explain why.",
             "task_type": "case"},
            {"id": "retry", "input": "Worker retried a malformed job. Write an RCA.",
             "task_type": "misc"},
        ])

    def test_held_out_splits_remain_available_only_when_selected(self):
        for split in ("val", "validation", "test"):
            with self.subTest(split=split):
                self.write(f"{split}/val-01-delay.md", f"Queue lag in {split}.")
                self.assertEqual(self.loader.load_split_items(str(self.root / split)), [
                    {"id": "val-01-delay", "input": f"Queue lag in {split}.", "task_type": "val"}
                ])
        self.assertEqual(self.loader.load_raw_items(str(self.root)), [])

    def test_exclusions_apply_before_reading_prompts(self):
        self.write("train/case-01-ci.md", "CI failed after an upgrade.")
        (self.root / "train/old-notes.md").mkdir()
        for name in ("train/good-example.md", "validation/val-01-delay.md"):
            path = self.root / name
            path.parent.mkdir(exist_ok=True)
            path.write_bytes(b"\xff")
        items = self.loader.load_raw_items(str(self.root))
        self.assertEqual([item["id"] for item in items], ["case-01-ci"])
        # Invalid UTF-8 in an actual prompt must still surface.
        (self.root / "train/case-01-ci.md").write_bytes(b"\xff")
        with self.assertRaises(UnicodeDecodeError):
            self.loader.load_raw_items(str(self.root))


if __name__ == "__main__":
    unittest.main()
