"""Read-only public HTTPS transport. Pin the validated address for the TLS connection."""

import http.client
import ipaddress
import re
import socket
import ssl
from email.utils import parsedate_to_datetime
from urllib.parse import urlsplit

from django.utils.timezone import now

LIMIT = 2_000_000
TYPES = {
    "text/plain",
    "text/html",
    "application/xhtml+xml",
    "application/xml",
    "text/xml",
    "application/json",
    "application/vnd.api+json",
    "application/ld+json",
}


def validate(url, hosts):
    u = urlsplit(url)
    if (
        len(url) > 1200
        or u.scheme != "https"
        or u.hostname not in hosts
        or u.port not in (None, 443)
        or u.username is not None
        or "\\" in url
        or not url.isascii()
        or re.search(r"[\x00-\x20]", url)
    ):
        raise ValueError("Unsafe destination")
    return u


def retrieve(url, hosts, timeout, headers):
    u = validate(url, hosts)
    addresses = [
        ipaddress.ip_address(a[4][0])
        for a in socket.getaddrinfo(u.hostname, 443, type=socket.SOCK_STREAM)
    ]
    if not addresses or any(
        not a.is_global
        or a.is_multicast
        or a.is_reserved
        or getattr(a, "ipv4_mapped", None)
        for a in addresses
    ):
        raise ValueError("Non-public destination")
    ip = next((x for x in addresses if x.version == 4), addresses[0])
    client = http.client.HTTPSConnection(u.hostname, timeout=timeout)
    with socket.create_connection((str(ip), 443), timeout) as sock:
        client.sock = ssl.create_default_context().wrap_socket(
            sock, server_hostname=u.hostname
        )
        try:
            client.request(
                "GET",
                (u.path or "/") + ("?" + u.query if u.query else ""),
                headers=headers,
            )
            response = client.getresponse()
            data = b""
            if response.status == 200:
                if (
                    response.headers.get_content_type() not in TYPES
                    or response.headers.get("Content-Encoding", "identity")
                    != "identity"
                ):
                    raise ValueError("Unsupported response")
                data = response.read(LIMIT + 1)
                if len(data) > LIMIT:
                    raise ValueError("Response too large")
            return response.status, response.headers, data
        finally:
            client.close()


def retry_seconds(value):
    try:
        return max(
            0,
            int(value)
            if value.isdigit()
            else int((parsedate_to_datetime(value) - now()).total_seconds()),
        )
    except (ValueError, TypeError, OverflowError):
        return 0
