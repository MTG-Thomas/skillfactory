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
$listMarker = '(?:[-+*]|\d+[.)])\s+'
$separator = '(?:[:–—]|-\s+)'
$section = '^(?:#{1,6}\s*)?[*`]*(' + ($headings -join '|') + '|Lessons Learned)[*`]*\s*(?:' + $separator + '[*`]*(.*))?$'
$status = '\b(?:completed|pending|deferred)\b'
$statusHeading = '^#{1,6}\s+[*`]*(?:intentionally\s+)?' + $status + '(?:\s+actions)?[*`]*\s*(?:' + $separator + '|$)'
$inActions = $false
$fence = $null
$actions = foreach ($raw in $text -split '\r\n?|\n') {
  $line = $raw.Trim()
  # Close only at the opening quote depth, with the same or a longer fence.
  if ($fence) {
    if ($line -match '^((?:>\s*)*)(`+|~+)$' -and
        ($Matches[1] -replace '\s', '').Length -eq $quoteDepth -and
        $Matches[2].StartsWith($fence)) { $fence = $null }
    continue
  }
  $line = $line -replace ('^' + $listMarker), ''
  if ($line -match ('^((?:>\s*)*)(?:' + $listMarker + ')?(`{3,}|~{3,})')) {
    $quoteDepth = ($Matches[1] -replace '\s', '').Length
    $fence = $Matches[2]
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

# Parentheses need an identifier, link or numerical condition. Numbered
# references and docs paths count anywhere on the action line.
$kind = '(?<!\bno\s)\b(?:runbook|alert|monitor|DLQ|gate)\b'
$nonTarget = "(?:${status}|TBD|none|unknown)"
$name = '(?:`(?!' + $nonTarget + '`)[^`\s]+`|\b\w+[-_./][\w./-]*\w\b)'
$target = "(?i)${kind}(?:\s+(?:on|for|when|if)\s+|\s*:\s*)" +
  '(`[^`\s][^`]*`|\w+(?:[./-]\w+|\s+\w+)*)'
# Allow one level of function arguments before a numeric comparison.
$condition = '(?:[^()]|\([^()]*\))*[<>=≤≥]=?\s*\d[^)]*'
$detail = '\s*\(\s*(?:(?=[\w./-]*[a-z`])' + $name + "|https?://[^\s)]+|${condition})\s*\)"
$link = "(?:\[[^\]]*${kind}[^\]]*\]|${kind}\s*[:(]?\s*\[[^\]]+\])\([^\s)]+\)"
$owned = '\b(?:PR\s*#\d+|OPS-\d+|docs/[\w./-]*\w)\b' +
  "|${name}\s+${kind}|${kind}\s+${name}" +
  "|${kind}${detail}|${link}"

function Test-ActionOwnership {
  foreach ($line in $actions) {
    if ($line -match $owned) { return $true }
    # Evaluate the complete target, so "pending jobs" differs from "Pending (TBD)".
    foreach ($m in [regex]::Matches($line, $target)) {
      if ($m.Groups[1].Value.Trim('`').Trim() -notmatch "^${nonTarget}$") { return $true }
    }
  }
  return $false
}
if (-not ($actions -match $status)) { $fails += "actions-not-split" }
if (-not (Test-ActionOwnership)) { $fails += "actions-not-owned" }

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
