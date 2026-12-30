# Virtual TPM and Hyper-V export

Version 1.6.1, 2026-12-30. Version 1.6.1 labels identity profiles as simulation data only in the UI and README. This document's export-only and unverified status is unchanged; the script has still not been executed on a Hyper-V host. This document covers the vTPM plan, the exported script, its host requirements, and the verification gap on the development machine. Version 1.5.0 did not change provisioning or vTPM script logic. It adds 36 simulated tests (`tests/test_hyperv_mock.py`) for provisioning logic, preflight cmdlet checks, error handling and compatibility reporting, and makes the compatibility check warn with the single `vtpm_readiness_reason` whenever the host is not vTPM-ready. Those tests are simulated; real Hyper-V/vTPM execution remains unverified on the Windows 11 Home development host.

## What "virtual TPM support" means here

- Every simulated profile contains `TpmConfig(enabled, backend="hyper-v", version="2.0", key_protector="certificate")`. The UI can enable or disable it.
- The app **plans** a virtual TPM. It does not enable a host vTPM, call Hyper-V, create certificates, write to the host TPM, or change firmware.
- Compatibility checks report whether the host is Windows 10 or newer, whether virtualization and SLAT are available, whether Hyper-V is installed and running, whether the Windows edition supports it, and whether the required PowerShell cmdlets are present. `vtpm_host_ready` means the exported script should run on this host without enabling Windows features first: Windows 10 or newer, CPU virtualization and SLAT not explicitly unavailable, supported edition, `vmms` service `Running`, and all 10 required cmdlets found. Stopped service, missing cmdlets, unchecked cmdlet status, an old build or disabled virtualization/SLAT are not ready. If a hypervisor is already present, the legacy `Win32_Processor.VirtualizationFirmwareEnabled` flag is ignored for CPU readiness, because it can read `False` on a healthy Hyper-V host. `vtpm_readiness_reason()` gives the specific reason.
- Windows Home has no supported Hyper-V alternative. On Home, the vTPM plan stays in the profile and export for use on a suitable host.
- Exporting a VM bundle writes `profile.json`, `provision-hyperv.ps1` and `README.txt`. The user then reviews and runs the script in an elevated Windows PowerShell on a Hyper-V host.

This keeps all host changes explicit, reviewable and separate from the app.

## Host requirements for running the exported script

- Windows 10 or 11 Pro, Enterprise or Education, or Windows Server with the Hyper-V role enabled. Windows Home does not include Hyper-V.
- Hyper-V Virtual Machine Management service (`vmms`) installed and running.
- Required PowerShell cmdlets (10 total): `Get-VM`, `New-VM`, `Get-VMSwitch`, `New-VMSwitch`, `Add-VMNetworkAdapter`, `Get-VMNetworkAdapter`, `Set-VMNetworkAdapter`, `Set-VMKeyProtector`, `Enable-VMTPM` and `New-SelfSignedCertificate`.
- Windows PowerShell 5.1 or later (for `New-SelfSignedCertificate -Type DocumentEncryptionCert`). The preflight checks this cmdlet as well; Windows PowerShell 5.1 on supported Windows versions provides it.
- An elevated shell.
- Enough disk space for the new VM under `ProgramData\HWIS\VMs` and a free internal switch name (default `HWIS-Isolated`).
- No host TPM is required for the certificate-based protector. The host TPM is not used or changed by the script.

The app's Compatibility page reads the edition ID, `vmms` service state and required cmdlets without elevation and shows "Hyper-V not ready" warnings when these requirements are not met, including a stopped service or missing cmdlets.

## What the generated script does

Parameters:

| Parameter | Default | Meaning |
|---|---|---|
| `-VMName` | `HWIS-` + first 8 hex digits of the profile UUID | Name of the new VM. The script refuses to continue if a VM with this name exists. |
| `-SwitchName` | `HWIS-Isolated` | Internal switch to reuse or create. |
| `-VMPath` | `%ProgramData%\HWIS\VMs` | Folder for Hyper-V VM files. |
| `-KeyProtectorPassword` | prompted as a `SecureString` | Protects the PFX backup of the key protector certificate. At least 8 characters. |

Steps, in order:

1. `Test-IsAdministrator` (WindowsPrincipal check). Throw if not elevated.
2. Check the `vmms` service and all 10 required cmdlets. Throw with a clear message listing the missing cmdlets if the host is not ready.
3. Check `Get-VM -Name $VMName`. Throw if it already exists. There is no overwrite or automatic delete.
4. Create or reuse an **internal** switch (`New-VMSwitch -SwitchType Internal`). Internal switches are isolated from external networks.
5. Create the VM folder if missing.
6. `New-VM -Name $VMName -Path $VMPath -Generation 2 -MemoryStartupBytes 2GB -SwitchName $SwitchName`.
7. Add one more network adapter per extra profile MAC (two adapters for a generated profile).
8. Set each adapter's static MAC with `Set-VMNetworkAdapter -VMNetworkAdapter $adapter -StaticMacAddress $mac` after stripping colons/hyphens and checking 12 hex digits.
9. If vTPM is enabled:
   - Prompt for the PFX backup password when `-KeyProtectorPassword` is not given.
   - Convert the `SecureString` to plain text for `Export` only, then clear the plain variable in `finally`.
   - Create a self-signed document-encryption certificate:
     `New-SelfSignedCertificate -Type DocumentEncryptionCert -KeyUsage KeyEncipherment -KeyExportPolicy ExportableEncrypted -Subject ('CN=HWIS vTPM ' + $VMName) -CertStoreLocation 'Cert:\LocalMachine\My' -NotAfter (Get-Date).AddYears(3)`.
   - Export the PFX bytes in memory and write a backup to `%ProgramData%\HWIS\KeyProtectors\<VMName>.pfx`.
   - `Set-VMKeyProtector -VMName $VMName -KeyProtector $keyProtector`.
   - `Enable-VMTPM -VMName $VMName`.
   - Print the certificate thumbprint, PFX backup path, and a reminder to keep the PFX and password safe.
10. Print completion notes. The VM is not started and no guest OS is installed.

If vTPM is disabled, the script sets `$TpmEnabled = $false`, skips the certificate and vTPM block, and prints that no vTPM was configured.

The certificate remains in `Cert:\LocalMachine\My`; the backup PFX is for recovery. Do not delete the certificate if you expect the VM to start later. Treat the PFX and password as secrets.

## What the script does not do

- It does not change host firmware, SMBIOS, the host TPM, host MAC addresses, host Windows identifiers or activation.
- It does not inject motherboard serial, SMBIOS UUID, storage serials, machine ID or computer name into the guest OS. Hyper-V does not expose those as simple per-VM cmdlet parameters, and this project does not patch guest firmware tables or install drivers. Those values are manifest-only test data for a guest-side test harness.
- It does not add the VM to external networks, install an OS, create checkpoints, configure memory beyond a 2 GB startup value, or start the VM.
- It does not delete a VM or certificate on failure.

## Bundle contents

`profile.json`:

```json
{
  "bundle_type": "hwis.profile-bundle",
  "bundle_schema": 1,
  "exported_by": "Hardware Identity Sandbox 1.3.0",
  "exported_at": "UTC ISO-8601",
  "notice": "SIMULATED DATA ONLY. ...",
  "provisioning_script": {
    "file": "provision-hyperv.ps1",
    "runs_on": "Windows Hyper-V host with administrator rights, started manually by the user",
    "applies": {
      "static_mac_addresses": ["02:...", "02:..."],
      "virtual_tpm": {"enabled": true, "backend": "hyper-v", "version": "2.0", "key_protector": "certificate"},
      "generation": 2,
      "network": "internal virtual switch (isolated)"
    },
    "manifest_only": ["board_serial", "smbios_uuid", "storage_serials", "machine_id", "computer_name"]
  },
  "profile": {"...": "HardwareProfile.to_dict()"}
}
```

`provision-hyperv.ps1` is ASCII-only. The profile name in the comment header is sanitized: line breaks become spaces, `#>` and `<#` are broken, and non-ASCII characters are replaced with `?`. The VM name, MAC array and boolean flag are substituted into fixed template slots; values come from generated validated identifiers.

`README.txt` explains the scope, lists the files, and gives the short run steps.

## Manual run on a Hyper-V-capable host

```powershell
# 1. Export the bundle from the app to a folder, for example C:\Temp\hwis-bundle.
# 2. Review the script:
Get-Content C:\Temp\hwis-bundle\provision-hyperv.ps1

# 3. In an elevated Windows PowerShell:
Set-Location C:\Temp\hwis-bundle
.\provision-hyperv.ps1
# Enter the key protector PFX password when prompted (8+ characters).
```

To pre-supply the password without an interactive prompt (example only; do not store the password in scripts):

```powershell
$secure = Read-Host -AsSecureString 'PFX password'
.\provision-hyperv.ps1 -KeyProtectorPassword $secure -VMName 'HWIS-ManualTest'
```

Check what was created:

```powershell
Get-VM -Name 'HWIS-*' | Select-Object Name, Generation, State
Get-VMNetworkAdapter -VMName 'HWIS-...' | Select-Object Name, SwitchName, MacAddress, StaticMacAddress
Get-VMTPM -VMName 'HWIS-...'
```

To remove the test VM later, remove it with Hyper-V tools yourself after confirming it is the VM you created. This project does not automate removal.

## Verification status and caveat

The development computer is Windows 11 Home (build 26300) without Hyper-V and without the Hyper-V PowerShell module. Therefore:

- Verified: the generated script parses without syntax errors using `[System.Management.Automation.Language.Parser]::ParseFile` for both vTPM enabled and disabled profiles (automated tests). This does not execute the script.
- Verified: the script is ASCII, contains the expected parameter/cmdlet names, checks all 10 required cmdlets before changing anything, rejects existing VM names, and the manifest contains no physical identifiers.
- Real host check (1.3.0): the capability script reported edition `Core`, Hyper-V `NotInstalled`, 9 of 10 required cmdlets missing (`New-SelfSignedCertificate` is present), and `vtpm_host_ready=False`.
- Not verified here: actual execution of `New-VM`, static MAC assignment, `New-SelfSignedCertificate`, `Set-VMKeyProtector`, `Enable-VMTPM`, guest start, or recovery from the PFX backup. Those require a Hyper-V-capable test host.

Before claiming full vTPM support in a release, run the manual steps on a Hyper-V host and record the results in `docs/TESTING.md` and `docs/AI_HANDOVER.md`. If any cmdlet differs by Windows version, update `_PROVISION_TEMPLATE`, tests and this document together. Keep the certificate-based approach; do not switch to a host-TPM key protector without an explicit, user-requested design change.
