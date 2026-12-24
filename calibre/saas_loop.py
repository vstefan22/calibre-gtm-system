"""Keep the long-lived supervisor free of Django settings and provider secrets."""

import subprocess
import sys
import time
from pathlib import Path


def run_loop(argv):
    command = [sys.executable, *(arg for arg in argv if arg != "--loop")]
    print("SaaS loop ready. Each cycle loads a fresh worker and local settings.", flush=True)
    while True:
        # A failed startup or crashed worker must not be retried indefinitely.
        result = subprocess.run(command, check=False)
        if result.returncode:
            raise SystemExit(result.returncode)
        time.sleep(5)


def source_version():
    root = Path(__file__).resolve().parent.parent
    paths = [root / "manage.py", root / ".env", root / "gtm/management/commands/runworker.py"]
    for package in ("calibre", "gtm", "gtm/saas"):
        paths.extend((root / package).glob("*.py"))
    return tuple((path, path.stat().st_mtime_ns) for path in sorted(paths) if path.is_file())
