# Builds the Marquee Android app: dist\Marquee-Android-<version>.apk, the file
# attached to each GitHub release.
#
#   powershell -ExecutionPolicy Bypass -File android\build.ps1
#   powershell -ExecutionPolicy Bypass -File android\build.ps1 -Bundle   # also an .aab, for app stores
#
# No Gradle and no Android Studio: the SDK's own tools in order (aapt2, javac,
# d8, zipalign, apksigner). Needs Java 17+ and an Android SDK (ANDROID_HOME, or
# %LOCALAPPDATA%\Android\Sdk) with build-tools 36+ and the android-36 platform;
# -Bundle also needs bundletool.jar in <sdk>\bundletool.
#
# Targets Android 16 (API 36), the newest Android behaviour (and what app
# stores require since 31 August 2026).
#
# Signing: one permanent key signs both. The first build makes it in -KeyDir
# (your Documents\Marquee\android-signing by default) with a random password
# stored encrypted for your Windows account. Every later version must be signed
# with the same key or phones refuse to update, so back the folder up and keep
# the password (android\show-key-password.ps1) in a password manager. On
# another machine, set MARQUEE_KEYSTORE and MARQUEE_KEYSTORE_PASSWORD instead.
param(
    [string]$KeyDir = (Join-Path ([Environment]::GetFolderPath('MyDocuments')) 'Marquee\android-signing'),
    [switch]$Bundle
)
$ErrorActionPreference = 'Stop'
$here = $PSScriptRoot
$root = Split-Path $here -Parent
$minSdk = '26'
$targetSdk = '36'

function Invoke-Tool([string]$exe, [string[]]$toolArgs) {
    & $exe @toolArgs
    if ($LASTEXITCODE -ne 0) { throw "$(Split-Path $exe -Leaf) failed ($LASTEXITCODE)" }
}

# keytool and jarsigner ship with the JDK but often aren't on PATH (Oracle's installer only adds java/javac).
function Find-JdkTool([string]$name) {
    $cmd = Get-Command $name -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    # java prints its settings on stderr; let cmd merge it so PowerShell doesn't treat it as an error
    $homeLine = (cmd /c 'java -XshowSettings:properties -version 2>&1' | Select-String 'java.home =').ToString()
    $path = Join-Path ($homeLine.Split('=', 2)[1].Trim()) "bin\$name.exe"
    if (-not (Test-Path $path)) { throw "Can't find $name (looked in $path)" }
    return $path
}

# -- the SDK -------------------------------------------------------------------
$sdk = if ($env:ANDROID_HOME) { $env:ANDROID_HOME } else { Join-Path $env:LOCALAPPDATA 'Android\Sdk' }
$bt = Get-ChildItem (Join-Path $sdk 'build-tools') -Directory -ErrorAction Stop |
    Where-Object { $_.Name -match '^\d+(\.\d+)*$' } | Sort-Object { [version]$_.Name } | Select-Object -Last 1
$platform = Join-Path $sdk "platforms\android-$targetSdk\android.jar"
$bundletool = Join-Path $sdk 'bundletool\bundletool.jar'
if (-not $bt -or -not (Test-Path $platform)) { throw "Need Android build-tools and platforms/android-$targetSdk in $sdk" }
if ($Bundle -and -not (Test-Path $bundletool)) { throw "-Bundle needs bundletool.jar in $sdk\bundletool (github.com/google/bundletool/releases)" }
$aapt2 = Join-Path $bt.FullName 'aapt2.exe'
$d8 = Join-Path $bt.FullName 'd8.bat'
$zipalign = Join-Path $bt.FullName 'zipalign.exe'
$apksigner = Join-Path $bt.FullName 'apksigner.bat'

# -- version (one place: BuildInfo.java) ------------------------------------------
$info = Get-Content (Join-Path $here 'src\app\marquee\BuildInfo.java') -Raw
$version = [regex]::Match($info, 'VERSION = "([^"]+)"').Groups[1].Value
$code = [regex]::Match($info, 'VERSION_CODE = (\d+)').Groups[1].Value
Write-Host "Marquee for Android $version ($code), target API $targetSdk, build-tools $($bt.Name)"

# the plain-Java tests first (fake servers on this PC; no device needed)
& (Join-Path $here 'tests\run-tests.ps1')

$out = Join-Path $here 'build'
if (Test-Path $out) { Remove-Item $out -Recurse -Force }
New-Item -ItemType Directory -Force "$out\gen", "$out\classes", "$out\dex" | Out-Null

# -- the console: the app's own copy of Marquee's web console (app/web/static, the one
# source of truth), in the APK as assets/console. The app shows these pages itself and
# never a server's; only their data comes from Marquee (ConsoleServer.java).
# Added to the zip here with '/' in every name (aapt2 -A on Windows writes 'assets/console\app.js',
# which Android can't find).
$console = (Resolve-Path (Join-Path $root 'app\web\static')).Path
if (-not (Test-Path (Join-Path $console 'index.html'))) { throw "The console isn't at $console" }
$consoleFiles = @(Get-ChildItem $console -Recurse -File -Force | Where-Object {
        $_.FullName -notmatch '\\(__pycache__|\.[^\\]+)(\\|$)' } | ForEach-Object {
        [pscustomobject]@{ Path = $_.FullName; Name = 'assets/console/' + $_.FullName.Substring($console.Length + 1).Replace('\', '/') } })
Write-Host "Console: $($consoleFiles.Count) files from app\web\static"

# -- resources: compiled once, linked twice (APK format and the bundle's proto format)
Invoke-Tool $aapt2 @('compile', '--dir', (Join-Path $here 'res'), '-o', "$out\res.zip")
$link = @('-I', $platform, '--manifest', (Join-Path $here 'AndroidManifest.xml'),
    '--min-sdk-version', $minSdk, '--target-sdk-version', $targetSdk,
    '--version-code', $code, '--version-name', $version, '--auto-add-overlay')
Invoke-Tool $aapt2 (@('link', '-o', "$out\app.unsigned.apk", '--java', "$out\gen") + $link + "$out\res.zip")
if ($Bundle) { Invoke-Tool $aapt2 (@('link', '-o', "$out\proto.zip", '--proto-format') + $link + "$out\res.zip") }

# -- code -> classes.dex ------------------------------------------------------------
$java = @(Get-ChildItem (Join-Path $here 'src'), "$out\gen" -Recurse -Filter *.java | ForEach-Object FullName)
# Java 8 language level against the JDK's Java 8 API, Android's classes on the class path;
# d8 then turns lambdas into code every Android version runs.
Invoke-Tool 'javac' (@('-encoding', 'UTF-8', '--release', '8', '-Xlint:-options',
    '-classpath', $platform, '-d', "$out\classes") + $java)
Add-Type -AssemblyName System.IO.Compression, System.IO.Compression.FileSystem
# d8 is a .bat, so its command line is capped (8191 characters): one jar of the classes, not every
# file. Entries named with '/' (this .NET's CreateFromDirectory would write backslashes).
$jar = [IO.Compression.ZipFile]::Open("$out\classes.jar", 'Create')
try {
    $base = (Resolve-Path "$out\classes").Path
    foreach ($f in Get-ChildItem $base -Recurse -File -Filter *.class) {
        [IO.Compression.ZipFileExtensions]::CreateEntryFromFile($jar, $f.FullName, $f.FullName.Substring($base.Length + 1).Replace('\', '/'), 'Optimal') | Out-Null
    }
} finally {
    $jar.Dispose()
}
Invoke-Tool $d8 @('--release', '--min-api', $minSdk, '--lib', $platform, '--output', "$out\dex", "$out\classes.jar")

# the APK: add the code and the console, align
$zip = [IO.Compression.ZipFile]::Open("$out\app.unsigned.apk", 'Update')
[IO.Compression.ZipFileExtensions]::CreateEntryFromFile($zip, "$out\dex\classes.dex", 'classes.dex', 'Optimal') | Out-Null
foreach ($f in $consoleFiles) {
    [IO.Compression.ZipFileExtensions]::CreateEntryFromFile($zip, $f.Path, $f.Name, 'Optimal') | Out-Null
}
$zip.Dispose()
Invoke-Tool $zipalign @('-p', '-f', '4', "$out\app.unsigned.apk", "$out\app.aligned.apk")

# the bundle's base module: manifest/, dex/, res/, resources.pb (bundletool's layout)
if ($Bundle) {
$src = [IO.Compression.ZipFile]::OpenRead("$out\proto.zip")
$base = [IO.Compression.ZipFile]::Open("$out\base.zip", 'Create')
try {
    foreach ($e in $src.Entries) {
        if ($e.FullName.EndsWith('/')) { continue }
        $name = if ($e.FullName -eq 'AndroidManifest.xml') { 'manifest/AndroidManifest.xml' }
                elseif ($e.FullName -eq 'resources.pb' -or $e.FullName.StartsWith('res/')) { $e.FullName }
                else { 'root/' + $e.FullName }
        $dst = $base.CreateEntry($name, 'Optimal')
        $in = $e.Open(); $outStream = $dst.Open()
        $in.CopyTo($outStream); $outStream.Dispose(); $in.Dispose()
    }
    [IO.Compression.ZipFileExtensions]::CreateEntryFromFile($base, "$out\dex\classes.dex", 'dex/classes.dex', 'Optimal') | Out-Null
    foreach ($f in $consoleFiles) {
        [IO.Compression.ZipFileExtensions]::CreateEntryFromFile($base, $f.Path, $f.Name, 'Optimal') | Out-Null
    }
} finally {
    $base.Dispose(); $src.Dispose()
}
Invoke-Tool 'java' @('-jar', $bundletool, 'build-bundle', "--modules=$out\base.zip", "--output=$out\app.aab")
}

# -- the signing key -------------------------------------------------------------------
$ks = if ($env:MARQUEE_KEYSTORE) { $env:MARQUEE_KEYSTORE } else { Join-Path $KeyDir 'marquee-release.jks' }
$passFile = Join-Path (Split-Path $ks -Parent) 'marquee-release.password'
if ($env:MARQUEE_KEYSTORE_PASSWORD) {
    $env:MQ_KS_PASS = $env:MARQUEE_KEYSTORE_PASSWORD
} elseif (Test-Path $ks) {
    if (-not (Test-Path $passFile)) { throw "Found $ks but not its password file; set MARQUEE_KEYSTORE_PASSWORD" }
    $secure = Get-Content $passFile | ConvertTo-SecureString
    $env:MQ_KS_PASS = [Runtime.InteropServices.Marshal]::PtrToStringBSTR([Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure))
} else {
    New-Item -ItemType Directory -Force (Split-Path $ks -Parent) | Out-Null
    $bytes = New-Object byte[] 24
    [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
    $env:MQ_KS_PASS = [Convert]::ToBase64String($bytes).TrimEnd('=').Replace('+', 'A').Replace('/', 'B')
    Invoke-Tool (Find-JdkTool 'keytool') @('-genkeypair', '-keystore', $ks, '-storetype', 'PKCS12', '-alias', 'marquee',
        '-keyalg', 'RSA', '-keysize', '4096', '-validity', '36500', '-dname', 'CN=Marquee, O=Marquee',
        '-storepass:env', 'MQ_KS_PASS', '-keypass:env', 'MQ_KS_PASS', '-noprompt')
    # The password, encrypted so only this Windows account can read it back (DPAPI).
    ConvertTo-SecureString $env:MQ_KS_PASS -AsPlainText -Force | ConvertFrom-SecureString | Set-Content -Encoding ascii $passFile
    Write-Warning "Made a new signing key: $ks. Back up that folder and save the password (android\show-key-password.ps1) in a password manager. Without both, future versions can't update this one."
}

$dist = Join-Path $root 'dist'
New-Item -ItemType Directory -Force $dist | Out-Null
$apk = Join-Path $dist "Marquee-Android-$version.apk"
$aab = Join-Path $dist "Marquee-Android-$version.aab"
try {
    Invoke-Tool $apksigner @('sign', '--ks', $ks, '--ks-key-alias', 'marquee', '--ks-pass', 'env:MQ_KS_PASS',
        '--key-pass', 'env:MQ_KS_PASS', '--v4-signing-enabled', 'false', '--out', $apk, "$out\app.aligned.apk")
    if ($Bundle) {
        # Bundles are signed the JAR way; a store checks this signature against the upload key.
        Copy-Item "$out\app.aab" $aab -Force
        Invoke-Tool (Find-JdkTool 'jarsigner') @('-keystore', $ks, '-storepass:env', 'MQ_KS_PASS', '-keypass:env', 'MQ_KS_PASS',
            '-sigalg', 'SHA256withRSA', '-digestalg', 'SHA-256', $aab, 'marquee')
    }
} finally {
    Remove-Item Env:MQ_KS_PASS -ErrorAction SilentlyContinue
}
Invoke-Tool $apksigner @('verify', $apk)
if ($Bundle) {
    $check = cmd /c "java -jar `"$bundletool`" validate --bundle=`"$aab`" 2>&1"  # lists every file; only shown on failure
    if ($LASTEXITCODE -ne 0) { $check; throw "bundletool validate failed" }
}
# The fingerprint people can check their download against (README and release notes).
$cert = cmd /c "`"$apksigner`" verify --print-certs `"$apk`" 2>&1" | Select-String 'certificate SHA-256 digest' | Select-Object -First 1
foreach ($f in @($apk) + @(if ($Bundle) { $aab })) { Write-Host ("Built {0} ({1} KB)" -f $f, [math]::Round((Get-Item $f).Length / 1KB)) }
if ($cert) { Write-Host ("Signing certificate SHA-256: " + $cert.ToString().Split(':')[-1].Trim()) }
