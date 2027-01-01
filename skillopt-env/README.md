# Provenance

`incidentrca/` + `configs/default.yaml` are SkillFactory-owned files,
mirrored into a microsoft/SkillOpt checkout at:
- skillopt/envs/incidentrca/ (adapter.py, loader.py, __init__.py)
- configs/incidentrca/default.yaml
- scripts/train.py: registration block appended after swebench entry.

Reward parity verified 2026-09-16: Python grade_note == grade-incident-rca.ps1
on good-example (PASS), bad-example (FAIL 10), skill-spark.t1 (PASS),
baseline-spark.t3 (FAIL 1). See tmp-upstream/parity-check.out (scratch).

## Offline grader checks

Run `python3 -m unittest discover -s tests -v` from the repository root with
`pwsh` installed. The tests use synthetic notes and stub the SkillOpt imports.
They compare the PowerShell result and exit code with Python's `grade_note`
and check the soft score without a provider or corpus.

Both action checks look inside `Corrective Actions` only. Include a status
(`completed`, `pending` or `deferred`) and an artifact reference such as
`PR #7`, `OPS-42`, `docs/jobs.md`, `queue-age alert` or `monitor for job delay`.
This is a section-level shape check. It cannot verify the artifact's state
or establish that every action has an owner.

## Endpoint correction (2026-09-16, from https://opencode.ai/docs/go/)
Muse Spark serves ONLY /v1/responses, not /v1/chat/completions, so
SkillOpt openai_compatible backend cannot drive it directly (500s).
Train on deepseek-v4-flash via chat/completions (proven direct OK);
keep jcode-main + spark as the independent cross-model check.
Bonus: flash has 0-day retention; spark-contributor trains on prompts.
## Session header (2026-09-16)
opencode Go chat/completions 400s MissingSessionID without x-opencode-session. Scratch patch adds _session_headers to openai_compatible_backend._build_client (env OPENAI_COMPATIBLE_SESSION_ID or generated id, opencode hosts only). Upstream contribution candidate.
## Mirror fixes (2026-09-16)
train.py incidentrca registration had broken try/except nesting; repaired to sequential blocks in scratch checkout.
adapter now takes gradient/optimizer init params (analyst_workers, failure_only, minibatch_size, edit_budget) or base reflect crashes. Fixed in owned adapter and mirrored.
split/ is gitignored scratch: train = 4 train cases, val = 2 validation cases, test = empty. Rebuild from corpora.

## Incident case selection

`load_split_items` reads the selected directory's Markdown prompts in filename
order. It reserves `good-example.md` and `bad-example.md` for grader checks.
`load_raw_items` takes a corpus root and reads only its `train/` directory.
Both paths ignore symbolic links among training prompts. A missing `train/`,
a symlink at `train/` or a symlink at the corpus root yields no training items.
Use explicit splits for held-out evaluation. A `val/` link to `validation/`
still works for evaluation.

Run `python3 -m unittest discover -s tests -p test_incident_loader.py` from the
repository root to check selection offline with Python alone.

## Checking note scores locally

From the repository root, run `python -m unittest discover -s tests -p test_grade_note.py`.
The tests call `grade_note` with invented notes and require only Python.

Each of the seven headings and seven other checks contributes one point.
Python reports the fraction passed as `soft` and requires every check for a
hard pass. Earlier revisions divided by 13. Keep the grader revision with
each score when comparing runs.

The independent PowerShell grader has no partial score. The historical
comparisons above cover pass/fail and failure counts. PowerShell includes
the line count in `too-long` and matches time zones and secret patterns
case-insensitively. Python uses `too-long` alone and case-sensitive matching
for those patterns.
