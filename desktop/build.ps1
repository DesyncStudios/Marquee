# Builds Marquee for Windows from this repo:
#
#   powershell -ExecutionPolicy Bypass -File desktop\build.ps1
#
#   dist\MarqueeSetup-<version>.exe   the installer (needs Inno Setup 6.5+)
#   dist\Marquee-Portable.exe         one file, runs without installing
#   dist\Marquee\                     the installed app, as the installer lays it out
#
# Needs Python 3.12 (py -3.12). The first run makes desktop\.venv and installs
# the packages pinned in requirements.lock plus desktop\requirements-desktop.txt.
$ErrorActionPreference = 'Stop'
$here = $PSScriptRoot
$root = Split-Path $here -Parent
$venv = Join-Path $here '.venv'
$py = Join-Path $venv 'Scripts\python.exe'

if (-not (Test-Path $py)) {
    Write-Host 'Making desktop\.venv (Python 3.12)...'
    py -3.12 -m venv $venv
    & $py -m pip install --upgrade pip --quiet
    & $py -m pip install -r "$root\requirements.txt" -r "$here\requirements-desktop.txt" -c "$root\requirements.lock" --quiet
}

# The version comes from app/__init__.py, so the exe's Properties match the app.
$version = (& $py -c "import sys; sys.path.insert(0, r'$root'); from app import __version__; print(__version__)").Trim()
$parts = ($version -split '[^0-9]+' | Where-Object { $_ -ne '' } | Select-Object -First 4)
while ($parts.Count -lt 4) { $parts += '0' }
$tuple = ($parts -join ', ')
@"
VSVersionInfo(
  ffi=FixedFileInfo(filevers=($tuple), prodvers=($tuple), mask=0x3f, flags=0x0, OS=0x40004, fileType=0x1, subtype=0x0, date=(0, 0)),
  kids=[
    StringFileInfo([StringTable('040904B0', [
      StringStruct('CompanyName', 'Desync Studios'),
      StringStruct('LegalCopyright', '© 2026 Desync Studios'),
      StringStruct('FileDescription', 'Marquee - a live admin console and Discord bot for your Jellyfin server'),
      StringStruct('FileVersion', '$version'),
      StringStruct('InternalName', 'Marquee'),
      StringStruct('OriginalFilename', 'Marquee.exe'),
      StringStruct('ProductName', 'Marquee'),
      StringStruct('ProductVersion', '$version')])]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])
  ]
)
"@ | Set-Content -Encoding utf8 (Join-Path $here 'version_info.txt')

& $py (Join-Path $here 'make_icon.py')
& $py (Join-Path $here 'make_installer_art.py')

# Clear this build's own outputs so nothing from an older build is shipped.
# Installers of OTHER versions stay (upgrade tests install an older one first),
# and so does the Android APK.
$dist = Join-Path $root 'dist'
# A Marquee started from dist locks its files: stop before deleting anything, or the
# clean-up would remove half of the copy that's running.
$busy = Get-CimInstance Win32_Process -Filter "Name='Marquee.exe' OR Name='Marquee-Portable.exe'" -ErrorAction SilentlyContinue |
    Where-Object { $_.ExecutablePath -and $_.ExecutablePath.StartsWith($dist, [StringComparison]::OrdinalIgnoreCase) }
if ($busy) {
    throw "Marquee is running from $($busy[0].ExecutablePath). Quit it from its tray icon, then build again."
}
foreach ($old in @('Marquee', 'Marquee-Portable.exe', "MarqueeSetup-$version.exe")) {
    Get-ChildItem $dist -Filter $old -ErrorAction SilentlyContinue | Remove-Item -Recurse -Force
}
& $py -m PyInstaller --noconfirm --clean --log-level WARN `
    --distpath $dist --workpath (Join-Path $here 'build\pyinstaller') (Join-Path $here 'marquee.spec')
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed ($LASTEXITCODE)" }

# The installer, from the dist\Marquee folder. Inno Setup 6.5+ (winget: JRSoftware.InnoSetup).
$iscc = @("$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe", "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
          "$env:ProgramFiles\Inno Setup 6\ISCC.exe") | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $iscc) { $iscc = (Get-Command ISCC.exe -ErrorAction SilentlyContinue).Source }
if ($iscc) {
    & $iscc /Q "/DAppVersion=$version" "/DFileVersion=$($parts -join '.')" (Join-Path $here 'marquee.iss')
    if ($LASTEXITCODE -ne 0) { throw "Inno Setup failed ($LASTEXITCODE)" }
} else {
    Write-Warning 'Inno Setup not found: skipped the installer (winget install JRSoftware.InnoSetup).'
}

foreach ($f in (Get-ChildItem $dist -File | Where-Object { $_.Name -like "Marquee*.exe" })) {
    Write-Host ("Built {0} ({1} MB)" -f $f.FullName, [math]::Round($f.Length / 1MB, 1))
}
Write-Host "Built $dist\Marquee\ (the installed app, version $version)"
