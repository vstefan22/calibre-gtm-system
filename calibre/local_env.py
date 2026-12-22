import os
import re
import shlex
from pathlib import Path

SAAS_SETTING = re.compile(r"^\s*(?:export\s+)?(CALIBRE_SAAS_[A-Z0-9_]+)=(.*)$")


def load_saas_environment(args, path=None):
    """Load local SaaS settings for the web server and dedicated worker."""
    if not args or (args[0] != "runserver" and not (args[0] == "runworker" and "--saas" in args[1:])):
        return
    path = path if path is not None else Path(__file__).resolve().parent.parent / ".env"
    try:
        lines = path.read_text().splitlines()
    except FileNotFoundError:
        return
    for number, line in enumerate(lines, start=1):
        match = SAAS_SETTING.fullmatch(line)
        if not match:
            continue
        key, raw = match.groups()
        if key in os.environ:
            continue
        try:
            parts = shlex.split(raw, comments=True)
        except ValueError:
            raise SystemExit(f"Invalid quoting for {key} in .env on line {number}.") from None
        if len(parts) > 1:
            raise SystemExit(f"Quote values containing spaces for {key} in .env on line {number}.")
        os.environ[key] = parts[0] if parts else ""
