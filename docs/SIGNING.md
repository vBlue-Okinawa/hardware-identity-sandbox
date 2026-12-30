# Executable signing notes

Version 1.5.0. `dist\HWIdentitySandbox.exe` is still **unsigned**. This page
records the legitimate options that were reviewed and why the executable is not
signed yet.

## Self-signed certificates do not solve the warning

A self-signed certificate is trusted only on a computer where someone installs
it into the Trusted Root and Trusted Publishers stores. For other users the
executable still shows "Unknown publisher", and SmartScreen can still warn or
block it. Application reputation is separate from the signature. Do not tell
users to install a project root certificate as a security fix. The project does
not use an untrusted certificate for release builds.

## Options reviewed (no purchase)

- **SignPath Foundation** (free for open-source projects). The project must be
  public, under an OSI-approved license, actively maintained and non-commercial.
  Signing runs in a CI pipeline (for example GitHub Actions). The publisher
  name is SignPath Foundation, not this project. No paid certificate is needed.
- **Certum Open Source Code Signing**. Historically a free certificate for
  non-commercial open-source maintainers, issued to a verified individual.
  Current CA rules require the private key in hardware or a cloud service, so a
  token or cloud-signing fee may apply. Confirm current terms before applying.
- **Azure Trusted Signing (Artifact Signing)**. Paid subscription (last known
  Basic tier about US$9.99 per month, subject to change) plus Microsoft identity
  validation. Not a no-purchase option.
- **Microsoft Store / MSIX**. The Store signs Store packages, but that trust
  does not apply to a standalone `.exe` downloaded elsewhere. A developer
  account may have a fee.

All were checked from last-known documentation only; live vendor pages could
not be retrieved during this release. Verify current terms before applying.

## If a certificate becomes available

`signtool.exe` (Windows SDK, free) can sign with a certificate that is already
in the Windows certificate store and has an accessible private key:

```bat
signtool sign /sha1 <SHA1-THUMBPRINT> /fd SHA256 /tr http://timestamp.digicert.com /td SHA256 /v dist\HWIdentitySandbox.exe
```

Add `/sm` for the Local Machine store. Cloud signing services such as SignPath
and Trusted Signing use their own CI action or service instead of a local
certificate. After signing, check the result with `signtool verify /pa /v
dist\HWIdentitySandbox.exe` and record the certificate subject and thumbprint
in `docs/QA_REPORT.md`.

## Current status

- Executable: unsigned one-file PyInstaller build (`HWIdentitySandbox.exe`).
- No purchase, account or external service was used.
- No untrusted or self-signed certificate was added to any store.
