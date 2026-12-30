"""Create dist/README.txt, the versioned ZIP and dist/SHA256SUMS.txt.

Run by scripts/build.ps1 after PyInstaller finishes. It can also be run alone
against an existing dist/HWIdentitySandbox.exe:

    .venv\\Scripts\\python.exe scripts\\package_dist.py
"""

from __future__ import annotations

import argparse
import hashlib
import re
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SLUG = "HWIdentitySandbox"


def read_version() -> str:
    init_file = ROOT / "src" / "hw_identity_sandbox" / "__init__.py"
    match = re.search(
        r'^__version__\s*=\s*"([^"]+)"',
        init_file.read_text(encoding="utf-8"),
        re.MULTILINE,
    )
    if not match:
        raise SystemExit(f"Could not read __version__ from {init_file}")
    return match.group(1)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def render_readme(version: str) -> bytes:
    template = (ROOT / "packaging" / "README.dist.txt").read_text(encoding="utf-8")
    text = template.replace("@VERSION@", version)
    if "@VERSION@" in text:
        raise SystemExit("README template still contains @VERSION@.")
    lines = text.replace("\r\n", "\n").replace("\r", "\n").splitlines()
    return ("\r\n".join(lines) + "\r\n").encode("utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--dist-dir",
        type=Path,
        default=ROOT / "dist",
        help="Folder that contains HWIdentitySandbox.exe (default: dist).",
    )
    parser.add_argument("--version", default=None, help="Version for the file names (default: app version).")
    args = parser.parse_args()

    dist = args.dist_dir if args.dist_dir.is_absolute() else ROOT / args.dist_dir
    version = args.version or read_version()
    exe = dist / f"{SLUG}.exe"
    if not exe.is_file():
        raise SystemExit(f"Executable not found: {exe}")

    dist.mkdir(parents=True, exist_ok=True)
    readme = dist / "README.txt"
    readme.write_bytes(render_readme(version))

    zip_path = dist / f"{SLUG}-{version}-win64.zip"
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.write(exe, exe.name)
        archive.write(readme, readme.name)

    sums = dist / "SHA256SUMS.txt"
    sums.write_bytes(
        f"{sha256(exe)}  {exe.name}\n{sha256(zip_path)}  {zip_path.name}\n".encode("ascii")
    )

    print(f"README: {readme}")
    print(f"Archive: {zip_path}")
    print(f"Checksums: {sums}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
