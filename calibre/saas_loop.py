"""Keep the long-lived supervisor free of Django settings and provider secrets."""

import os
import subprocess
import sys
import time
from pathlib import Path


def run_loop(argv):
    command = [sys.executable, *(arg for arg in argv if arg != "--loop")]
    from calibre.local_env import load_saas_environment

    key = "CALIBRE_SAAS_OWNERSHIP_MODE"
    child = None
    print("SaaS loop ready. Each cycle loads a fresh worker and local settings.", flush=True)
    try:
        while True:
            config = {key: os.environ[key]} if key in os.environ else {}
            load_saas_environment(["runworker", "--saas"], only=key, target=config)
            if config.get(key, "disabled") in {"comparison", "enforced"} and (
                child is None or child.poll() is not None
            ):
                if child and child.returncode:
                    raise SystemExit(child.returncode)
                child = subprocess.Popen([*command, "--ownership"])
            result = subprocess.run(command, check=False)
            if result.returncode:
                raise SystemExit(result.returncode)
            time.sleep(5)
    finally:
        if child and child.poll() is None:
            child.terminate()
            child.wait()


def source_version():
    root = Path(__file__).resolve().parent.parent
    paths = [root / "manage.py", root / ".env", root / "gtm/management/commands/runworker.py"]
    for package in ("calibre", "gtm", "gtm/saas", "gtm/saas/ownership", "gtm/saas/ownership/sources"):
        paths.extend((root / package).glob("*.py"))
    return tuple((path, path.stat().st_mtime_ns) for path in sorted(paths) if path.is_file())
