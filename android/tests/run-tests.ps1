# Runs the app's plain-Java tests (no Android device needed): the classes they cover use
# no Android APIs. Needs a JDK (javac and java on PATH). build.ps1 runs this before a build.
#
#   powershell -ExecutionPolicy Bypass -File android\tests\run-tests.ps1
$ErrorActionPreference = 'Stop'
$here = $PSScriptRoot
$src = Join-Path (Split-Path $here -Parent) 'src\app\marquee'
$out = Join-Path ([IO.Path]::GetTempPath()) ('marquee-android-tests-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Force $out | Out-Null
try {
    & javac -encoding UTF-8 --release 8 -Xlint:-options -d $out (Join-Path $src 'ServerProbe.java') (Join-Path $src 'UpdateRules.java') `
        (Join-Path $here 'ServerProbeTest.java') (Join-Path $here 'UpdateRulesTest.java')
    if ($LASTEXITCODE -ne 0) { throw "the tests didn't compile" }
    foreach ($test in 'ServerProbeTest', 'UpdateRulesTest') {
        & java -cp $out "app.marquee.$test"
        if ($LASTEXITCODE -ne 0) { throw "a test failed ($test)" }
    }
} finally {
    Remove-Item $out -Recurse -Force -ErrorAction SilentlyContinue
}
