"""PyInstaller entry point.

PyInstaller runs its entry script as a top-level module, so this file uses an
absolute package import. The rest of the project can still be run with
``python -m hw_identity_sandbox`` through ``__main__.py``.
"""

from hw_identity_sandbox.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
