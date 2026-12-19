import json
import re
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlencode, urlsplit, urlunsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from django.conf import settings

from .services import browser_url

BRAVE = "brave"
TAVILY = "tavily"
PROVIDERS = (BRAVE, TAVILY)


class SourceUnavailable(Exception):
    pass


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def request_json(url, *, headers=None, payload=None):
    data = json.dumps(payload).encode() if payload is not None else None
    try:
        request = Request(url, headers={"Accept": "application/json", **(headers or {})}, data=data)
        with build_opener(NoRedirect()).open(request, timeout=12) as response:
            content = response.read(2_000_001)
        if len(content) > 2_000_000:
            raise SourceUnavailable("Provider response was too large.")
        return json.loads(content)
    except HTTPError as error:
        code = error.code
        error.close()
        raise SourceUnavailable(f"Provider returned HTTP {code}.") from None
    except (URLError, TimeoutError, OSError, ValueError):
        raise SourceUnavailable("Provider could not return usable results.") from None


def key_for(provider):
    return settings.RESCUE_BRAVE_KEY if provider == BRAVE else settings.RESCUE_TAVILY_KEY


def search(provider, query):
    token = key_for(provider)
    if provider == BRAVE:
        data = request_json(
            "https://api.search.brave.com/res/v1/web/search?" + urlencode(
                {"q": query, "count": 20, "freshness": "py"},
            ),
            headers={"X-Subscription-Token": token},
        )
        web = data.get("web", {}) if isinstance(data, dict) else {}
        rows = web.get("results", []) if isinstance(web, dict) else []
    else:
        data = request_json("https://api.tavily.com/search", headers={
            "Authorization": f"Bearer {token}", "Content-Type": "application/json",
        }, payload={
            "query": query, "search_depth": "basic", "auto_parameters": False,
            "max_results": 20, "include_raw_content": False, "include_answer": False,
        })
        rows = data.get("results", []) if isinstance(data, dict) else []
    if not isinstance(rows, list):
        raise SourceUnavailable("Provider returned invalid search results.")
    return [row for row in rows if isinstance(row, dict)]


def url_identity(url):
    if not browser_url(url):
        return "", ""
    parsed = urlsplit(url)
    host = parsed.hostname.removeprefix("www.")
    path = parsed.path.rstrip("/")
    if host == "apps.apple.com":
        match = re.search(r"/id(\d+)(?:/|$)", path)
        return (f"ios:{match[1]}", f"https://apps.apple.com/app/id{match[1]}") if match else ("", "")
    if host == "play.google.com":
        package = parse_qs(parsed.query).get("id", [""])[0]
        if path == "/store/apps/details" and re.fullmatch(r"[\w.]{1,180}", package):
            return f"android:{package}", f"https://play.google.com/store/apps/details?id={package}"
        return "", ""
    canonical = urlunsplit(("https", host, path, "", ""))
    return f"url:{canonical}", canonical


def candidates(row, explicit=None):
    """Extract product identities from source URLs and titles, never treat snippets as proof."""
    url = row.get("url")
    if not isinstance(url, str) or not browser_url(url):
        return []
    if explicit:
        return [(*explicit, url)]
    key, canonical = url_identity(url)
    title = row.get("title")
    title = title.strip() if isinstance(title, str) else ""
    parsed = urlsplit(canonical)
    path = parsed.path.split("/")
    if key.startswith(("ios:", "android:")):
        name = re.split(r"\s+(?:on the App Store|[-–|]\s*Apps on Google Play)", title)[0].strip()
        return [([key], name or key.split(":", 1)[1], canonical, url)]
    if parsed.hostname == "github.com" and len(path) >= 5 and path[3] in ("issues", "discussions"):
        owner, project = path[1:3]
        if owner and project:
            project_url = f"https://github.com/{owner}/{project}"
            return [([f"url:{project_url.casefold()}"], project, project_url, url)]
    host = parsed.hostname or ""
    if host in {"g2.com", "capterra.com", "capterra.nl", "trustpilot.com"}:
        match = re.search(r"/products/(?:\d+/)?([^/]+)|/review/([^/]+)|/p/\d+/([^/]+)", parsed.path)
        if match:
            slug = next(group for group in match.groups() if group)
            keys = [f"listing:{host}:{slug.casefold()}"]
            name = slug.replace("-", " ")
            if host == "trustpilot.com" and "." in slug:
                keys.insert(0, f"url:https://{slug.casefold()}")
            return [(keys, name, "", url)]
    if host.startswith(("support.", "community.", "forum.", "feedback.", "discuss.", "bugs.")):
        domain = host.split(".", 1)[1]
        return [([f"url:https://{domain}"], domain.split(".", 1)[0], f"https://{domain}", url)]
    return []
