import json
import re
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit
from ..decisions import classify, norm

BLOCK = {"p", "div", "li", "section", "h1", "h2", "h3", "footer", "br", "title", "tr", "article"}
PATHS = re.compile(r"about|company|who-we-are|legal|privacy|terms|subsidiar|acquisition|investor|our-business", re.I)
OPERATIONS = re.compile(
    r"\b(we (?:manufacture|develop|design|produce|build)|manufacturer of|software (?:provider|company)|industrial (?:company|group)|provider of (?:software|technology)|technology company)\b",
    re.I,
)


class Page(HTMLParser):
    def __init__(self):
        super().__init__()
        self.text = []
        self.links = []
        self.skip = False
        self.structured = False
        self.json = []
        self.title = False
        self.heading = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag in ("script", "style", "noscript", "template", "svg"):
            self.skip = True
            self.structured = attrs.get("type") == "application/ld+json"
        if tag in ("title", "h1"):
            self.title = True
        if tag == "a" and attrs.get("href"):
            self.links.append(attrs["href"])
        if tag in BLOCK:
            self.text.append("\n")

    def handle_endtag(self, tag):
        if tag in ("script", "style", "noscript", "template", "svg"):
            self.skip = self.structured = False
        if tag in ("title", "h1"):
            self.title = False
        if tag in BLOCK:
            self.text.append("\n")

    def handle_data(self, data):
        if self.structured:
            self.json.append(data)
        if not self.skip:
            self.text.append(data)
            if self.title:
                self.heading.append(data)


def inspect(page, claim, source, url, emit):
    name = claim["name" if source == "company" else "parent"]
    heading = " ".join(page.heading)
    if len(norm(name)) >= 3 and (" " + norm(name) + " ") in (" " + norm(heading) + " "):
        emit(source, url, source + "_identity", heading)
    for blob in page.json:
        try:
            obj = json.loads(blob)
        except (ValueError, RecursionError):
            continue
        for org in obj if isinstance(obj, list) else [obj]:
            if isinstance(org, dict) and norm(str(org.get("name"))) == norm(name) and org.get("parentOrganization"):
                parent = org["parentOrganization"]
                if isinstance(parent, dict):
                    parent = parent.get("name")
                if parent:
                    kind = (
                        "affiliation"
                        if source == "company" and norm(str(parent)) == norm(claim["parent"])
                        else "conflict"
                    )
                    emit(source, url, kind, f"JSON-LD: {name} parentOrganization {str(parent)[:200]}")
    for line in re.split(r"\n|(?<=[.!?])\s+", "".join(page.text)):
        line = " ".join(line.split())
        if not 8 <= len(line) <= 700:
            continue
        kind = classify(line, claim, source)
        if not kind and norm(claim["parent"]) in norm(line) and source == "company":
            kind = "parent_mention"
        if kind:
            emit(source, url, kind, line)
        if source == "parent" and re.search(
            r"private equity|investment firm|capital partners|portfolio companies|venture capital", line, re.I
        ):
            emit(source, url, "financial_sponsor", line)
        if source == "company" and norm(claim["parent"]) and norm(claim["parent"]) in norm(line):
            if re.search(
                r"\b(?:subsidiary|division) of (?:the )?" + re.escape(norm(claim["parent"])) + r"\b", norm(line)
            ):
                emit(source, url, "subsidiary_statement", line)
            if re.search(r"\bpart of (?:the )?" + re.escape(norm(claim["parent"])) + r"\b", norm(line)):
                emit(source, url, "group_statement", line)
            if re.search(r"\bowned by " + re.escape(norm(claim["parent"])) + r"\b", norm(line)):
                emit(source, url, "ownership_statement", line)
        if (
            source == "parent"
            and OPERATIONS.search(line)
            and not re.search(
                r"\b(acquire|investment|invest|client|portfolio|partner|acquired|not|if|was|previously)\b", line, re.I
            )
            and (norm(name) in norm(line) or norm(name) in norm(heading))
        ):
            emit(source, url, "operating_parent", line)


def run(reader, claim, emit):
    for source, domain in (("company", claim["domain"]), ("parent", claim["parent_domain"])):
        if not domain or "." not in domain:
            continue
        hosts = {domain, "www." + domain}
        home = "https://" + domain + "/"
        queue = [home]
        visited = set()
        target = re.sub("[^a-z0-9]", "", claim["name"].lower())
        for _ in range(6):
            if not queue:
                break
            url = queue.pop(0)
            visited.add(url)
            res = reader.get(source, url, hosts, website=True)
            if not res:
                continue
            url, body = res
            visited.add(url)
            if url.endswith(".xml"):
                links = re.findall(r"<loc>\s*([^<\s]+)\s*</loc>", body)[:3000]
            else:
                page = Page()
                page.feed(body)
                inspect(page, claim, source, url, emit)
                links = page.links[:1500]
            if len(visited) <= 2:
                links = links + ["/sitemap.xml", "/about", "/legal", "/privacy"]
            for link in links:
                if not link or len(link) > 500:
                    continue
                try:
                    loc = urlsplit(urljoin(url, link))
                except ValueError:
                    continue
                if loc.hostname not in hosts or loc.scheme != "https" or loc.query:
                    continue
                dest = loc._replace(fragment="").geturl()
                if dest in visited or dest in queue:
                    continue
                if source == "parent" and len(target) > 3 and target in re.sub("[^a-z0-9]", "", loc.path.lower()):
                    queue.insert(0, dest)
                elif PATHS.search(loc.path) or loc.path == "/sitemap.xml":
                    queue.append(dest)
            queue.sort(
                key=lambda x: 0
                if source == "parent" and target and target in x.split("/", 3)[-1].lower()
                else 1
                if re.search(r"/(about|company|who-we-are|legal|subsidiaries|privacy)([-/]|$)", x)
                else 2
                if x.endswith(".xml")
                else 3
            )
            queue = queue[:30]
