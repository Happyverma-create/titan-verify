[CmdletBinding()]
param(
    [ValidateSet("Chrome","Brave","Edge","Vivaldi","Opera","Code")]
    [string]$Browser = "Chrome",
    [string]$Url = "",
    [switch]$DryRun
)
$ErrorActionPreference = "Stop"
$paths = @{
    Chrome = "Google\Chrome\Application\chrome.exe"
    Brave = "BraveSoftware\Brave-Browser\Application\brave.exe"
    Edge = "Microsoft\Edge\Application\msedge.exe"
    Vivaldi = "Vivaldi\Application\vivaldi.exe"
    Opera = "Programs\Opera\launcher.exe"
    Code = "Programs\Microsoft VS Code\Code.exe"
}
$exe = $null
foreach ($base in @($env:ProgramFiles, [Environment]::GetEnvironmentVariable('ProgramFiles(x86)'), $env:LOCALAPPDATA)) {
    if (!$base) { continue }
    $file = Join-Path $base $paths[$Browser]
    if (Test-Path -LiteralPath $file -PathType Leaf) { $exe = $file; break }
}
$state = Join-Path $HOME ".hyperdive"
$mode = "default"
try {
    $config = Get-Content -LiteralPath (Join-Path $state "cdp_mode.json") -Raw -ErrorAction Stop | ConvertFrom-Json
    if ($config.mode -ceq "cdp") { $mode = "cdp" }
} catch { $mode = "default" }
$flags = @()
if ($mode -eq "cdp") {
    $port = if ($Browser -eq "Code") { 9224 } elseif ($Browser -eq "Edge") { 9223 } else { 9222 }
    $profile = Join-Path $state ("cdp-profiles\" + $Browser.ToLowerInvariant())
    $flags = @("--remote-debugging-address=127.0.0.1","--remote-debugging-port=$port", "--user-data-dir=$profile")
}
if ($Url) {
    $uri = [uri]$Url
    if (!$uri.IsAbsoluteUri -or $uri.Scheme -notin @('https','http') -or $Browser -eq 'Code') { throw "Expected a web URL" }
    $flags += $uri.AbsoluteUri
}
if ($DryRun) { [pscustomobject]@{ mode=$mode; arguments=$flags } | ConvertTo-Json -Compress; exit 0 }
if (!$exe) { throw "$Browser was not found in its usual installation folders." }
if ($mode -eq "cdp") {
    New-Item -Path $profile -ItemType Directory -Force | Out-Null
    Write-Host "Using a dedicated local profile. Sign in here if needed. Close debug windows when finished."
}
# Pass each argument separately, without invoking a shell or copying an existing profile.
& $exe @flags
