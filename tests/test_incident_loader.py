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
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def test_proof_training_split_excludes_grader_examples(self):
        train = ROOT / "corpora/lightweight-incident-rca/train"
        files = {p.name for p in train.glob("*.md") if not p.is_symlink() and p.is_file()}
        prompts = [train / name for name in sorted(files - {"good-example.md", "bad-example.md"})]
        self.assertTrue(prompts)
        items = self.loader.load_split_items(str(train))
        self.assertEqual([item["id"] for item in items], [p.stem for p in prompts])
        self.assertEqual([item["input"] for item in items],
                         [p.read_text(encoding="utf-8") for p in prompts])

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

    def test_training_ignores_links_to_held_out_cases_and_grader_answers(self):
        self.write("train/retry.md", "Worker retried a malformed job.")
        self.write("train/good-example.md", "Example answer.")
        self.write("validation/lag.md", "Held-out queue delay.")
        train = self.root / "train"
        (train / "linked.md").symlink_to("../validation/lag.md")
        (train / "answer.md").symlink_to("good-example.md")
        expected = [{"id": "retry", "input": "Worker retried a malformed job.",
                     "task_type": "misc"}]
        self.assertEqual(self.loader.load_raw_items(str(self.root)), expected)
        self.assertEqual(self.loader.load_split_items(str(train)), expected)

    def test_linked_train_directory_cannot_import_validation(self):
        self.write("validation/lag.md", "Held-out queue delay.")
        train = self.root / "train"
        train.symlink_to("validation", target_is_directory=True)
        self.assertEqual(self.loader.load_raw_items(str(self.root)), [])
        self.assertEqual(self.loader.load_split_items(str(train)), [])
        # An explicitly selected evaluation alias can still point to validation.
        val = self.root / "val"
        val.symlink_to("validation", target_is_directory=True)
        self.assertEqual(self.loader.load_split_items(str(val)), [
            {"id": "lag", "input": "Held-out queue delay.", "task_type": "misc"}
        ])

    def test_raw_pool_ignores_a_linked_corpus_root(self):
        self.write("corpus/train/retry.md", "Worker retried a malformed job.")
        alias = self.root / "alias"
        alias.symlink_to("corpus", target_is_directory=True)
        self.assertEqual(self.loader.load_raw_items(str(alias)), [])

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
