# McCarthy V15 and HyperDive. Run unelevated from a permanent extracted release folder.
[CmdletBinding()]
param([switch]$NoStartup, [switch]$NoPlugin, [switch]$NoShortcuts, [switch]$NoInstall,
      [switch]$RegisterMcp, [switch]$CheckOnly)
$ErrorActionPreference = "Stop"
if ($env:OS -ne "Windows_NT") { throw "Windows 10 or 11 required" }
$root = $PSScriptRoot
$venv = Join-Path $root ".venv"
$python = Join-Path $venv "Scripts\python.exe"
$pythonw = Join-Path $venv "Scripts\pythonw.exe"
$env:PYTHONUTF8 = "1"
function Invoke-Checked([string]$Program, [string[]]$Arguments) {
    & $Program @Arguments
    if ($LASTEXITCODE -ne 0) { throw "A setup step failed with exit code $LASTEXITCODE" }
}
function Protect-UserDirectory([string]$Path) {
    $dir = New-Item -Path $Path -ItemType Directory -Force
    if ($dir.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw "Use a private directory, not a link." }
    $sid = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
    Invoke-Checked "icacls.exe" @($dir.FullName, "/inheritance:r", "/grant:r", ("*"+$sid+":(OI)(CI)F"))
}
function New-UserShortcut([string]$Path, [string]$Program, [string]$Arguments) {
    $link = (New-Object -ComObject WScript.Shell).CreateShortcut($Path)
    $link.TargetPath = $Program
    $link.Arguments = $Arguments
    $link.WorkingDirectory = $root
    $link.Save()
}
Push-Location -LiteralPath $root
try {
    if (!$NoInstall -and !$CheckOnly) {
        if (!(Test-Path -LiteralPath $python)) {
            if (Get-Command py -ErrorAction SilentlyContinue) {
                Invoke-Checked "py" @("-3.12", "-m", "venv", $venv)
            } else { Invoke-Checked "python" @("-m", "venv", $venv) }
        }
        Invoke-Checked $python @("-m","pip","install","-r","requirements-windows.txt",".")
    }
    if (!(Test-Path -LiteralPath $python)) { throw "Install Python 3.12 x64 and run setup without -NoInstall first." }
    Invoke-Checked $python @("-B","scripts\setup_orion.py","check")
    Invoke-Checked $python @("-B","scripts\windows_smoke.py")
    if (!$CheckOnly) {
        Protect-UserDirectory (Join-Path $HOME ".hyperdive")
        Protect-UserDirectory (Join-Path $HOME ".titan-verify")
        if (!$NoPlugin) {
            Protect-UserDirectory (Join-Path $env:APPDATA "BetterGravity\plugins\hyperdive-sidebar")
            Invoke-Checked $python @("scripts\install_hyperdive.py")
        }
        if ($RegisterMcp) { Invoke-Checked $python @("scripts\setup_orion.py","register") }
        $launcher = '"' + (Join-Path $root "scripts\hyperdive-launcher.py") + '"'
        if (!$NoStartup) {
            New-UserShortcut (Join-Path ([Environment]::GetFolderPath("Startup")) "HyperDive Launcher.lnk") $pythonw $launcher
            if (!(Get-NetTCPConnection -LocalPort 8769 -State Listen -ErrorAction SilentlyContinue)) {
                Start-Process -FilePath $pythonw -ArgumentList $launcher -WorkingDirectory $root
            }
        }
        if (!$NoShortcuts) {
            $menu = Join-Path ([Environment]::GetFolderPath("Programs")) "McCarthy V15"
            New-Item -ItemType Directory -Path $menu -Force | Out-Null
            New-UserShortcut (Join-Path $menu "McCarthy Studio.lnk") $python ('"'+(Join-Path $root "scripts\setup_orion.py")+'" studio')
            New-UserShortcut (Join-Path $menu "HyperDive.lnk") $pythonw ('"'+(Join-Path $root "hyperdive_cu\hyperdive_gui.py")+'"')
            New-UserShortcut (Join-Path $menu "HyperDive Launcher.lnk") $pythonw $launcher
        }
    }
    Write-Host "McCarthy V15 checks passed. Open Studio with .\McCarthy.cmd studio"
} finally { Pop-Location }
