#!/usr/bin/env python
import os
import sys

if __name__ == "__main__":
    if sys.version_info < (3, 11):
        sys.exit(
            f"Calibre requires Python 3.11 or newer. This command used Python "
            f"{sys.version_info.major}.{sys.version_info.minor} at {sys.executable}.\n"
            "From the repository root, run ./.venv/bin/python manage.py with the same arguments. "
            "See README.md if .venv needs setup."
        )

    if (
        sys.argv[1:2] == ["runworker"]
        and "--saas" in sys.argv and "--loop" in sys.argv
        and not {"-h", "--help", "--version"}.intersection(sys.argv)
    ):
        from calibre.saas_loop import run_loop

        run_loop(sys.argv)

    from django.core.management import execute_from_command_line

    from calibre.local_env import load_saas_environment

    load_saas_environment(sys.argv[1:])
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "calibre.settings")
    execute_from_command_line(sys.argv)
