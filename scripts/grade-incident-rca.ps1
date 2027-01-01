<#
Deterministic grader for lightweight-incident-rca notes.
Usage: ./scripts/grade-incident-rca.ps1 -Path <candidate.md>
Emits JSON to stdout; exit 0 = pass, 1 = fail. No LLM, no network.
Checks mirror SKILL.md: 7 headings, timestamps, detection gap separate,
owned actions, blameless, concise, no secrets/log-dumps.
#>
param([Parameter(Mandatory=$true)][string]$Path)
$text = Get-Content -Path $Path -Raw
$lines = (Get-Content -Path $Path).Count
$fails = @()
function Has([string]$re) { return ($text -match "(?im)^\s*(#{1,4}\s*)?.*\b$re\b.*$") }
$headings = @("Summary","Impact","Timeline","Root Cause","Detection Gap","Corrective Actions","Lessons")
foreach ($h in $headings) {
  if (-not (Has $h)) { $fails += "missing-heading:$h" }
}
if ($text -notmatch "\d{4}-\d{2}-\d{2}|\d{1,2}:\d{2}\s*(EDT|EST|UTC)|2026-") { $fails += "missing-timestamp" }

# Keep inline or multiline actions, including their status subheadings.
$fencePattern = '```[\s\S]*?```'
$separator = '(?:[:–—]|-\s+)'
$section = '^(?:#{1,6}\s*)?[*`]*(' + ($headings -join '|') + '|Lessons Learned)[*`]*\s*(?:' + $separator + '[*`]*(.*))?$'
$status = '\b(?:completed|pending|deferred)\b'
$statusHeading = '^#{1,6}\s+[*`]*(?:intentionally\s+)?' + $status + '(?:\s+actions)?[*`]*\s*(?:' + $separator + '|$)'
$inActions = $false
$fence = $null
$actions = foreach ($raw in $text -split '\r\n?|\n') {
  $line = $raw.Trim()
  # A closing fence must use the same marker at least as many times.
  if ($fence) {
    if ($line.StartsWith($fence) -and $line.Trim($fence[0]) -eq '') { $fence = $null }
    continue
  }
  $line = $line -replace '^(?:[-+*]|\d+[.)])\s+', ''
  if ($line -match '^`{3,}|^~{3,}') {
    $fence = $Matches[0]
    continue
  }
  if ($line -match $section) {
    $inActions = $Matches[1] -eq 'Corrective Actions'
    $line = $Matches[2]
  } elseif ($line -match '^#{1,6}\s' -and $line -notmatch $statusHeading) {
    $inActions = $false
  }
  if ($inActions) { $line -replace $fencePattern, ' ' }
}

# An artifact needs a name, target, link or parenthesized detail on its own line.
$kind = '(?<!\bno\s)\b(?:runbook|alert|monitor|DLQ|gate)\b'
$name = '(?:`[^`\s]+`|\b\w+[-_./]\w+\b)'
$target = '(?:\s+(?:on|for|when|if)\s+|\s*:\s*)(?!(?:TBD|none|unknown)\b)[`\w]'
$detail = "\s*\((?!(?:TBD|none|unknown|${status})\s*\))[^\s)][^)]*\)"
$link = "(?:\[[^\]]*${kind}[^\]]*\]|${kind}\s*:?\s*\[[^\]]+\])\([^\s)]+\)"
$owned = '\b(?:PR\s*#\d+|OPS-\d+|docs/[\w./-]*\w)\b' +
  "|${name}\s+${kind}|${kind}\s+${name}" +
  "|${kind}(?:${target}|${detail})|${link}"
if (-not ($actions -match $status)) { $fails += "actions-not-split" }
if (-not ($actions -match $owned)) { $fails += "actions-not-owned" }

$blame = @("blame","stupid","careless","lazy","incompetent","\bfault of\b")
foreach ($b in $blame) { if ($text -match "(?i)$b") { $fails += "blame-language:$b"; break } }
if ($text -match "(?i)ghp_[A-Za-z0-9]+|sk-(live|test)-|xox[bap]-|-----BEGIN .*PRIVATE KEY") { $fails += "possible-secret" }
if ($lines -gt 60) { $fails += "too-long:$lines-lines" }
$fenceBlocks = ([regex]::Matches($text, $fencePattern))
foreach ($m in $fenceBlocks) { if (($m.Value -split "`n").Count -gt 15) { $fails += "log-dump"; break } }
$pass = ($fails.Count -eq 0)
$result = [ordered]@{ file=$Path; lines=$lines; pass=$pass; fails=$fails }
$result | ConvertTo-Json -Compress
if ($pass) { exit 0 } else { exit 1 }
