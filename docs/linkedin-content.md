# LinkedIn Content implementation

## Repository mapping

The commercial specification supplied by the operator governs editorial behavior. The workspace uses the existing React shell, Material UI, TanStack Query, Django sessions and CSRF, PostgreSQL, and the Django worker loop. The editor uses local component state. An editorial run uses database-backed stage receipts in that worker. The repository has an Apollo simulator but no AI/search adapter, durable generic job model, or configured private upload storage. The module uses a typed fixture provider and Django private file storage for preview.

The work surface uses the existing ink, blue, paper, cool gray, and status palette with system typography. A single seven-row schedule anchors the page, with the selected draft in a separate reading panel and research details below the copy. The layout stacks at narrower widths.

## Phases

1. Read the commercial specification and repository instructions, map the runtime, and run baseline checks.
2. Build author-scoped records, transactional services, stage receipts, fixture providers and the weekly scheduler.
3. Build the week, draft review, voice and materials screens.
4. Verify PostgreSQL, the UI build, and the fixture preview. Record the acceptance results below.

## Verification

Baseline passed before implementation with 52 PostgreSQL tests, 3 frontend tests, lint, type checking and the production build. No pre-existing failures appeared.

The clean PostgreSQL 17 migration applied `linkedin.0001_initial`. Two consecutive demo runs produced the seven distinct dates of 14–20 December 2026 with one batch and seven selected revisions. The fixture deliberately withholds an unsupported commercial claim and fills its slot with a cleared replacement. The remaining cleared reserve and a stored image are available in the interface.

| Acceptance item | Proof |
| --- | --- |
| Complete Saturday batch | `test_saturday_cutoff_amsterdam_and_automatic_worker` covers the weekday stage boundary, Amsterdam midnight and DST, saved cutoff, seven dates and replay. A clean database demo confirmed 7/7 twice. |
| Three-stage workflow | `test_checker_cites_underlying_material_and_replaces_blocked_draft` checks the stage receipts, exact claim locator, the actual source and a rejected draft with a cleared replacement. |
| Defensible copy and assets | The unavailable-source, borrowed-personal-facts, exhausted-backup and uploaded-asset tests cover permission, authorship, missing or mismatched files and partial release. |
| Review and handoff | The approval/scheduling test and authenticated loopback smoke exercise review, approval, copy eligibility, manual scheduling, revision changes, a date-sensitive move, schedule update tracking and the prior confirmation. The HTTP check also downloads the private image. |
| Stability and concurrency | The cutoff replay and recovery tests cover deduplication, a timed-out stage, compare-and-set protection and stable released slots. PostgreSQL uniqueness and row locks enforce the write boundaries. |
| Voice and improvement | The voice isolation and next-run tests verify approved examples, explicit topic direction and a new voice version on the correct author. Stefan still needs to judge whether representative drafts sound like him. |
| Permissions and failure recovery | Authenticated API tests exercise CSRF, a different author, a private download and recoverable timeouts. The fixture provider performs no external calls. |
| Browser review | The browser access host was unavailable and the native Safari continuation expired. The authenticated loopback smoke passed. Manual visual checks remain open for the laptop layout, keyboard focus and actual clipboard interaction. |

Final verification passed with 62 PostgreSQL tests, 3 frontend tests, lint, type checking and the production build.

```sh
./.venv/bin/python manage.py check
./.venv/bin/python manage.py makemigrations --check --dry-run
./.venv/bin/python manage.py test gtm.linkedin.tests
./.venv/bin/python manage.py test
npm --prefix frontend run lint
npm --prefix frontend run typecheck
npm --prefix frontend test
npm --prefix frontend run build
```

## Start and demo

Use the PostgreSQL setup in the README. Then run the following from the repository root.

```sh
./.venv/bin/python manage.py migrate
npm --prefix frontend run build
./.venv/bin/python manage.py linkedin_demo --username preview
./.venv/bin/python manage.py runserver 127.0.0.1:8000
```

Open [LinkedIn Content](http://127.0.0.1:8000/linkedin/). Only the explicit demo command and tests generate sample posts. The standard worker skips sample runs. The demo command also accepts `--monday YYYY-MM-DD` and prints sign-in credentials when it creates a fixture user. Keep the fixture clock for a reproducible week. Run the server and worker with `CALIBRE_PREVIEW_TIME=""` to exercise the scheduler against the system clock. Private files default to `.private-media/`; set `CALIBRE_PRIVATE_MEDIA` to use a separate directory for an isolated database.

## ChatGPT subscription setup

The local preview supports [Sign in with ChatGPT](https://developers.openai.com/siwc/token-sharing-open-source) for an eligible account. It uses the official direct OAuth flow and the account-specific model catalog. Keep provider storage owner-only and outside version control. The default local storage is `.chatgpt-editorial/`. Set `CALIBRE_CHATGPT_STORAGE` to an isolated private directory for a separate installation. The local OAuth origin defaults to `http://127.0.0.1:8000`. Set `CALIBRE_CHATGPT_ORIGIN` to the exact loopback origin if you change ports.

1. Open [LinkedIn Content](http://127.0.0.1:8000/linkedin/) and expand **ChatGPT subscription**. Select **Continue with ChatGPT** and authorize plan usage for the intended account.
2. Open [ChatGPT Usage](https://chatgpt.com/settings/usage). On a personal plan, turn off app credit use and keep this app’s weekly limit below 100%, such as 25%. A Business workspace administrator must verify that the member has included usage and cannot use workspace credits. Calibre GTM requires your confirmation because the public OAuth API does not expose those credit settings. [OpenAI’s account usage guide](https://help.openai.com/en/articles/20001542-using-your-chatgpt-plan-in-other-apps-and-sites)
3. Confirm the settings in Calibre GTM and select **Enable subscription usage**. The account model catalog determines the available models. The editorial worker uses the real Amsterdam calendar for connected runs. If the upcoming week already contains a released fixture batch, use **Find a week by its Monday** under **Cutoff and future topics** to select an unused week, or wait for the following one.

Start the web app and the dedicated editorial worker in separate terminals. Weekly generation requires enabled ChatGPT usage. The standard simulator worker cannot pick up ChatGPT jobs. Leave the editorial worker running while you use LinkedIn Content. If a previous sample run has no completed steps, stop it and click **Run now** after enabling ChatGPT.

Weekly review warns if a step stays queued for 30 seconds, a retry is overdue by 30 seconds or a running step has no update for five minutes. These warnings measure progress. A busy worker can also cause a delay. Check the worker terminal for errors before starting another process. Scheduled Friday waits are expected.

```sh
./.venv/bin/python -m pip install -r requirements.txt
npm --prefix frontend run build
./.venv/bin/python manage.py runserver 127.0.0.1:8000 --noreload
./.venv/bin/python manage.py runworker --editorial --loop
```

| Stage | Default | Reasoning effort |
| --- | --- | --- |
| Public web research and topic planning | GPT-6.2 Sol | Medium |
| Voice-matched draft | GPT-6.1 Terra | Low |
| Independent fact and editorial review | GPT-6.2 Sol | Medium |

If Terra is unavailable, the writer can use GPT-6.2 Sol or GPT-6.1 Sol at low effort. Research and validation can use GPT-6.1 Sol at medium effort. Each alternative must be listed for the signed-in account. Operator overrides are available through `CALIBRE_LINKEDIN_RESEARCH_MODEL`, `CALIBRE_LINKEDIN_WRITER_MODEL` and `CALIBRE_LINKEDIN_REVIEW_MODEL`. A configured model must also be listed for the account. Astra is opt-in. The model defaults are based on the [OpenAI model catalog](https://developers.openai.com/api/docs/models), including Terra’s natural writing specialization. Review actual voice fidelity on the first batch.

The worker makes a single public research request for the batch, without founder materials, and requests [web search sources](https://developers.openai.com/api/docs/guides/tools-web-search/). It prefers inline HTTPS citations. When annotations are absent it labels HTTPS links from completed search actions as consulted sources. Both are suggestions for topic research. Links from generated prose alone do not qualify. LinkedIn checks [streamed search completion events](https://developers.openai.com/api/reference/resources/responses/streaming-events) and completed output items alongside the final response. A failed call cannot supply consulted sources, and an interrupted stream cannot unlock drafting. A missing completed search, empty output or missing usable links each produce a distinct error. Zero reported calls means the worker received no search record. This alone cannot establish a permissions problem. The error includes the model, call count, failure count and number of usable HTTPS references. After updating the worker code, restart the editorial loop before retrying with **Run now**. For publication evidence, attach an approved excerpt with provenance through Materials. Writer and checker requests use bounded context, successful stages are saved, and a quota error stops the run until you retry. Completed batches remain stable. An OAuth token is the only OpenAI credential used by this provider.

### Verification with the connected account

The local tests exercise signed token verification, model routing, stage contracts, quota handling and retry through mocked OpenAI responses. For briefs, posts and reviews, the worker asks for one JSON object in the prompt and validates the returned text locally. If brief generation fails after research, **Run now** reuses the stored summary and links. Check the reported stage, model and error category before retrying. Verify generation and usage accounting on the intended account. For the first batch, use synthetic editorial inputs with one supported claim and one unsupported claim. Check the citation history, verify the unsupported claim stays out of the ready queue, inspect the writing style and confirm Calibre GTM usage in ChatGPT Settings. The local preview does not publish to LinkedIn.

## Quote cards

Run the normal Python dependency install, migrate PostgreSQL and rebuild the frontend. Restart both Django and the worker with the same private media root. The renderer uses the bundled static Inter fonts and license under `gtm/linkedin/quote_cards/fonts/`. No browser, image API, network calls or credentials are required to render cards.

1. Open **LinkedIn Content → Voices** and select a saved voice. Enter the display name and handle. Upload an optional JPEG or PNG up to 5 MB and 16 megapixels. An empty picture uses initials. Save the card profile.
2. Enable automatic previews on the profile if desired. Newly selected text posts and new or edited text drafts queue a preview. The existing worker processes up to ten pending cards per editorial pass. It recovers abandoned two-minute leases and tries transient failures up to three times. Use the regular offline worker for preview. Existing posts can generate manually at any time.
3. In **Weekly review**, select a saved draft and open **Generate quote card** or **Review or edit card**. Select a suggestion, use the full post or type a custom quote. Select the author and generate the PNG. Click the picture to inspect full resolution. Editing the quote leaves the post unchanged.
4. **Download PNG** exports the same private 1600 × 1600 file shown in the preview. A download does not approve a revision. Confirm the exact wording, author and rights before applying. The claim checker locates claims in the post copy only. Check any independent assertions in the image manually.
5. **Apply as new revision** replaces any existing visual attachment in a new revision. Run editorial review again and approve before manual handoff. Previous revisions and scheduling confirmations retain their images. If the post was scheduled, manually update LinkedIn. Editing the draft leaves its existing quote card on the old revision.

The existing writer can supply a standalone hook of up to 15 words during its usual response. The optional field is validated separately. For older or manually written posts the local selector ranks verbatim lines by relevance and readability. It cannot paraphrase. When no suitable line exists, enter one. Manual quotes may exceed 15 words if the text fits. Explicit line breaks consume height. Shorten long words or remove breaks if the minimum font size is reached. Use English letters, numbers and ordinary punctuation.

### Maintenance and verification

Generated images use private storage under `linkedin/quote-cards/`. Normalized profile pictures use `linkedin/avatars/`. Applied images are retained with Materials and excluded from writer research. Restore a missing attachment with **Restore exact PNG** while its original inputs are still available. If the profile or renderer changed and the checksum cannot be matched, create and approve a new revision.

Run `./.venv/bin/python manage.py cleanup_quote_cards --dry-run` to inspect expired previews and orphaned files. Run without the flag to remove unapplied previews older than 30 days and unreferenced files older than one day. The command does not remove historical applied images. Cleanup is an explicit maintenance command and has no separate scheduler.

The Classic Dark template is version 1. Bump the version when changing the rendering inputs, font files, layout or encoding. The static Inter instances use the Google Fonts Inter source at optical size 14 and weights 400 and 700. Keep font files and native rendering dependencies consistent across the web and worker environments. The six synthetic reference PNGs under `gtm/linkedin/quote_cards/references/` cover short, typical, multiline and longer quotes, punctuation, initials and a long author name. Inspect visual changes before replacing them.

Run `./.venv/bin/python manage.py test gtm.linkedin.test_cards` against PostgreSQL for focused verification. The tests isolate generated media from the private preview directory.

## Writing styles

Open Materials to inspect writing references and their analysis. Open
Voices to edit matching topics, instructions and which author voices may
use a profile. Other accounts can import their own copy using **Import
writing library**. The equivalent command for both channels is
`./.venv/bin/python manage.py install_styles USERNAME`. Repeating it preserves
edited versions. An empty library pauses generation.

For a refresh, open the source links, review the text, update the analysis
and confirm verification before saving. LinkedIn needs five distinct post
links across verified, enabled references. Only add samples cleared for use.
The writer receives the saved analysis, without fetching the links.

Automatic selection matches words in each brief to the profile topics.
A manual selection applies to the whole new LinkedIn week or a single Blog
article. The saved draft shows its writing instructions. Profile edits apply
to future runs. The independent reviewer can request up to two style
corrections before the draft is held. Review factual findings separately.

## Resuming a saved week

When a failed or stopped week has completed steps, **Resume generation** continues the same run. The worker skips completed items. A Writer entry after a review can be a requested revision. It retains the original copy and review. The new revision requires its own review, and unfinished drafts still need review. These remaining requests can consume subscription usage.

The worker handles single JSON code fences, literal paragraph breaks and trailing commas locally. It ignores commentary when reading the final answer. If the result is still malformed or fails the required field checks, the worker pauses for a manual retry. Restart an older editorial worker before resuming so it loads the updated parser. Use Ctrl+C in the worker terminal and run `./.venv/bin/python manage.py runworker --editorial --loop`.
