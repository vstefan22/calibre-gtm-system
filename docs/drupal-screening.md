# Drupal 7 screening

Open **Operations → Company screening → Drupal 7 migration** or [open the local workspace](http://127.0.0.1:8000/screening/drupal/). Use the same PostgreSQL database and screening mode for the web process and worker.

## Run the preview

Use the normal preview setup, then run these commands from the project root. Start the worker in a separate terminal.

```sh
.venv/bin/python manage.py migrate drupal
npm --prefix frontend run build
.venv/bin/python manage.py runworker --drupal --loop
```

Without `--loop` the worker runs one cycle. Each cycle stages up to 5,000 rows, processes up to 80 due website jobs and checks CRM release before and after screening. The browser can close during processing. Pause stops new work after claims in progress. Resume retries the AI queue. Cancellation retains prior decisions and stops the import from releasing companies. Use **Restart cancelled import** on the Imports tab to continue without uploading the file again.

The default simulation accepts only reserved .example domains. It uses local HTML fixtures and scripted classifications. Neither credentials nor an external connection are needed. Try this CSV or paste the URLs one per line.

```csv
website
https://archive.example
https://modern.example/legacy
https://modern.example
https://hidden.example
https://conflict.example
https://personal.example
https://minimal.example
https://foreign.example
https://blocked.example
https://timeout.example
https://archive.example/?utm_source=sample
```

The archive and legacy subsite pass. The modern root, personal blog, minimal site and foreign headquarters fail. The blocked, conflicting and hidden sites require review. The timeout retries. The tracking URL is a duplicate. In simulation, other reserved names default to a qualifying organization unless they match a fixture prefix. These are synthetic examples and cannot measure live accuracy.

## Import and inspect

Use a UTF-8 CSV with a header row, at most 100,000 data rows and at most 50 MB. One website column suffices. Check the first 20 rows and select the URL column when needed. Extra columns remain on the source row. Never include credentials or unrelated contact data. File contents and selected column identify a repeat upload. Download **Row report** for invalid rows and duplicates. Select the import name to filter websites.

The reader requests public HTTPS pages only. It checks robots rules, TLS, public addresses and redirects, reads the final property and follows up to five relevant links. HTTP-only or inaccessible sites may require review. It does not log in, run page scripts or probe for hidden files. A temporary failure retries after 15 minutes, two hours and 24 hours, respecting longer provider waits. A 410 response confirms removal. A 404 alone requires review.

A current Drupal 7 generator marker on the final property or a signed-off operator document is mandatory. Open **Needs review → website → Add evidence** and supply the current document URL, observation date, excerpt, confirmation and explanation. Match the exact property, including a subsite path. Use the same form to correct operator name or HQ. The worker reruns outstanding checks. Conflicts require resolution at source. Previous decisions remain visible.

AI reviews every technically verified property, with cached results reused for unchanged inputs. It must cite the collected pages. The service checks the quotes, then applies the market, site type and content rules. A rich informational website can pass without complex features. Formal bids stay out of this pipeline.

## Release inventory

Enable scheduled release in **Settings** to fill up to ten slots each weekday from 10:00 fixed CET. **Release to CRM** requests the remaining slots for the current weekday. The worker prioritizes the oldest qualified properties from fully staged imports after the initial screening pass. It rechecks CRM matches and suppression and refreshes evidence over seven days old. The preview clock determines the release day. A fixed preview clock cannot advance to a new release day.

Each release creates a Main CRM company lead and preserves the Drupal offer and evidence. Open the company and follow **View Drupal verification and AI evidence** for the source pages and history. The worker never finds people, enrolls contacts, sends messages, creates tasks or writes to Apollo.

## Controlled pilot prerequisites

Keep simulation for preview. For a separately approved public-site pilot use a separate database, real clock and the same environment on the web and worker processes. A fixed preview clock blocks the controlled worker. Leave release disabled while validating. Do not store secrets in the repository.

| Environment setting | Purpose |
|---|---|
| CALIBRE_DRUPAL_MODE | Defaults to simulation. Controlled reads require the value `controlled`. |
| CALIBRE_DRUPAL_CONTACT | Public contact identifier for the reader user agent |
| CALIBRE_DRUPAL_MODELS | JSON object mapping each approved pinned model ID to two positive numbers, USD per million input and output tokens, in that order |
| OPENAI_API_KEY | Existing provider credential from the approved runtime environment |

Choose a configured model in Settings and set positive daily and per-import limits in USD. Both default to zero. Verify model prices before approval. The preview displays a conservative first-pass ceiling per upload. The worker reserves a ceiling for each request and accounts for reported tokens at configured rates. Refreshes with changed input can incur additional cost. On exhaustion, use **Retry AI queue** after capacity is available. A provider refusal pauses screening. Check the configured model and account before resuming. Unknown outcomes retain the reservation. Check provider records before using **Confirm AI request reconciled**, which permits another call and retains the conservative charge.

Before bulk use, audit around 100 independently labeled properties across passes, failures, hidden versions, redirects and subsites. Compare quotes with source pages, examine false approvals and rejections, verify cost and inventory yield, then decide whether to enable scheduled release. Automatic discovery, contact enrichment and outbound activation remain separate.
