"""Bounded read-only site inspection. Only the final submitted property proves its version."""

import hashlib
import re
import time
from urllib.parse import urljoin, urlsplit
from urllib.robotparser import RobotFileParser

from django.conf import settings
from django.db import connection

from gtm.public_http import retrieve, retry_seconds
from gtm.saas.ownership.sources.website import Page

from .imports import normalize
from .models import Fetch


class Stop(Exception):
    def __init__(self, reason, status="review", delay=0):
        super().__init__(reason)
        self.status = status
        self.delay = delay


class Document(Page):
    def __init__(self):
        super().__init__()
        self.generators = []

    def handle_starttag(self, tag, attrs):
        super().handle_starttag(tag, attrs)
        values = dict(attrs)
        if tag == "meta" and (values.get("name") or "").lower() == "generator":
            self.generators.append((values.get("content") or "")[:250])


def detect(markers):
    versions = set()
    for text in markers:
        match = re.match(r"^\s*Drupal\s+v?(\d+)(?=[.\s(]|$)", text, re.I)
        if match:
            versions.add(match[1])
        elif re.match(r"^\s*(WordPress|Joomla|Ghost|Wix|Shopify)\b", text, re.I):
            versions.add("other")
    if len(versions) > 1:
        return "conflict"
    return "unknown" if not versions else "pass" if versions == {"7"} else "fail"


def fixture(url):
    host = urlsplit(url).hostname
    if not host.endswith(".example"):
        raise Stop("Synthetic websites only")
    key = host.split(".")[0]
    if key.startswith("timeout"):
        raise TimeoutError
    if key.startswith("redirect"):
        return 301, {"location": "https://destination.example/archive/"}, b""
    if key.startswith("dead"):
        return 410, {}, b""
    if key.startswith("blocked"):
        return 403, {}, b""
    version = "Drupal 7"
    if key.startswith("hidden"):
        version = "Drupal"
    if key.startswith("modern") and not urlsplit(url).path.startswith("/legacy"):
        version = "Drupal 10"
    name = key.replace("-", " ").title() + " Association"
    hq = "DE" if key.startswith("foreign") else "GB" if key.startswith("uk") else "US"
    text = f"{name}. Headquarters in {hq}. We publish educational resources and membership programs."
    if key.startswith("personal"):
        text = "My personal blog about my holidays."
    if key.startswith("minimal"):
        text = f"{name}. Contact us."
    headers = {"x-generator": "Drupal 10"} if key.startswith("conflict") else {}
    return (
        200,
        headers,
        f'<meta name="generator" content="{version}"><p>{text}</p>'.encode(),
    )


class Reader:
    def __init__(self, candidate, config):
        self.c = candidate
        self.config = config
        self.robots = {}
        self.deadline = time.monotonic() + 150
        self.remaining = 24

    def get(self, url):
        host = urlsplit(url).hostname
        if self.remaining <= 0 or time.monotonic() > self.deadline:
            raise Stop("Website request limit reached")
        self.remaining -= 1
        log = dict(candidate=self.c, attempt=self.c.lease, url=url)
        try:
            if self.config.mode == "simulation":
                status, headers, data = fixture(url)
            else:
                lock = int.from_bytes(
                    hashlib.sha256(host.encode()).digest()[:8], "big", signed=True
                )
                with connection.cursor() as cursor:
                    cursor.execute("SELECT pg_try_advisory_lock(%s)", [lock])
                    if not cursor.fetchone()[0]:
                        raise Stop("Host busy", "retry", self.config.interval)
                    try:
                        status, headers, data = retrieve(
                            url,
                            {host},
                            10,
                            {
                                "User-Agent": f"CalibreDrupal ({settings.DRUPAL_CONTACT})",
                                "Accept-Encoding": "identity",
                            },
                        )
                    finally:
                        time.sleep(self.config.interval)
                        cursor.execute("SELECT pg_advisory_unlock(%s)", [lock])
        except (ValueError, OSError) as exc:
            Fetch.objects.create(**log, detail=type(exc).__name__)
            raise Stop(
                "Unavailable website"
                if isinstance(exc, OSError)
                else "Unsafe or unsupported response",
                "retry" if isinstance(exc, OSError) else "review",
            ) from exc
        headers = {k.lower(): v for k, v in headers.items()}
        Fetch.objects.create(
            **log,
            status=status,
            detail=headers.get("location", "")[:500],
            fingerprint=hashlib.sha256(data).hexdigest(),
        )
        if status in (408, 429) or status >= 500:
            raise Stop(
                f"Temporary HTTP {status}",
                "retry",
                min(2592000, retry_seconds(headers.get("retry-after", ""))),
            )
        return status, headers, data

    def read(self, url):
        for _ in range(6):
            host = urlsplit(url).hostname
            if self.config.mode != "simulation":
                if not settings.DRUPAL_CONTACT:
                    raise Stop("Configure the public reader contact")
                if host not in self.robots:
                    status, _, body = self.get("https://" + host + "/robots.txt")
                    if status not in (200, 404, 410):
                        raise Stop("Cannot verify robots policy")
                    policy = RobotFileParser()
                    policy.parse(body.decode("utf-8", "replace").splitlines())
                    self.robots[host] = policy
                policy = self.robots[host]
                if (
                    not policy.can_fetch("CalibreDrupal", url)
                    or policy.request_rate("CalibreDrupal")
                    or (policy.crawl_delay("CalibreDrupal") or 0) > self.config.interval
                ):
                    raise Stop("Restricted by robots policy")
            status, headers, data = self.get(url)
            if status in (301, 302, 303, 307, 308) and headers.get("location"):
                url = normalize(urljoin(url, headers["location"]))
                continue
            if status == 410:
                raise Stop("Property removed (410)", "rejected")
            if status != 200:
                raise Stop(f"HTTP {status} requires verification")
            page = Document()
            page.feed(data.decode("utf-8", "replace"))
            text = " ".join(" ".join(page.text).split())
            if not text or re.search(
                r"verify you are human|enable javascript to (?:continue|run)|checking your browser|captcha challenge",
                text,
                re.I,
            ):
                raise Stop("No accessible website content")
            if headers.get("x-generator"):
                page.generators.append(headers["x-generator"][:250])
            return url, page, text[:8000]
        raise Stop("Too many redirects")

    def collect(self, evidence, documented):
        url, page, text = self.read(self.c.url)
        state = detect(page.generators)
        evidence.update(url=url, live=True, markers=page.generators[:10], version=state)
        if state == "conflict" or (state == "fail" and documented):
            raise Stop("Conflicting current technology evidence")
        if state == "fail":
            raise Stop("Confirmed different CMS or Drupal version", "rejected")
        if state != "pass" and documented != url:
            raise Stop(
                "Attach current operator documentation for Drupal 7 on this property"
            )
        links = {}
        for href in page.links:
            try:
                link = normalize(urljoin(url, href or ""))
            except ValueError:
                continue
            if link == url or urlsplit(link).hostname != urlsplit(url).hostname:
                continue
            for rank, pattern in enumerate(
                [
                    "about|who-we-are",
                    "contact|headquarter",
                    "service|program",
                    "member|resource",
                    "news|publication|event",
                ]
            ):
                if re.search(pattern, urlsplit(link).path, re.I):
                    links.setdefault(rank, link)
                    break
        pages = [dict(url=url, text=text)]
        for link in list(dict.fromkeys(links[i] for i in sorted(links)))[
            : self.config.pages - 1
        ]:
            try:
                final, _, body = self.read(link)
                if urlsplit(final).hostname == urlsplit(url).hostname and final not in [
                    p["url"] for p in pages
                ]:
                    pages.append(dict(url=final, text=body[:5000]))
            except Stop as exc:
                if exc.status == "retry":
                    raise
        return pages
