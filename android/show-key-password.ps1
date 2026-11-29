# Shows the Android signing key's password, so you can save it in a password manager.
# Only works on the Windows account that made the key (it's stored encrypted for that account).
param(
    [string]$KeyDir = (Join-Path ([Environment]::GetFolderPath('MyDocuments')) 'Marquee\android-signing')
)
$file = Join-Path $KeyDir 'marquee-release.password'
if (-not (Test-Path $file)) { Write-Error "No password file in $KeyDir"; exit 1 }
$secure = Get-Content $file | ConvertTo-SecureString
[Runtime.InteropServices.Marshal]::PtrToStringBSTR([Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure))
