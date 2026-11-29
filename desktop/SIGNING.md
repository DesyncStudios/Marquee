# Code signing Marquee for Windows: recommendation

Researched 2026-11-27 from public pages only, and updated 2026-11-28 for the
licence. Nothing was signed up for or bought. Prices change, so check them
again before paying.

**Licence:** Marquee is **source-available under PolyForm Strict 1.0.0**, not
open source. People can read the code and run it free, but changed copies and
redistribution aren't allowed. That rules out the free and cheap open-source
signing programs (see the last section).

## Why sign

Today `MarqueeSetup-<version>.exe` and `Marquee-Portable.exe` are unsigned.
Windows SmartScreen says *Windows protected your PC* until you press *More
info → Run anyway*. On PCs with Smart App Control turned on, Windows may refuse
to run it at all.

What signing does:
- Windows shows a real publisher instead of *Unknown publisher*.
- Reputation builds up for the publisher, not for each file. Unsigned files
  start from zero with every release.

What signing doesn't do:
- **No certificate makes the SmartScreen warning go away on day one.** That
  includes EV certificates. Microsoft says "EV certificates no longer bypass
  SmartScreen", and that reputation takes "several weeks and hundreds of clean
  installs".
- Keep the same signer from release to release. Changing it resets the
  publisher reputation.

## The options that fit a source-available project

| | Ship unsigned (today) | Azure Artifact Signing (was Trusted Signing) | Classic OV certificate (Sectigo, SSL.com, DigiCert) |
|---|---|---|---|
| Cost | Free | $9.99 a month (Basic, 5,000 signatures), about $120 a year. Needs a paid Azure subscription, billed by the full month | About $220–590 a year, and a new key and token every 459 days |
| What people see | *Unknown publisher*, and *More info → Run anyway* on every new version | **Your legal name**, with your city, state and country | Your name (or your company's, if you form one) |
| Who can get it | Anyone | Individuals in the US or Canada (identity check with a photo ID in Microsoft Authenticator), or companies | Anyone who passes the CA's identity check |
| Where signing happens | — | From this PC (SignTool + Microsoft's dlib) or from GitHub Actions | This PC with a USB token, or the CA's cloud HSM |
| Notes | The warning never fades, because each release starts with no reputation | Certificates last a few days and are renewed automatically. Not EV | Keys must be on FIPS hardware since June 2023. EV isn't worth the extra cost |

Sources:
- learn.microsoft.com/windows/apps/package-and-deploy/smartscreen-reputation
- learn.microsoft.com/azure/artifact-signing (quickstart, faq)
- sectigo.com/ssl-certificates-tls/code-signing
- digicert.com/signing/compare-code-signing-certificates
- jrsoftware.org/ishelp (SignTool)

Not confirmed: the exact name and inputs of Microsoft's GitHub Action.

## Recommendation

**For now: ship unsigned.** It costs nothing. The README and release notes
explain *More info → Run anyway*, and the in-app updater makes later versions
easy to install.

**When you want the warning to start fading: Azure Artifact Signing** at $9.99
a month.
- You can cancel any time.
- It signs from this PC with the tools `build.ps1` already uses.
- The catch: the certificate shows your full legal name and your city/state to
  everyone who installs Marquee. Decide whether you're comfortable with that
  first. Forming a company later would let a certificate show its name instead.

**Expensive fallback: a classic OV certificate.** It costs more, needs a
hardware token or the CA's cloud signing, and has to be renewed every 459
days. It's only worth it if Azure's identity check doesn't work out.

**Skip EV certificates.** They cost more and don't remove the warning any
faster.

You decide later. Nothing has been set up.

## Steps

### Azure Artifact Signing ($9.99 a month, from this PC)

1. Create an Azure account with a pay-as-you-go subscription whose billing
   account type is **Individual**. The name and address must match your photo ID.
2. In the Azure portal, create an **Artifact Signing account** (Basic SKU) in a
   region near you.
3. Under it, run **Identity validation → Individual → Public**. You verify with
   Microsoft Authenticator (ID photo and a face check, sometimes a utility bill).
4. Create a **certificate profile** (Public Trust) that uses that validation.
5. Give your Azure user the *Artifact Signing Certificate Profile Signer* role.
6. On this PC, install three things:
   - the Windows SDK's `signtool.exe`
   - Microsoft's Artifact Signing dlib package (Azure.CodeSigning.Dlib)
   - the Azure CLI, then run `az login`.
7. Add a signing step to `desktop\build.ps1`. Sign after PyInstaller and before
   Inno Setup:

   ```powershell
   signtool sign /v /fd SHA256 /tr http://timestamp.acs.microsoft.com /td SHA256 `
     /dlib "<path>\Azure.CodeSigning.Dlib.dll" /dmdf "<path>\metadata.json" `
     dist\Marquee\Marquee.exe dist\Marquee-Portable.exe
   ```

   `metadata.json` holds three fields: `Endpoint` (your region's
   `https://<region>.codesigning.azure.net`), `CodeSigningAccountName` and
   `CertificateProfileName`.
8. Point Inno Setup at the same command, so it signs Setup and its uninstaller.
   In `marquee.iss`: `SignTool=azsign $f` and `SignedUninstaller=yes`. Compile
   with `ISCC "/Sazsign=signtool sign … $f"`, which `build.ps1` passes for you.
9. In `desktop\updates.py`, set `UPDATE_SIGNER` to the subject Windows shows
   for the signed files: `(Get-AuthenticodeSignature MarqueeSetup-x.exe).SignerCertificate.Subject`.
   - From then on the app refuses an update installer that isn't signed by you.
   - A signed Marquee also checks this by itself, by comparing against its own
     signature.

### Classic OV certificate

1. Buy an individual OV code-signing certificate from a CA (Sectigo, SSL.com,
   DigiCert). Choose its cloud signing, or a USB token.
2. Pass its identity check.
3. Sign the same files at the same points as step 7 above, with the CA's
   SignTool command (`/fd SHA256 /tr <the CA's RFC 3161 timestamp URL> /td SHA256`).
4. Set `UPDATE_SIGNER` as in step 9.

### Either way

- Timestamp every signature (both commands above do). Signatures then stay
  valid after a certificate expires.
- Signing every DLL PyInstaller bundles is optional. Signing `Marquee.exe` and
  the installer is what SmartScreen and Smart App Control look at.
- If Microsoft Defender flags a release, submit the file at
  microsoft.com/wdsi/filesubmission. That's for malware false positives only;
  there's no way to ask for SmartScreen reputation.
- Until the warnings stop, keep the *More info → Run anyway* note in the
  release notes and the README.

## Why the open-source programs don't apply

- **SignPath Foundation** signs free for open-source projects only. It needs an
  OSI-approved licence for every component (signpath.org/terms), a public repo,
  and builds on GitHub Actions or AppVeyor. PolyForm Strict isn't OSI-approved.
- **Certum Open Source Code Signing** (about €49–69 a year) is for people who
  publish open-source software, and puts "Open Source Developer" in the
  certificate. Marquee doesn't qualify, and the label would be wrong.
- If the licence ever changes to an OSI one, SignPath becomes the best route:
  free, no hardware, and the publisher shown is "SignPath Foundation" instead
  of your name.
