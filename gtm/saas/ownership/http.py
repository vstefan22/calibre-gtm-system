"""Read-only public HTTPS transport. Pin the validated address for the TLS connection."""

import hashlib
import http.client
import time
import zlib
from datetime import timedelta
from urllib.parse import urljoin
from urllib.robotparser import RobotFileParser

from django.conf import settings
from django.db import connection
from django.utils.timezone import now

from ..models import OwnershipRequest, OwnershipSourceCache

from gtm.public_http import retrieve, retry_seconds, validate

AGENT = "CalibreOwnership"


class Reader:
    def __init__(self, job):
        self.job = job
        self.deadline = time.monotonic() + 90
        self.remaining = max(0, 24 - job.requests.filter(cycle=job.cycle, cached=False, status__isnull=False).count())
        self.transient = False
        self.retry_after = 0
        self.rules = {}
        self.stopped = set()

    def record(self, source, url, **fields):
        OwnershipRequest.objects.create(
            investigation=self.job, cycle=self.job.cycle, source=source, url=url[:1200], **fields
        )

    def once(self, source, url, hosts, headers):
        host = validate(url, hosts).hostname
        key = hashlib.sha256((self.job.scope + url).encode()).hexdigest()
        started = time.monotonic()
        if started >= self.deadline or host in self.stopped:
            return None
        cached = OwnershipSourceCache.objects.filter(pk=key, expires__gt=now()).first() if self.job.cycle == 1 else None
        if cached:
            data = zlib.decompress(bytes(cached.body))
            self.record(source, url, status=200, cached=True, digest=hashlib.sha256(data).hexdigest())
            return 200, {}, data
        if self.remaining <= 0:
            return None
        lock = int.from_bytes(hashlib.sha256(host.encode()).digest()[:8], "big", signed=True)
        with connection.cursor() as cur:
            cur.execute("SELECT pg_try_advisory_lock(%s)", [lock])
            locked = cur.fetchone()[0]
            until = min(self.deadline, time.monotonic() + 5)
            while not locked and time.monotonic() < until:
                time.sleep(0.35)
                cur.execute("SELECT pg_try_advisory_lock(%s)", [lock])
                locked = cur.fetchone()[0]
            if not locked:
                self.transient = True
                self.record(source, url, error="Host busy")
                return None
            try:
                cooldown = OwnershipSourceCache.objects.filter(pk="wait:" + str(lock), expires__gt=now()).first()
                if cooldown:
                    self.transient = True
                    self.retry_after = max(self.retry_after, int((cooldown.expires - now()).total_seconds()) + 1)
                    self.stopped.add(host)
                    self.record(source, url, error="Host cooldown")
                    return None
                self.remaining -= 1
                status, h, data = retrieve(url, hosts, min(10, max(0.1, self.deadline - started)), headers)
                retry = retry_seconds(h.get("Retry-After", ""))
                if status in (408, 429) or status >= 500 or retry:
                    self.transient = True
                    self.stopped.add(host)
                    self.retry_after = max(self.retry_after, retry)
                    OwnershipSourceCache.objects.update_or_create(
                        pk="wait:" + str(lock),
                        defaults={"body": b"", "expires": now() + timedelta(seconds=max(60, retry))},
                    )
                if status == 200:
                    OwnershipSourceCache.objects.update_or_create(
                        pk=key,
                        defaults={
                            "body": zlib.compress(data),
                            "expires": now() + timedelta(days=1 if url.endswith("robots.txt") else 7),
                        },
                    )
                self.record(
                    source,
                    url,
                    status=status,
                    duration_ms=int((time.monotonic() - started) * 1000),
                    digest=hashlib.sha256(data).hexdigest() if data else "",
                    error="" if status < 400 else f"HTTP {status}",
                )
                return status, h, data
            except (OSError, http.client.HTTPException, ValueError) as exc:
                self.transient |= isinstance(exc, (OSError, http.client.HTTPException))
                self.stopped.add(host)
                self.record(
                    source,
                    url,
                    status=0,
                    error=type(exc).__name__,
                    duration_ms=int((time.monotonic() - started) * 1000),
                )
                return None
            finally:
                time.sleep(0.25)
                cur.execute("SELECT pg_advisory_unlock(%s)", [lock])

    def robots(self, source, url, hosts, headers):
        for _ in range(4):
            try:
                validate(url, hosts)
            except ValueError:
                return None
            result = self.once(source, url, hosts, headers)
            if not result or result[0] not in (301, 302, 303, 307, 308):
                return result
            url = urljoin(url, result[1].get("Location", ""))
        return None

    def get(self, source, url, hosts, *, website=False, auth=None):
        headers = {
            "User-Agent": (AGENT + "/1.0 " + settings.SAAS_OWNERSHIP_CONTACT).strip(),
            "Accept-Encoding": "identity",
        }
        if auth:
            headers["Authorization"] = auth
        for _ in range(4):
            try:
                u = validate(url, hosts)
            except ValueError:
                self.record(source, "", error="Rejected URL or redirect")
                return None
            if website:
                if u.hostname not in self.rules:
                    robots = "https://" + u.hostname + "/robots.txt"
                    result = self.robots(source, robots, hosts, headers)
                    rule = RobotFileParser()
                    if result and result[0] in (200, 404, 410):
                        rule.parse(result[2].decode(errors="replace").splitlines())
                    self.rules[u.hostname] = rule
                rule = self.rules[u.hostname]
                if not rule.can_fetch(AGENT, url) or rule.crawl_delay(AGENT) or rule.request_rate(AGENT):
                    self.record(source, url, error="Access restricted or robots unavailable")
                    return None
            result = self.once(source, url, hosts, headers)
            if not result:
                return None
            status, h, data = result
            if status == 200:
                return url, data.decode("utf-8", errors="replace").replace("\x00", "")
            if status not in (301, 302, 303, 307, 308) or not h.get("Location") or auth:
                return None
            url = urljoin(url, h["Location"])
        return None
