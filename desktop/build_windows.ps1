# Build the Windows installer. Needs Python 3.12 x64 and NSIS 3 (choco install nsis).
# -TestInstall installs, runs, upgrades and removes the app; only for throwaway CI machines.
param([switch]$TestInstall, [string]$Speech = '')
$ErrorActionPreference = 'Stop'
Set-Location (Join-Path $PSScriptRoot '..')
$root = (Get-Location).Path
function Assert-Exit([string]$What) { if ($LASTEXITCODE -ne 0) { throw "$What failed ($LASTEXITCODE)" } }

python -m pip install -q -r desktop/requirements-build.txt; Assert-Exit 'pip'
python desktop/fetch_ffmpeg.py; Assert-Exit 'ffmpeg download'
python -m unittest discover -s tests; Assert-Exit 'Tests'
python -m PyInstaller --clean --noconfirm desktop/nexadub.spec; Assert-Exit 'PyInstaller'

$version = (python desktop/version.py).Trim()
$payload = Join-Path $root 'dist\NexaDub'
$setup = Join-Path $root "dist\NexaDub-$version-Windows-x64-Setup.exe"

function Invoke-Smoke([string]$Exe) {
    $env:NEXADUB_SMOKE_LOG = Join-Path ([IO.Path]::GetTempPath()) 'nexadub-smoke.log'
    $arguments = @('--smoke-test')
    if ($Speech) { $arguments += "`"$Speech`"" }
    $p = Start-Process $Exe -ArgumentList $arguments -PassThru
    if (-not $p.WaitForExit(600000)) { $p.Kill(); throw 'Smoke test timed out.' }
    Get-Content $env:NEXADUB_SMOKE_LOG -Encoding utf8
    if ($p.ExitCode -ne 0) { throw "Smoke test failed ($($p.ExitCode)): $Exe" }
}
# Once is enough for the 1.3 GB NVIDIA download.
if ($TestInstall) { $env:NEXADUB_SMOKE_CUDA = '1' }
Invoke-Smoke (Join-Path $payload 'NexaDub.exe')
$env:NEXADUB_SMOKE_CUDA = $null

$makensis = (Get-Command makensis.exe -ErrorAction SilentlyContinue).Source
if (-not $makensis) { $makensis = Join-Path ${env:ProgramFiles(x86)} 'NSIS\makensis.exe' }
if (-not (Test-Path $makensis)) { throw 'Install NSIS 3 first: choco install nsis -y' }

# List the installed files for the uninstaller, so it never deletes anything else.
$manifest = Join-Path ([IO.Path]::GetTempPath()) 'nexadub-uninstall.nsh'
$lines = [System.Collections.Generic.List[string]]::new()
Get-ChildItem -LiteralPath $payload -Recurse -Force -File | ForEach-Object {
    $relative = $_.FullName.Substring($payload.Length + 1)
    if ($relative -match '["$]') { throw "Unsupported file name: $relative" }
    if ($relative -ne 'NexaDub.exe') { $lines.Add(('Delete "$INSTDIR\{0}"' -f $relative)) }
}
Get-ChildItem -LiteralPath $payload -Recurse -Force -Directory |
    Sort-Object { $_.FullName.Length } -Descending | ForEach-Object {
        $lines.Add(('RMDir "$INSTDIR\{0}"' -f $_.FullName.Substring($payload.Length + 1)))
    }
[IO.File]::WriteAllLines($manifest, $lines, [Text.UTF8Encoding]::new($true))
& $makensis /V2 "/DAPP_VERSION=$version" "/DPAYLOAD=$payload" "/DOUTPUT_EXE=$setup" `
    "/DAPP_ICON=$root\desktop\assets\icon.ico" "/DUNINSTALL_LIST=$manifest" "$root\installer\NexaDub.nsi"
Assert-Exit 'NSIS'
Write-Host "Created $setup"

if ($TestInstall) {
    if ($env:GITHUB_ACTIONS -ne 'true') { throw '-TestInstall is only for GitHub Actions machines.' }
    $folder = Join-Path $env:LOCALAPPDATA 'Programs\NexaDub'
    $app = Join-Path $folder 'NexaDub.exe'
    $shortcut = Join-Path ([Environment]::GetFolderPath('Programs')) 'NexaDub.lnk'
    $key = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\NexaDub'
    function Invoke-Setup([string]$File, [string]$Arguments) {
        $p = Start-Process $File -ArgumentList $Arguments -PassThru
        if (-not $p.WaitForExit(300000)) { $p.Kill(); throw "Timed out: $File" }
        if ($p.ExitCode -ne 0) { throw "Failed ($($p.ExitCode)): $File" }
    }
    Invoke-Setup $setup '/S'
    foreach ($item in $app, $shortcut, $key) { if (-not (Test-Path $item)) { throw "Install did not create $item" } }
    if ((Get-ItemProperty $key).DisplayVersion -ne $version) { throw 'Wrong registered version.' }
    Invoke-Smoke $app

    # Open the real window and check that it stays up with the page loaded.
    $p = Start-Process $app -PassThru
    Start-Sleep -Seconds 25
    $p.Refresh()
    if ($p.HasExited) { throw 'The app closed by itself.' }
    if ($p.MainWindowTitle -notlike 'NexaDub*') { throw "No app window (title: '$($p.MainWindowTitle)')" }
    if ((Invoke-WebRequest 'http://127.0.0.1:47615/api/app/info' -UseBasicParsing).Content -notmatch [regex]::Escape($version)) { throw 'Wrong version running.' }
    Add-Type -AssemblyName System.Windows.Forms, System.Drawing
    $b = [System.Windows.Forms.Screen]::PrimaryScreen.Bounds
    $image = New-Object System.Drawing.Bitmap $b.Width, $b.Height
    [System.Drawing.Graphics]::FromImage($image).CopyFromScreen($b.Location, [System.Drawing.Point]::Empty, $b.Size)
    $image.Save((Join-Path $root 'dist\windows-screenshot.png'))
    Stop-Process -Id $p.Id -Force
    Start-Sleep -Seconds 3

    Invoke-Setup $setup '/S'   # upgrade over the existing install
    Invoke-Smoke $app
    Invoke-Setup (Join-Path $folder 'Uninstall.exe') "/S _?=$folder"
    foreach ($item in $app, $shortcut, $key) { if (Test-Path $item) { throw "Uninstall left $item" } }
    Write-Host 'Install, launch, upgrade and uninstall passed.'
}
