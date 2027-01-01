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
$section = '^(?:#{1,6}\s*|[-+*]\s+)?[*`]*(' + ($headings -join '|') + '|Lessons Learned)[*`]*\s*(?::[*`]*(.*))?$'
$status = '\b(?:completed|pending|deferred)\b'
$statusHeading = '^#{1,6}\s+[*`]*(?:intentionally\s+)?' + $status + '(?:\s+actions)?[*`]*\s*(?::|$)'
$inActions = $false
$fence = $null
$body = foreach ($raw in $text -split '\r\n?|\n') {
  $line = $raw.Trim()
  # A closing fence must use the same marker at least as many times.
  if ($fence) {
    if ($line.StartsWith($fence) -and $line.Trim($fence[0]) -eq '') { $fence = $null }
    continue
  }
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
$actions = $body -join "`n"

# A bare artifact type is not a reference. Look for a name, target or link.
$kind = '(?<!\bno\s)\b(?:runbook|alert|monitor|DLQ|gate)\b'
$name = '(?:`[^`\s]+`|\b\w+[-_./]\w+\b)'
$target = '(?:[ \t]+(?:on|for|when|if)[ \t]+|[ \t]*:[ \t]*)(?!(?:TBD|none|unknown)\b)[`\w]'
$owned = '\b(?:PR[ \t]*#\d+|OPS-\d+|docs/[\w./-]*\w)\b' +
  "|${name}[ \t]+${kind}|${kind}[ \t]+${name}" +
  "|${kind}${target}" +
  "|\[[^\]\n]*${kind}[^\]\n]*\]\([^\s)]+\)"
if ($actions -notmatch $status) { $fails += "actions-not-split" }
if ($actions -notmatch $owned) { $fails += "actions-not-owned" }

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
