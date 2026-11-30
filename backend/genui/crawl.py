"""Bounded same-origin page discovery and measurements for the crawl metrics."""

from __future__ import annotations

import http.client
import ipaddress
import math
import re
import socket
import ssl
import time
from collections import Counter, deque
from collections.abc import Callable
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit, urlunsplit

from bs4 import BeautifulSoup, Tag

from accessibility_metrics.thresholds import THRESHOLDS, finding
from app.levels.level1_representation import _index_blocks
from app.model.level3_future.adapted_renderer import block_text, navigation_items
from app.model.level3_future.adapted_ui_spec import MAX_ITEMS

MAX_CRAWL_PAGES = 6
CRAWL_TIMEOUT_SECONDS = 5
MAX_CRAWL_RESPONSE_BYTES = 1_000_000
# Restrict crawl findings to the supported metrics from docs/metrics.pdf.
CRAWL_METRICS = ("J6", "J7", "J8", "J13", "N4", "N5", "N9")
# Only explicit equivalents count as the same concept. Extend this glossary as curricula are reviewed.
UNIT_TERMS = {
    "email": ("e-mail",),
    "website": ("web site",),
    "least common multiple": ("lowest common multiple",),
    "greatest common factor": ("highest common factor",),
}
_HELP_LABELS = {"help", "get help", "contact", "contact us", "support", "help and support"}
_PROSE_TAGS = {"p", "li", "h1", "h2", "h3", "h4", "h5", "h6", "blockquote"}
_LANDMARKS = ("header", "nav", "main", "aside", "footer")
_LABEL_STOPWORDS = {"a", "an", "and", "the", "of", "to", "for", "in", "on", "read", "open", "view"}
_SKIP_EXTENSIONS = {
    ".7z", ".avi", ".css", ".csv", ".doc", ".docx", ".gif", ".gz", ".ico", ".jpeg", ".jpg",
    ".js", ".json", ".mp3", ".mp4", ".pdf", ".png", ".ppt", ".pptx", ".svg", ".tar", ".webp",
    ".xls", ".xlsx", ".xml", ".zip",
}
_WHITESPACE = re.compile(r"\s+")


class CrawlFetchError(Exception):
    """A page could not be fetched under the crawl's network and size limits."""


@dataclass(frozen=True)
class CrawledPage:
    url: str
    html: str


@dataclass(frozen=True)
class CrawlSnapshot:
    seed_url: str
    pages: tuple[CrawledPage, ...]
    warnings: tuple[dict[str, str], ...] = ()

    @property
    def websites(self) -> list[str]:
        return sorted({f"{urlsplit(page.url).scheme}://{urlsplit(page.url).netloc}" for page in self.pages})

    def report(self) -> dict:
        return {
            "enabled": True,
            "seed_url": _display_url(self.seed_url),
            "page_count": len(self.pages),
            "pages": [_display_url(page.url) for page in self.pages],
            "websites": self.websites,
            "metrics": list(CRAWL_METRICS),
            "warnings": [{**warning, "url": _display_url(warning["url"])} for warning in self.warnings],
        }


def _origin(url: str) -> tuple[str, str, int]:
    parts = urlsplit(url)
    if parts.scheme not in {"http", "https"} or not parts.hostname or parts.username or parts.password:
        raise ValueError("crawl requires an absolute HTTP(S) URL without embedded credentials.")
    try:
        port = parts.port or (443 if parts.scheme == "https" else 80)
    except ValueError as exc:
        raise ValueError("crawl URL has an invalid port.") from exc
    raw_host = parts.hostname.rstrip(".")
    try:
        host = ipaddress.ip_address(raw_host).compressed
    except ValueError:
        host = raw_host.encode("idna").decode("ascii").lower()
    return parts.scheme.lower(), host, port


def _canonical_url(url: str) -> str:
    parts = urlsplit(url)
    scheme, host, port = _origin(url)
    default_port = 443 if scheme == "https" else 80
    formatted_host = f"[{host}]" if ":" in host else host
    netloc = formatted_host if port == default_port else f"{formatted_host}:{port}"
    return urlunsplit((scheme, netloc, parts.path or "/", parts.query, ""))


def _display_url(url: str) -> str:
    parts = urlsplit(url)
    query = "query=REDACTED" if parts.query else ""
    return urlunsplit((parts.scheme, parts.netloc, parts.path or "/", query, ""))


def _same_origin_url(candidate: str, seed_url: str) -> str | None:
    try:
        if _origin(candidate) != _origin(seed_url):
            return None
        canonical = _canonical_url(candidate)
    except (UnicodeError, ValueError):
        return None
    path = urlsplit(canonical).path.lower()
    if any(path.endswith(extension) for extension in _SKIP_EXTENSIONS):
        return None
    return canonical


def _label(anchor: Tag) -> str:
    return _WHITESPACE.sub(" ", anchor.get_text(" ", strip=True)).strip()


def _page_links(html: str, page_url: str, seed_url: str) -> list[tuple[str, str]]:
    links = _page_link_entries(html, page_url, seed_url, prefer_main=True)
    unique: list[tuple[str, str]] = []
    seen: set[str] = set()
    for label, target in links:
        if target not in seen:
            unique.append((label, target))
            seen.add(target)
    return unique


def _resolve_internal(page_url: str, href: str, seed_url: str) -> str | None:
    try:
        return _same_origin_url(urljoin(page_url, href), seed_url)
    except ValueError:
        return None


def _link_target(anchor: Tag, page_url: str, seed_url: str) -> str | None:
    href = anchor.get("href", "").strip()
    if href == "#":
        href = anchor.get("data-orig-href", "").strip()
        if href and _resolve_internal(page_url, href, seed_url) == _canonical_url(page_url):
            return None  # a frozen in-page control is not a cross-page link
    if not href or href.startswith("#"):
        return None
    return _resolve_internal(page_url, href, seed_url)


def _page_link_entries(
    html: str, page_url: str, seed_url: str, *, prefer_main: bool = False,
) -> list[tuple[str, str]]:
    soup = BeautifulSoup(html, "html.parser")
    links: list[tuple[str, str]] = []
    anchors = soup.find_all("a", href=True)
    if prefer_main:
        main = soup.select_one("main, [role=main]")
        if main:
            content_ids = {id(anchor) for anchor in main.find_all("a", href=True)}
            anchors.sort(key=lambda anchor: id(anchor) not in content_ids)
    for anchor in anchors:
        label = _label(anchor)
        if not label or not _visible_for_comparison(anchor):
            continue
        target = _link_target(anchor, page_url, seed_url)
        if target:
            links.append((label, target))
    return links


def _resolved_public_address(host: str, port: int) -> tuple[int, int, int, str, tuple]:
    try:
        addresses = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise CrawlFetchError("host lookup failed.") from exc
    if not addresses:
        raise CrawlFetchError("host did not resolve to an address.")
    for address in addresses:
        try:
            public = ipaddress.ip_address(address[4][0]).is_global
        except ValueError as exc:
            raise CrawlFetchError("host resolved to an invalid address.") from exc
        if not public:
            raise CrawlFetchError("host resolved to a non-public address.")
    return addresses[0]


class _PinnedHTTPConnection(http.client.HTTPConnection):
    def __init__(self, host: str, port: int, address: tuple[int, int, int, str, tuple], timeout: float):
        super().__init__(host, port, timeout=timeout)
        self._address = address

    def connect(self):
        family, socktype, proto, _, sockaddr = self._address
        sock = socket.socket(family, socktype, proto)
        sock.settimeout(self.timeout)
        try:
            sock.connect(sockaddr)
        except (OSError, ssl.SSLError, http.client.HTTPException):
            sock.close()
            raise
        self.sock = sock


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    def __init__(self, host: str, port: int, address: tuple[int, int, int, str, tuple], timeout: float):
        super().__init__(host, port, timeout=timeout, context=ssl.create_default_context())
        self._address = address

    def connect(self):
        family, socktype, proto, _, sockaddr = self._address
        raw = socket.socket(family, socktype, proto)
        raw.settimeout(self.timeout)
        try:
            raw.connect(sockaddr)
            self.sock = self._context.wrap_socket(raw, server_hostname=self.host)
        except (OSError, ssl.SSLError, http.client.HTTPException):
            raw.close()
            raise


def _fetch_html(url: str) -> str:
    deadline = time.monotonic() + CRAWL_TIMEOUT_SECONDS
    parts = urlsplit(url)
    scheme, host, port = _origin(url)
    address = _resolved_public_address(host, port)
    connection_type = _PinnedHTTPSConnection if scheme == "https" else _PinnedHTTPConnection
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise CrawlFetchError("page request exceeded the five-second time limit.")
    connection = connection_type(host, port, address, remaining)
    target = urlunsplit(("", "", parts.path or "/", parts.query, ""))
    try:
        connection.request(
            "GET",
            target,
            headers={"Accept": "text/html", "Accept-Encoding": "identity", "User-Agent": "TVO-Chameleon-GenUI/1.0"},
        )
        remaining = deadline - time.monotonic()
        if remaining <= 0 or connection.sock is None:
            raise CrawlFetchError("page request exceeded the five-second time limit.")
        read_socket = connection.sock
        read_socket.settimeout(remaining)
        response = connection.getresponse()
        if response.status != 200:
            raise CrawlFetchError(f"server returned HTTP {response.status}; redirects are not followed.")
        if response.headers.get_content_type().lower() != "text/html":
            raise CrawlFetchError("response is not an HTML page.")
        if response.headers.get("Content-Encoding", "identity").lower() not in {"", "identity"}:
            raise CrawlFetchError("compressed responses are not accepted.")
        chunks = []
        size = 0
        while size <= MAX_CRAWL_RESPONSE_BYTES:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise CrawlFetchError("page request exceeded the five-second time limit.")
            # HTTPConnection detaches a close-delimited response from its own socket reference.
            read_socket.settimeout(remaining)
            chunk = response.read1(min(65_536, MAX_CRAWL_RESPONSE_BYTES + 1 - size))
            if not chunk:
                break
            chunks.append(chunk)
            size += len(chunk)
        if size > MAX_CRAWL_RESPONSE_BYTES:
            raise CrawlFetchError("response exceeded the 1 MB page limit.")
        body = b"".join(chunks)
        charset = response.headers.get_content_charset() or "utf-8"
        try:
            return body.decode(charset, errors="replace")
        except LookupError:
            return body.decode("utf-8", errors="replace")
    except CrawlFetchError:
        raise
    except ssl.SSLCertVerificationError as exc:
        raise CrawlFetchError(f"TLS certificate verification failed: {exc.verify_message}.") from exc
    except (OSError, ssl.SSLError, http.client.HTTPException, UnicodeError) as exc:
        raise CrawlFetchError(f"page request failed ({type(exc).__name__}).") from exc
    finally:
        connection.close()


def crawl_unit(
    seed_url: str,
    seed_html: str,
    *,
    fetcher: Callable[[str], str] = _fetch_html,
    max_pages: int = MAX_CRAWL_PAGES,
) -> CrawlSnapshot:
    """Sample same-origin links breadth-first, with the Capture source as the entry page."""
    if max_pages < 1 or max_pages > MAX_CRAWL_PAGES:
        raise ValueError(f"max_pages must be between 1 and {MAX_CRAWL_PAGES}.")
    seed_url = _canonical_url(seed_url)
    pages = [CrawledPage(seed_url, seed_html)]
    warnings: list[dict[str, str]] = []
    candidates = deque(target for _, target in _page_links(seed_html, seed_url, seed_url))
    seen = {seed_url}
    attempts = 1
    while candidates and attempts < max_pages:
        target = candidates.popleft()
        if target in seen:
            continue
        seen.add(target)
        attempts += 1
        try:
            html = fetcher(target)
        except CrawlFetchError as exc:
            warnings.append({"url": target, "reason": str(exc)})
            continue
        pages.append(CrawledPage(target, html))
        if attempts < max_pages:
            candidates.extend(link for _, link in _page_links(html, target, seed_url) if link not in seen)
    snapshot = CrawlSnapshot(seed_url, tuple(pages), tuple(warnings))
    return snapshot


def _page_headings(soup: BeautifulSoup) -> list[str]:
    return list(dict.fromkeys(_label(tag) for tag in (soup.find("h1"), soup.title) if tag and _label(tag)))


def _label_similarity(left: str, right: str) -> float:
    def tokens(value: str) -> set[str]:
        return set(re.findall(r"[^\W_]+", value.casefold())) - _LABEL_STOPWORDS

    first, second = tokens(left), tokens(right)
    return len(first & second) / math.sqrt(len(first) * len(second)) if first and second else 0.0


def _crawl_evidence(snapshot: CrawlSnapshot, urls) -> dict:
    return {"pages": list(dict.fromkeys(_display_url(url) for url in urls)), "websites": snapshot.websites}


def _visible_for_comparison(tag: Tag) -> bool:
    return not any(
        node.has_attr("hidden") or str(node.get("aria-hidden", "")).lower() == "true"
        for node in (tag, *tag.parents) if isinstance(node, Tag)
    )


def _term_examples(soup: BeautifulSoup) -> list[tuple[str, str]]:
    examples = []
    for block_id, tag in _index_blocks(soup).items():
        if tag.name not in _PROSE_TAGS or tag.find_parent(["header", "nav", "aside", "footer", "template"]):
            continue
        if not _visible_for_comparison(tag) or tag.find(list(_PROSE_TAGS)):
            continue
        if text := block_text(tag):
            examples.append((block_id, text))
    return examples


def _term_pattern(term: str) -> re.Pattern:
    return re.compile(r"(?<![\w-])" + re.escape(term) + r"(?![\w-])", re.IGNORECASE)


def _terminology_findings(snapshot: CrawlSnapshot, pages: list[dict]) -> list[dict]:
    source = pages[0]
    samples = {page["url"]: _term_examples(page["soup"]) for page in pages}
    findings = []
    for canonical, aliases in UNIT_TERMS.items():
        standard = _term_pattern(canonical)
        references = []
        for page in pages[1:]:
            match = next((text for _, text in samples[page["url"]] if standard.search(text)), None)
            if match:
                references.append({"page": page["url"], "excerpt": match[:160]})
        if not references:
            continue
        for block_id, text in samples[source["url"]]:
            for alias in aliases:
                matches = list(_term_pattern(alias).finditer(text))
                if not matches:
                    continue
                original = matches[0].group()
                replacement = canonical.upper() if original.isupper() else (
                    canonical.capitalize() if original[0].isupper() else canonical
                )
                row = finding(
                    "J13", block_id,
                    {"original": original, "canonical": replacement, "occurrences": len(matches),
                     "references": [{**ref, "page": _display_url(ref["page"])} for ref in references]},
                    f"{original!r} differs from the glossary term {replacement!r} used on related pages.",
                )
                row["crawl"] = _crawl_evidence(snapshot, [source["url"], *(ref["page"] for ref in references)])
                findings.append(row)
    return findings


def _primary_navigation(soup: BeautifulSoup, page_url: str, seed_url: str) -> tuple[Tag | None, tuple[str, ...]]:
    for nav in soup.find_all("nav"):
        order = []
        for anchor in nav.find_all("a", href=True):
            target = _link_target(anchor, page_url, seed_url)
            if target:
                order.append(target)
        if order:
            return nav, tuple(order)
    return None, ()


def _help_position(page: dict) -> dict | None:
    anchors = page["soup"].find_all("a", href=True)
    matches = [
        anchor for anchor in anchors
        if _label(anchor).casefold() in _HELP_LABELS
        and _visible_for_comparison(anchor)
        and _link_target(anchor, page["url"], page["url"])
    ]
    if len(matches) != 1:
        return None
    anchor = matches[0]
    landmark = anchor.find_parent(list(_LANDMARKS))
    container = landmark or page["soup"].body or page["soup"]
    links = [
        link for link in container.find_all("a", href=True)
        if _visible_for_comparison(link) and _link_target(link, page["url"], page["url"])
    ]
    position = next(index for index, link in enumerate(links, 1) if link is anchor)
    region = landmark.name if landmark else "body"
    if region == "nav":
        outer = landmark.find_parent(["header", "main", "aside", "footer"])
        if outer:
            region = f"{outer.name}/nav"
    return {
        "region": region, "position": position, "label": _label(anchor),
        "target": _display_url(_link_target(anchor, page["url"], page["url"])),
        "primary_nav": landmark is page["nav"] and landmark is not None,
    }


def _help_finding(snapshot: CrawlSnapshot, pages: list[dict], nav_block: str, items: list[dict]) -> dict | None:
    positions = [(page["url"], _help_position(page)) for page in pages]
    seed = positions[0][1]
    peers = [(url, p) for url, p in positions[1:] if p is not None]
    if not peers:
        return None
    if seed is None:
        row = finding(
            "N5", "page", {"different_pages": [], "positions": [{"page": _display_url(url), **p} for url, p in peers]},
            "Related pages have a help link, but a single comparable help link could not be identified on this Capture.",
        )
        row["report_only"] = True
        row["crawl"] = _crawl_evidence(snapshot, [snapshot.seed_url, *(url for url, _ in peers)])
        return row
    seed_location = (seed["region"], seed["position"])
    different = [url for url, p in peers if (p["region"], p["position"]) != seed_location]
    if not different:
        return None
    counts = Counter((p["region"], p["position"]) for _, p in peers)
    common = [location for location, count in counts.items() if count == max(counts.values())]
    target_position = common[0][1] if len(common) == 1 and common[0][0] == seed["region"] else None
    safe = (
        seed["primary_nav"] and target_position is not None and target_position != seed["position"]
        and target_position <= len(items) and seed["position"] <= len(items)
        and items[seed["position"] - 1]["target"] == seed["target"]
    )
    row = finding(
        "N5", nav_block if safe else "page",
        {"seed_position": seed, "target_position": target_position, "items": items if safe else [],
         "different_pages": [_display_url(url) for url in different],
         "positions": [{"page": _display_url(url), **p} for url, p in peers]},
        f"The help link is in {seed['region']} at position {seed['position']} on the analyzed page "
        f"and in a different position on {len(different)} sampled page(s).",
    )
    row["report_only"] = not safe
    row["crawl"] = _crawl_evidence(snapshot, [snapshot.seed_url, *(url for url, _ in peers)])
    return row


def _depth_finding(snapshot: CrawlSnapshot, pages: list[dict]) -> dict:
    sampled = {page["url"]: page for page in pages}
    paths = {snapshot.seed_url: [snapshot.seed_url]}
    pending = deque(paths)
    while pending:
        current = pending.popleft()
        for _, target in sampled[current]["links"]:
            if target in sampled and target not in paths:
                paths[target] = [*paths[current], target]
                pending.append(target)
    routes = []
    for page in pages:
        path = paths.get(page["url"])
        routes.append({
            "page": _display_url(page["url"]), "click_depth": len(path) - 1 if path else None,
            "path": [_display_url(url) for url in path] if path else [],
            "top_level_items": _top_level_nav_count(page["nav"]),
        })
    max_depth = max(row["click_depth"] for row in routes if row["click_depth"] is not None)
    row = finding(
        "N9", "page",
        {"entry_page": _display_url(snapshot.seed_url), "routes": routes, "max_observed_depth": max_depth},
        f"From this Capture as the entry page, the deepest observed path was {max_depth} click(s).",
    )
    row["report_only"] = True
    row["crawl"] = _crawl_evidence(snapshot, sampled)
    return row


def _top_level_nav_count(nav: Tag | None) -> int | None:
    children = nav.find_all(recursive=False) if nav else []
    if not children or any(child.name not in {"a", "ul", "ol"} for child in children):
        return None
    return sum(1 if child.name == "a" else len(child.find_all("li", recursive=False)) for child in children)


def _seed_nav_items(html: str, url: str) -> tuple[str, list[dict]]:
    soup = BeautifulSoup(html, "html.parser")
    nav, order = _primary_navigation(soup, url, url)
    items = navigation_items(nav) if nav else []
    if not 2 <= len(items) <= MAX_ITEMS or len(order) != len(items) or len({_display_url(url) for url in order}) != len(items):
        return "page", []
    ids = {id(tag): block_id for block_id, tag in _index_blocks(soup).items()}
    entries = []
    for item in items:
        anchor = item if item.name == "a" else item.find("a")
        target = _link_target(anchor, url, url)
        if not target or not _label(anchor):
            return "page", []
        entries.append({"block_id": ids[id(item)], "label": _label(anchor), "target": _display_url(target)})
    return ids[id(nav)], entries


def _order_differs(first: tuple[str, ...], other: tuple[str, ...]) -> bool:
    common = set(first) & set(other)
    return len(common) > 1 and [url for url in first if url in common] != [url for url in other if url in common]


def measure_crawl(snapshot: CrawlSnapshot, *, seed_html: str | None = None) -> list[dict]:
    """Measure only the crawl metrics with a defined calculation; unsupported metrics stay excluded."""
    pages = list(snapshot.pages)
    if seed_html is not None:
        pages = [
            CrawledPage(page.url, seed_html) if page.url == snapshot.seed_url else page
            for page in pages
        ]
    page_data = []
    for page in pages:
        soup = BeautifulSoup(page.html, "html.parser")
        nav, nav_order = _primary_navigation(soup, page.url, snapshot.seed_url)
        headings = _page_headings(soup)
        page_data.append({
            "url": page.url, "soup": soup, "headings": headings, "title": headings[0] if headings else "",
            "links": _page_link_entries(page.html, page.url, snapshot.seed_url),
            "nav": nav, "nav_order": nav_order,
        })
    depth = _depth_finding(snapshot, page_data)
    if len(pages) < 2:
        return [depth]

    label_groups: dict[str, list[dict]] = {}
    target_groups: dict[str, list[dict]] = {}
    for page in page_data:
        for label, target in page["links"]:
            entry = {"page": page["url"], "label": label, "target": target}
            label_groups.setdefault(_WHITESPACE.sub(" ", label).strip().casefold(), []).append(entry)
            target_groups.setdefault(target, []).append(entry)

    findings: list[dict] = []
    seed_page = page_data[0]
    page_headings = {p["url"]: p["headings"] for p in page_data}
    for label, target, block_id in _seed_anchor_blocks(pages[0].html, snapshot.seed_url, snapshot.seed_url):
        headings = page_headings.get(target, [])
        if headings and target != snapshot.seed_url:
            similarity = max(_label_similarity(label, heading) for heading in headings)
            if similarity < THRESHOLDS["J6"]["min_similarity"]:
                titles = [heading for heading in headings if len(heading) <= 40 and _label_similarity(heading, heading) == 1.0]
                row = finding(
                    "J6", block_id,
                    {"label": label, "target": _display_url(target), "destination_headings": headings,
                     "allowed_labels": titles, "similarity": round(similarity, 3)},
                    f"Link label {label!r} has low word similarity to the sampled destination title or H1.",
                )
                row["report_only"] = not titles
                row["crawl"] = _crawl_evidence(snapshot, [snapshot.seed_url, target])
                findings.append(row)
        group = label_groups.get(_WHITESPACE.sub(" ", label).strip().casefold(), [])
        targets = sorted({entry["target"] for entry in group})
        if len(targets) > 1:
            details = [
                {"label": entry["label"], "target": _display_url(entry["target"]), "page": _display_url(entry["page"]),
                 "title": next((p["title"] for p in page_data if p["url"] == entry["target"]), "")}
                for entry in group
            ]
            f = finding(
                "J7",
                block_id,
                {
                    "label": label,
                    "current_target": _display_url(target),
                    "destination_title": next((p["title"] for p in page_data if p["url"] == target), ""),
                    "targets": details,
                    "target_count": len(targets),
                },
                f"The link label {label!r} points to {len(targets)} different destinations in the crawled pages.",
            )
            f["crawl"] = {"pages": sorted({_display_url(entry["page"]) for entry in group}), "websites": snapshot.websites}
            findings.append(f)

        group = target_groups.get(target, [])
        distinct_entries = list({(entry["page"], entry["label"]): entry for entry in group}.values())
        labels = sorted({entry["label"] for entry in distinct_entries}, key=str.casefold)
        source_pages = {entry["page"] for entry in distinct_entries}
        counts = Counter(entry["label"] for entry in distinct_entries)
        most_common = [label for label, count in counts.items() if count == max(counts.values(), default=0)]
        if len(labels) > 1 and len(source_pages) > 1:
            details = [
                {"label": entry["label"], "page": _display_url(entry["page"])}
                for entry in distinct_entries
            ]
            f = finding(
                "J8",
                block_id,
                {"target": _display_url(target), "labels": details, "label_count": len(labels)},
                f"The same destination is called by {len(labels)} different link labels across crawled pages.",
            )
            f["report_only"] = len(most_common) != 1 or label == most_common[0]
            f["crawl"] = {"pages": sorted({_display_url(url) for url in source_pages}), "websites": snapshot.websites}
            findings.append(f)

    nav_differences = [
        {"url": _display_url(page["url"]), "order": [_display_url(url) for url in page["nav_order"]]}
        for page in page_data[1:]
        if _order_differs(seed_page["nav_order"], page["nav_order"])
    ]
    nav_block, items = _seed_nav_items(pages[0].html, snapshot.seed_url)
    if nav_differences:
        f = finding(
            "N4",
            nav_block,
            {
                "pages_compared": len(page_data),
                "different_pages": [item["url"] for item in nav_differences],
                "seed_order": [_display_url(url) for url in seed_page["nav_order"]],
                "other_orders": nav_differences,
                "items": items,
            },
            f"Navigation order differs from the analyzed page on {len(nav_differences)} of {max(len(page_data) - 1, 0)} sampled pages.",
        )
        f["report_only"] = not items
        f["crawl"] = {"pages": [_display_url(snapshot.seed_url), *(item["url"] for item in nav_differences)],
                      "websites": snapshot.websites}
        findings.append(f)
    help_position = _help_finding(snapshot, page_data, nav_block, items)
    if help_position:
        findings.append(help_position)
    return [*findings, *_terminology_findings(snapshot, page_data), depth]


def _seed_anchor_blocks(html: str, page_url: str, seed_url: str) -> list[tuple[str, str, str]]:
    soup = BeautifulSoup(html, "html.parser")
    index = _index_blocks(soup)
    ids = {id(tag): block_id for block_id, tag in index.items()}
    anchors = []
    for anchor in soup.find_all("a", href=True):
        if not _visible_for_comparison(anchor):
            continue
        label = block_text(anchor)
        target = _link_target(anchor, page_url, seed_url)
        if label and target and id(anchor) in ids:
            anchors.append((_WHITESPACE.sub(" ", label).strip(), target, ids[id(anchor)]))
    return anchors
