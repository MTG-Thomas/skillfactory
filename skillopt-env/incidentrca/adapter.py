"""Incident-RCA adapter: rollout under skill, deterministic reward.

Reward follows the checks in SkillFactory scripts/grade-incident-rca.ps1:
7 headings, timestamps, action split + ownership, blameless, concise,
no secrets/log-dumps. hard = all checks pass; soft = fraction passing.
Reflection uses the shared default (no override).
"""
from __future__ import annotations

import os
import re
from concurrent.futures import ThreadPoolExecutor, as_completed

from skillopt.datasets.base import BatchSpec
from skillopt.envs.base import EnvAdapter
from skillopt.envs.incidentrca.loader import IncidentRCALoader
from skillopt.model import chat_target_messages

HEADINGS = (
    "Summary",
    "Impact",
    "Timeline",
    "Root Cause",
    "Detection Gap",
    "Corrective Actions",
    "Lessons",
)
_BLAME = ("blame", "stupid", "careless", "lazy", "incompetent", r"\bfault of\b")
_SECRET = r"ghp_[A-Za-z0-9]+|sk-(live|test)-|xox[bap]-|-----BEGIN .*PRIVATE KEY"
_TS = r"\d{4}-\d{2}-\d{2}|\d{1,2}:\d{2}\s*(EDT|EST|UTC)|2026-"
_FENCE = re.compile(r"```[\s\S]*?```")
_LIST_MARKER = r"(?:[-+*]|\d+[.)])\s+"
_SEPARATOR = r"(?:[:–—]|-\s+)"
_SECTION = re.compile(
    rf"(?i)^(?:#{{1,6}}\s*)?[*`]*({'|'.join(HEADINGS)}|Lessons Learned)"
    rf"[*`]*\s*(?:{_SEPARATOR}[*`]*(.*))?$"
)
_STATUS = r"\b(?:completed|pending|deferred)\b"
_STATUS_HEADING = rf"(?i)^#{{1,6}}\s+[*`]*(?:intentionally\s+)?{_STATUS}(?:\s+actions)?[*`]*\s*(?:{_SEPARATOR}|$)"

# Parentheses need an identifier, link or numerical condition. Numbered
# references and docs paths count anywhere on the action line.
_KIND = r"(?<!\bno\s)\b(?:runbook|alert|monitor|DLQ|gate)\b"
_NON_TARGET = rf"(?:{_STATUS}|TBD|none|unknown)"
_NAME = rf"(?:`(?!{_NON_TARGET}`)[^`\s]+`|\b\w+[-_./][\w./-]*\w\b)"
_TARGET = re.compile(
    rf"(?i){_KIND}(?:\s+(?:on|for|when|if)\s+|\s*:\s*)"
    r"(`[^`\s][^`]*`|\w+(?:[./-]\w+|\s+\w+)*)"
)
# Allow one level of function arguments before a numeric comparison.
_CONDITION = r"(?:[^()]|\([^()]*\))*[<>=≤≥]=?\s*\d[^)]*"
_DETAIL = rf"\s*\(\s*(?:(?=[\w./-]*[a-z`]){_NAME}|https?://[^\s)]+|{_CONDITION})\s*\)"
_LINK = rf"(?:\[[^\]]*{_KIND}[^\]]*\]|{_KIND}\s*[:(]?\s*\[[^\]]+\])\([^\s)]+\)"
_OWNED = (
    r"(?i)\b(?:PR\s*#\d+|OPS-\d+|docs/[\w./-]*\w)\b"
    rf"|{_NAME}\s+{_KIND}|{_KIND}\s+{_NAME}"
    rf"|{_KIND}{_DETAIL}|{_LINK}"
)


def _has_owner(line: str) -> bool:
    if re.search(_OWNED, line):
        return True
    # Evaluate the complete target, so "pending jobs" differs from "Pending (TBD)".
    return any(
        not re.fullmatch(_NON_TARGET, value.strip("`").strip(), re.I)
        for value in _TARGET.findall(line)
    )


def _corrective_actions(text: str) -> list[str]:
    """Keep inline or multiline actions, including their status subheadings."""
    body = []
    in_actions = False
    fence = None
    for line in text.splitlines():
        line = line.strip()
        # Close only at the opening quote depth, with the same or a longer fence.
        if fence:
            end = re.fullmatch(r"((?:>\s*)*)(`+|~+)", line)
            if end and end[1].count(">") == quote_depth and end[2].startswith(fence):
                fence = None
            continue
        line = re.sub("^" + _LIST_MARKER, "", line)
        if marker := re.match(rf"((?:>\s*)*)(?:{_LIST_MARKER})?(`{{3,}}|~{{3,}})", line):
            quote_depth, fence = marker[1].count(">"), marker[2]
            continue
        section = _SECTION.match(line)
        if section:
            in_actions = section[1].lower() == "corrective actions"
            line = section[2] or ""
        elif re.match(r"^#{1,6}\s", line) and not re.match(_STATUS_HEADING, line):
            in_actions = False
        if in_actions:
            body.append(_FENCE.sub(" ", line))
    return body


def grade_note(text: str) -> tuple[bool, float, list[str]]:
    """Return whether all checks passed, the fraction passing, and ordered failures."""
    # Each check contributes one result, either None for a pass or its failure label.
    checks: list[str | None] = []
    for h in HEADINGS:
        found = re.search(rf"(?im)^\s*(#{{1,4}}\s*)?.*\b{h}\b.*$", text)
        checks.append(None if found else f"missing-heading:{h}")

    actions = _corrective_actions(text)
    actions_split = any(re.search(_STATUS, line, re.I) for line in actions)
    actions_owned = any(_has_owner(line) for line in actions)
    blame = next((b for b in _BLAME if re.search(rf"(?i){b}", text)), None)
    log_dump = any(
        len(m.group(0).split("\n")) > 15
        for m in _FENCE.finditer(text)
    )
    checks.extend(
        [
            None if re.search(_TS, text) else "missing-timestamp",
            None if actions_split else "actions-not-split",
            None if actions_owned else "actions-not-owned",
            f"blame-language:{blame}" if blame is not None else None,
            "possible-secret" if re.search(_SECRET, text) else None,
            "too-long" if len(text.splitlines()) > 60 else None,
            "log-dump" if log_dump else None,
        ]
    )
    fails = [reason for reason in checks if reason is not None]
    return not fails, checks.count(None) / len(checks), fails


SYSTEM_TMPL = (
    "Follow this skill exactly. Reply with ONLY the incident note text, "
    "do not create files.\n\n{skill}\n"
)


class IncidentRCAAdapter(EnvAdapter):
    def __init__(
        self,
        split_dir: str = "",
        data_path: str = "",
        split_mode: str = "split_dir",
        seed: int = 42,
        limit: int = 0,
        workers: int = 4,
        max_completion_tokens: int = 2048,
        analyst_workers: int = 4,
        failure_only: bool = False,
        minibatch_size: int = 8,
        edit_budget: int = 4,
        **kwargs,
    ) -> None:
        self.workers = workers
        self.max_completion_tokens = int(max_completion_tokens)
        self.analyst_workers = analyst_workers
        self.failure_only = failure_only
        self.minibatch_size = minibatch_size
        self.edit_budget = edit_budget
        self.dataloader = IncidentRCALoader(
            split_dir=split_dir,
            data_path=data_path,
            split_mode=split_mode,
            seed=seed,
            limit=limit,
        )

    def setup(self, cfg: dict) -> None:
        super().setup(cfg)
        self.dataloader.setup(cfg)

    def get_dataloader(self):
        return self.dataloader

    def build_env_from_batch(self, batch: BatchSpec, **kwargs):
        return list(batch.payload or [])

    def build_train_env(self, batch_size: int, seed: int, **kwargs):
        batch = self.dataloader.build_train_batch(
            batch_size=batch_size, seed=seed, **kwargs
        )
        return self.build_env_from_batch(batch, **kwargs)

    def build_eval_env(self, env_num: int, split: str, seed: int, **kwargs):
        batch = self.dataloader.build_eval_batch(
            env_num=env_num, split=split, seed=seed, **kwargs
        )
        return self.build_env_from_batch(batch, **kwargs)

    def _run_one(self, item: dict, skill_content: str, pred_dir: str) -> dict:
        messages = [
            {"role": "system", "content": SYSTEM_TMPL.format(skill=skill_content)},
            {"role": "user", "content": item["input"]},
        ]
        text, _ = chat_target_messages(
            messages, max_completion_tokens=self.max_completion_tokens
        )
        text = str(text)
        with open(os.path.join(pred_dir, f"{item['id']}.md"), "w", encoding="utf-8") as f:
            f.write(text)
        ok, soft, fails = grade_note(text)
        return {
            "id": str(item["id"]),
            "hard": 1 if ok else 0,
            "soft": soft,
            "task_type": item.get("task_type", "misc"),
            "fails": fails,
        }

    def rollout(self, env_manager, skill_content: str, out_dir: str, **kwargs):
        pred_dir = os.path.join(out_dir, "predictions")
        os.makedirs(pred_dir, exist_ok=True)
        results: list[dict] = []
        with ThreadPoolExecutor(max_workers=self.workers) as pool:
            futs = {
                pool.submit(self._run_one, item, skill_content, pred_dir): item
                for item in env_manager
            }
            for fut in as_completed(futs):
                results.append(fut.result())
        return results

    def get_task_types(self):
        return ["case", "val"]
