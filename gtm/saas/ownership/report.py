"""Offline report. Reference annotations are read only after research has finished."""

import re
from collections import Counter
from html import escape, unescape
from pathlib import Path
from django.utils.timezone import now


def report(checks, output, reference=None):
    baseline = {}
    if reference:
        html = Path(reference).read_text()
        for tr in re.findall(r"<tr data-key=.*?</tr>", html, re.S):
            company = re.search(r"<strong>(.*?)</strong>", tr)
            finding = re.search(r"<b [^>]*>(.*?)</b>(.*?)</td>", tr, re.S)
            if company and finding:
                comment = unescape(re.sub(r"<[^>]+>", " ", finding[2])).strip()
                baseline[unescape(company[1])] = (unescape(finding[1]), comment)
    data = {}
    for job in checks.prefetch_related("observations__source__decision", "requests", "evidence"):
        data[job.claim["domain"] or job.claim["name"]] = job
    counts = Counter()
    rows = []
    durations = network = cache = 0
    sources = Counter()
    for name in sorted(set(data) | set(baseline), key=str.casefold):
        job = data.get(name)
        original, comment = baseline.get(name, ("No reference", ""))
        if not job:
            outcome = "Outside ownership scope" if original == "Technology unclear" else "Missing comparison"
            cells = [escape(name), "—", escape(original), outcome, "No ownership research recorded", "—"]
        else:
            item = list(job.observations.all())[0].source
            decision = item.decision.status if item.decision else item.state
            requests = list(job.requests.all())
            evidence = [e for e in job.evidence.all() if e.cycle == job.cycle and e.source != "history"]
            seen = sum(r.cached for r in requests)
            count = sum(not r.cached and r.status is not None for r in requests)
            duration = sum(r.duration_ms for r in requests)
            durations += duration
            cache += seen
            network += count
            sources.update(r.source for r in requests if r.status == 200)
            detail = []
            for e in evidence:
                label = escape(e.kind.replace("_", " "))
                if e.url.startswith("https://"):
                    label = f'<a href="{escape(e.url)}" target="_blank" rel="noreferrer">{label}</a>'
                detail.append(f"<p>{label} · {escape(e.source)}<br>{escape(e.excerpt)}</p>")
            errors = Counter(r.error for r in requests if r.error)
            outcome = job.state.replace("_", " ")
            finding = escape(job.reason)
            if job.state == "confirmed_owned" and original not in {"Supported", "Correct owner"}:
                finding = "<strong>Check disagreement before enforcement.</strong> " + finding
            cells = [
                escape(name) + "<br><small>" + escape(decision) + "</small>",
                escape(job.claim["parent"] or "Unknown"),
                f"<b>{escape(original)}</b> {escape(comment)}",
                f"<b>{outcome}</b><br>{finding}",
                f"<details><summary>{len(evidence)} findings</summary>{''.join(detail)}</details>"
                + "<br>".join(escape(f"{n} × {err}") for err, n in errors.items()),
                f"{count} requests<br>{seen} cached<br>{duration / 1000:.1f}s I/O",
            ]
        counts[outcome] += 1
        rows.append("<tr>" + "".join(f"<td>{v}</td>" for v in cells) + "</tr>")
    result = f"""<!doctype html><html lang="en"><meta charset="utf-8"><title>Ownership comparison</title>
    <style>body{{font:15px/1.48 system-ui;margin:3%;color:#20374a}}table{{width:100%;border-collapse:collapse}}
    th{{background:#123743;color:white;text-align:left;position:sticky;top:0}}td,th{{padding:12px;vertical-align:top;border-bottom:1px solid #cad7db;overflow-wrap:anywhere}}td:first-child{{width:15%}}td:nth-child(3){{width:23%}}td:nth-child(5){{width:25%}}input{{padding:10px;width:280px;margin-bottom:16px}}summary{{cursor:pointer}}a{{color:#12685c}}</style>
    <h1>Independent ownership comparison</h1><p>{now():%Y-%m-%d %H:%M UTC} · {len(rows)} records · {len(data)} ownership checks · 0 paid credits</p>
    <p>{" · ".join(f"{n} {k}" for k, n in counts.items())}</p>
    <p>Automatic confirmation coverage {counts["confirmed owned"] / max(1, len(data)):.1%} of ownership checks. This measures coverage only. The rules were developed using this sample.</p>
    <p>{network} public requests · {cache} cache hits · {durations / 1000:.1f}s summed network time. Successful reads including cached responses and robots policies · {" · ".join(f"{escape(k)} {v}" for k, v in sorted(sources.items()))}</p>
    <p>The prior audit is included for comparison only. Missing evidence and pending retries leave ownership unresolved. Comparison cannot change screening decisions.</p>
    <input type="search" placeholder="Filter companies or findings" aria-label="Filter rows" oninput="for(const r of document.querySelectorAll('tbody tr'))r.hidden=!r.textContent.toLowerCase().includes(this.value.toLowerCase())">
    <table><thead><tr><th>Company and prior state</th><th>Reported parent</th><th>Prior audit</th><th>Independent result</th><th>Sources and limitations</th><th>Usage</th></tr></thead><tbody>{"".join(rows)}</tbody></table></html>"""
    Path(output).write_text(result)
