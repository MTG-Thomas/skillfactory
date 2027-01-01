"""Loader: markdown case files. id = filename stem, input = file text."""
from __future__ import annotations

from pathlib import Path

from skillopt.datasets.base import SplitDataLoader


# The proof corpus stores these grader fixtures alongside training prompts.
_GRADER_EXAMPLES = {"good-example.md", "bad-example.md"}


def _normalize_item(path: Path) -> dict:
    stem = path.stem
    prefix = stem.split("-")[0] if "-" in stem else "misc"
    return {
        "id": stem,
        "input": path.read_text(encoding="utf-8"),
        "task_type": prefix,
    }


class IncidentRCALoader(SplitDataLoader):
    def load_split_items(self, split_path: str) -> list[dict]:
        directory = Path(split_path)
        training = directory.name == "train"
        # Evaluation can use a val -> validation alias. Training must stay local
        # to the corpus so a link cannot bring in answers or held-out prompts.
        if training and (directory.parent.is_symlink() or directory.is_symlink()):
            return []
        return [
            _normalize_item(p)
            for p in sorted(directory.glob("*.md"))
            if p.name not in _GRADER_EXAMPLES
            and not (training and p.is_symlink())
            and p.is_file()
        ]

    def load_raw_items(self, data_path: str) -> list[dict]:
        # Raw items can be re-split for training. Keep held-out cases separate.
        return self.load_split_items(str(Path(data_path) / "train"))
