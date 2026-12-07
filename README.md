# Calibre GTM preview

This local Django and PostgreSQL preview uses synthetic accounts and a database-backed Apollo simulator. The app has no live outbound adapter or activation switch.

## Start the preview

Use Python 3.13, PostgreSQL 17 command-line tools on PATH and libpq. On Homebrew, add `$(brew --prefix postgresql@17)/bin` to PATH. Run the following from the repository root in one shell.

```sh
python3.13 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt

export CALIBRE_DB_DIR="$(mktemp -d /tmp/calibre-preview.XXXXXX)"
export PGHOST="$CALIBRE_DB_DIR" PGPORT=55439 PGUSER=calibre PGDATABASE=calibre
initdb -D "$CALIBRE_DB_DIR" -U "$PGUSER" -A trust --no-locale -E UTF8
pg_ctl -D "$CALIBRE_DB_DIR" -l "$CALIBRE_DB_DIR/server.log" -o "-h '' -p $PGPORT -k $PGHOST" start
createdb
cat > .calibre-local.toml <<EOF
preview_time = "2026-12-07T16:00:00+00:00"

[database]
host = "$PGHOST"
port = "$PGPORT"
name = "$PGDATABASE"
user = "$PGUSER"
EOF

python manage.py migrate
python manage.py demo
python manage.py runserver "127.0.0.1:${CALIBRE_PREVIEW_PORT:-8000}"
```

Open [the local workspace](http://127.0.0.1:8000/) and sign in with the generated local operator credentials printed by `demo`. If port 8000 is in use, set `CALIBRE_PREVIEW_PORT=8001` before starting Django and open [port 8001](http://127.0.0.1:8001/). If you lose the password, run `python manage.py changepassword preview`. The temporary cluster uses a private Unix socket. The fixed preview clock makes the same simulated Monday and New York calling window available on every run.

- **Today** shows 63 actionable calls, the 50-call work target, and one held task with a reply reason. Open **Why this company** for evidence and screening. **Start call** checks current eligibility and opens a simulated action with outcome capture.
- **Pipeline** shows the UK company, the three SaaS overlap companies and the Drupal examples. Search for `community archive` to inspect the qualifying live legacy subsite and the unfilled third roster slot. The two other Drupal examples are rejected.
- **Operations** shows the balanced 1–1 SaaS pair, four simulator feed timestamps and unresolved actions when present.

`demo` runs the worker through import, enrollment, sent-message updates and a late reply. It can be run again without duplicating companies, screens, tasks or sends. To reconcile a recorded outcome, run `python manage.py runworker`, or leave `python manage.py runworker --loop` running in a second shell. The management command runs only the simulator.

After stopping Django and the optional worker, shut down the temporary database with `pg_ctl -D "$CALIBRE_DB_DIR" stop`. To verify with the database still running, use:

```sh
python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py test
```

### Run management commands in another terminal

Django reads the preview database connection and clock from the git-ignored `.calibre-local.toml` file. After activating the virtual environment in a fresh terminal, use the normal Django commands:

```sh
. .venv/bin/activate
python manage.py createsuperuser
```

Django will prompt for the new account details. This is only needed for Django’s support admin. The operator account created by `demo` can already sign into Today.

If you set up the preview before the file was added, copy your running instance’s socket path into `.calibre-local.toml` using the format above. If you see `role "calibre" does not exist` on port 5432, check that the file exists and that a `PGHOST` or `PGPORT` environment variable is not overriding it.

### Replay acceptance cases

The test runner creates and removes its own PostgreSQL database. To replay the acceptance cases separately, initialize and run a fresh replay database in the same shell with the preview database environment:

```sh
createdb calibre_replay
PGDATABASE=calibre_replay python manage.py migrate
PGDATABASE=calibre_replay python manage.py verify_preview
```

The replay leaves synthetic audit records and requires an empty database. It exercises the service and simulator transitions without invoking the Django tests.

The approved specifications, [implementation plan](docs/implementation-plan.md), [implementation progress](docs/implementation-progress.md) and [Apollo validation checklist](docs/apollo-tenant-validation.md) describe scope and launch gates.
