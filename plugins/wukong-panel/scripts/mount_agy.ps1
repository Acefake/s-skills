param(
    [switch]$Force
)

$ErrorActionPreference = 'Stop'

$pluginSource = Split-Path $PSScriptRoot -Parent
$manifest = Join-Path $pluginSource 'plugin.json'
$mcpJson = Join-Path $pluginSource 'mcp.json'
$mcpConfig = Join-Path $pluginSource 'mcp_config.json'
$iconAsset = Join-Path $pluginSource 'assets\wukong-icon.png'
$serverBundle = Join-Path $pluginSource 'dist\server.mjs'
$appBundle = Join-Path $pluginSource 'dist\app.html'
$skillFile = Join-Path $pluginSource 'skills\wukong-panel\SKILL.md'

foreach ($req in @($manifest, $mcpJson, $mcpConfig, $iconAsset, $serverBundle, $appBundle, $skillFile)) {
    if (-not (Test-Path -LiteralPath $req)) {
        throw "Missing required plugin artifact: $req. Run 'npm run build' first."
    }
}

$pluginsRoot = Join-Path $env:USERPROFILE '.gemini\config\plugins'
if (-not (Test-Path -LiteralPath $pluginsRoot)) {
    New-Item -ItemType Directory -Path $pluginsRoot -Force | Out-Null
}

$target = Join-Path $pluginsRoot 'wukong-panel'
$marker = Join-Path $target '.wukong-panel-managed'

# Antigravity's plugin scanner skips Windows ReparsePoint junctions, so sync a clean real directory.
# Update files in-place when already managed so a running MCP server holding CWD on Windows does not block updates.
if (Test-Path -LiteralPath $target) {
    $item = Get-Item -LiteralPath $target -Force
    $isReparse = ($item.Attributes -band [System.IO.FileAttributes]::ReparsePoint) -ne 0
    if ($isReparse) {
        cmd /c rmdir "$target" | Out-Null
        if ($LASTEXITCODE -ne 0) {
            throw "Failed to remove ReparsePoint at $target"
        }
    } elseif (-not (Test-Path -LiteralPath $marker) -and -not $Force) {
        throw "Refusing to overwrite unmanaged directory at $target (pass -Force to replace)"
    }
}

New-Item -ItemType Directory -Path (Join-Path $target 'assets') -Force | Out-Null
New-Item -ItemType Directory -Path (Join-Path $target 'dist') -Force | Out-Null
New-Item -ItemType Directory -Path (Join-Path $target 'skills\wukong-panel') -Force | Out-Null

$staleSidecars = Join-Path $target 'sidecars'
if (Test-Path -LiteralPath $staleSidecars) {
    Get-ChildItem -LiteralPath $staleSidecars -Filter 'sidecar.json' -Recurse -File -ErrorAction SilentlyContinue |
        Remove-Item -Force -ErrorAction SilentlyContinue
    try {
        Remove-Item -LiteralPath $staleSidecars -Recurse -Force -ErrorAction Stop
    } catch {
        Write-Warning "Could not remove locked directory $staleSidecars (reload Plugins Manager to release old sidecar CWD); sidecar.json removed."
    }
}

Copy-Item -LiteralPath $manifest -Destination (Join-Path $target 'plugin.json') -Force
Copy-Item -LiteralPath $mcpJson -Destination (Join-Path $target 'mcp.json') -Force
Copy-Item -LiteralPath $mcpConfig -Destination (Join-Path $target 'mcp_config.json') -Force
Copy-Item -LiteralPath $iconAsset -Destination (Join-Path $target 'assets\wukong-icon.png') -Force
Copy-Item -LiteralPath $serverBundle -Destination (Join-Path $target 'dist\server.mjs') -Force
Copy-Item -LiteralPath $appBundle -Destination (Join-Path $target 'dist\app.html') -Force
Copy-Item -LiteralPath $skillFile -Destination (Join-Path $target 'skills\wukong-panel\SKILL.md') -Force
Set-Content -LiteralPath $marker -Value "managed by $pluginSource" -Encoding UTF8

Write-Host "Installed Wukong Panel runtime to: $target"
