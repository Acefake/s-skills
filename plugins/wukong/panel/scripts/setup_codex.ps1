param(
  [string]$CodexHome = $(if ($env:CODEX_HOME) { $env:CODEX_HOME } else { Join-Path $env:USERPROFILE '.codex' }),
  [int]$WebPort = 0,
  [switch]$DryRun
)

$ErrorActionPreference = 'Stop'

$pluginRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$serverMjs = Join-Path $pluginRoot 'dist\server.mjs'
$appHtml = Join-Path $pluginRoot 'dist\app.html'
$dataDir = Join-Path $CodexHome 'wukong-panel-data'
$configPath = Join-Path $CodexHome 'config.toml'

foreach ($required in @($serverMjs, $appHtml)) {
  if (-not (Test-Path -LiteralPath $required)) {
    throw "Missing built runtime: $required. Run 'npm run build' in $pluginRoot first."
  }
}

function ConvertTo-TomlString([string]$value) {
  $escaped = $value.Replace('\', '\\').Replace('"', '\"')
  return '"' + $escaped + '"'
}

$argsList = @(
  (ConvertTo-TomlString $serverMjs),
  (ConvertTo-TomlString "--data-dir=$dataDir"),
  (ConvertTo-TomlString '--web')
)
if ($WebPort -gt 0) {
  $argsList += (ConvertTo-TomlString "--web-port=$WebPort")
}

$block = @"
# wukong-panel:start
[mcp_servers.wukong_panel]
command = "node"
args = [$($argsList -join ', ')]
# wukong-panel:end
"@

if ($DryRun) {
  Write-Output "Target config: $configPath"
  Write-Output $block
  exit 0
}

New-Item -ItemType Directory -Path $CodexHome -Force | Out-Null
New-Item -ItemType Directory -Path $dataDir -Force | Out-Null

$existing = ''
if (Test-Path -LiteralPath $configPath) {
  $raw = Get-Content -LiteralPath $configPath -Raw -Encoding UTF8
  if ($null -ne $raw) {
    $existing = [string]$raw
  }
}

$markerPattern = '(?ms)^# wukong-panel:start\r?\n.*?^# wukong-panel:end\r?\n?'
$sectionPattern = '(?ms)^\[mcp_servers\.wukong_panel\]\r?\n(?:^(?!\[).*\r?\n?)*'
$evaluator = [System.Text.RegularExpressions.MatchEvaluator]{ param($m) $block + "`n" }

if ($existing -match $markerPattern) {
  $updated = [regex]::Replace($existing, $markerPattern, $evaluator)
} elseif ($existing -match $sectionPattern) {
  $updated = [regex]::Replace($existing, $sectionPattern, $evaluator)
} else {
  $trimmed = $existing.TrimEnd()
  if ($trimmed) {
    $updated = $trimmed + "`n`n" + $block + "`n"
  } else {
    $updated = $block + "`n"
  }
}

$utf8NoBom = New-Object System.Text.UTF8Encoding($false)
[System.IO.File]::WriteAllText($configPath, $updated, $utf8NoBom)

Write-Output "Configured [mcp_servers.wukong_panel] in: $configPath"
Write-Output "Next: restart Codex, then ask Codex to call wukong_panel_open({ openBrowser: true }) to view the live 7-role pixel Wukong panel in your browser."
