from dataclasses import dataclass
import json
import re
import shutil
from time import monotonic
from urllib.parse import unquote, urljoin, urlsplit

from bs4 import BeautifulSoup
import requests
from playwright.sync_api import Error as BrowserError, sync_playwright

from checker import name_key


BASE = "https://www.virginatlantic.com/holidays/destinations/"
ALLOWED_HOSTS = {"www.virginatlantic.com", "virginatlantic.com"}
HOTEL_TYPES = {"hotel", "resort", "lodgingbusiness", "motel", "bedandbreakfast"}
MORE_RESULTS = re.compile(r"^(?:load|show|view|see) more(?: hotels| accommodations?| results?)?$", re.I)
RESULT_COUNT = re.compile(
    r"(?:showing\s+\d+\s*[-–]\s*\d+\s+of\s+(?P<range>[\d,]+)(?:\s+hotels?)?"
    r"|(?P<total>[\d,]+)\s+hotels?\s+(?:found|available))",
    flags=re.I,
)


class DirectoryError(Exception):
    pass


@dataclass(frozen=True)
class DirectoryCheck:
    url: str
    names: tuple[str, ...]
    complete: bool = False


def destination_url(slug):
    slug = slug.strip().lower().removesuffix("-hotels")
    if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", slug):
        raise DirectoryError("Use letters, numbers and hyphens for the destination URL slug.")
    return f"{BASE}{slug}-hotels"


def is_directory_address(url):
    try:
        parts = urlsplit(url)
        return (
            parts.scheme == "https" and parts.hostname in ALLOWED_HOSTS
            and parts.username is None and parts.port is None
            and parts.path.startswith("/holidays/destinations/")
        )
    except ValueError:
        return False


def clean_name(value):
    if not isinstance(value, str):
        return ""
    text = " ".join(value.split()).strip()
    if not text or len(text) > 160 or not any(character.isalpha() for character in text):
        return ""
    return text


def structured_names(value):
    pending = [value]
    while pending:
        node = pending.pop()
        if isinstance(node, list):
            pending.extend(reversed(node))
        elif isinstance(node, dict):
            types = node.get("@type", [])
            types = types if isinstance(types, list) else [types]
            if any(isinstance(value, str) and value.rsplit("/", 1)[-1].casefold() in HOTEL_TYPES for value in types):
                yield clean_name(node.get("name"))
            # Hotel search data sometimes carries a dedicated name field and a hotel code.
            if any(node.get(field) for field in ("hotelId", "hotelCode", "propertyId", "hCode")):
                yield clean_name(node.get("hotelName") or node.get("propertyName"))
            pending.extend(reversed(list(node.values())))


def property_slug(href, url):
    try:
        target = urlsplit(urljoin(url, href))
    except ValueError:
        return ""
    if target.scheme != "https" or target.hostname not in ALLOWED_HOSTS:
        return ""
    path = unquote(target.path).rstrip("/")
    if path.startswith("/holidays/destinations/") and path.endswith("-browse"):
        return path.rsplit("/", 1)[-1].removesuffix("-browse")
    match = re.fullmatch(r"/holidays/(?:accommodation|hotels)/([a-z0-9][a-z0-9-]+)", path, re.I)
    return match[1] if match else ""


def parse_directory(html, url):
    soup = BeautifulSoup(html, "html.parser")
    main = soup.find("main") or soup.find(attrs={"role": "main"}) or soup
    names = {}
    for script in soup.select('script[type="application/ld+json"], script[type="application/json"]'):
        try:
            data = json.loads(script.string or "")
        except (ValueError, RecursionError):
            continue
        for name in structured_names(data):
            if name:
                names.setdefault(name_key(name), name)

    for element in main.select('[data-hotel-name], [itemtype$="/Hotel"] [itemprop="name"]'):
        name = clean_name(element.get("data-hotel-name") or element.get("content") or element.get_text(" ", strip=True))
        if name:
            names.setdefault(name_key(name), name)

    for link in main.find_all("a", href=True):
        if not (slug := property_slug(link["href"], url)):
            continue
        key = name_key(slug)
        name = next(
            (
                label for value in (link.get_text(" ", strip=True), link.get("aria-label"), link.get("title"))
                if (label := clean_name(value)) and name_key(label) == key
            ),
            slug.replace("-", " ").title(),
        )
        names.setdefault(key, name)

    # An explicit count from the results makes a negative match meaningful.
    counts = {
        int((match["range"] or match["total"]).replace(",", ""))
        for match in RESULT_COUNT.finditer(main.get_text(" ", strip=True))
    }
    controls = main.find_all(["button", "a"])
    has_more = any(
        not control.has_attr("disabled") and control.get("aria-disabled") != "true" and (
            "next" in (control.get("rel") or [])
            or MORE_RESULTS.fullmatch(control.get_text(" ", strip=True))
            or name_key(control.get("aria-label", "")) in {"next page", "next results"}
        )
        for control in controls
    ) or soup.select_one('link[rel="next"]') is not None
    complete = counts == {len(names)} and not has_more
    return DirectoryCheck(url, tuple(names.values()), complete)


def fetch_html(url):
    for _ in range(4):
        if not is_directory_address(url):
            raise DirectoryError("The website redirected outside the Virgin Atlantic Holidays destination directory.")
        try:
            with requests.get(
                url, headers={"Accept": "text/html, application/xhtml+xml"}, timeout=(6, 12),
                allow_redirects=False, stream=True,
            ) as response:
                if response.is_redirect:
                    url = urljoin(url, response.headers["Location"])
                    continue
                if response.status_code != 200:
                    raise DirectoryError(f"The destination page could not be read (HTTP {response.status_code}).")
                pieces = bytearray()
                for chunk in response.iter_content(65536):
                    pieces.extend(chunk)
                    if len(pieces) > 12_000_000:
                        raise DirectoryError("This destination page is too large to scan.")
                if "charset=" in response.headers.get("Content-Type", "").lower() and response.encoding:
                    try:
                        return pieces.decode(response.encoding, errors="replace"), url
                    except LookupError:
                        pass
                return bytes(pieces), url
        except requests.RequestException:
            raise DirectoryError("Could not connect to the Virgin Atlantic Holidays website from this computer.") from None
    raise DirectoryError("The destination page redirected too many times.")


def launch_browser(playwright):
    # Reuse an installed browser on Windows so there is no separate Chromium download.
    candidates = [{"channel": "msedge"}, {"channel": "chrome"}]
    if path := shutil.which("chromium"):
        candidates.append({"executable_path": path})
    candidates.append({})
    for options in candidates:
        try:
            return playwright.chromium.launch(headless=True, timeout=5500, **options)
        except BrowserError:
            continue
    raise DirectoryError("A rendered page needs Microsoft Edge, Google Chrome, or Playwright Chromium.")


def scan_browser(url):
    with sync_playwright() as playwright, launch_browser(playwright) as browser:
        page = browser.new_page()
        response = page.goto(url, wait_until="domcontentloaded", timeout=15000)
        if not is_directory_address(page.url):
            raise DirectoryError("The website redirected outside the Virgin Atlantic Holidays destination directory.")
        if response is None or not response.ok:
            raise DirectoryError("The browser could not load the destination page.")
        deadline = monotonic() + 12
        found = {}
        complete = False
        for _ in range(7):
            if monotonic() >= deadline or not is_directory_address(page.url):
                break
            result = parse_directory(page.content(), page.url)
            found.update({name_key(name): name for name in result.names})
            if result.complete and len(found) == len(result.names):
                complete = True
                break
            more = page.locator("main, [role='main']").get_by_role("button", name=MORE_RESULTS).first
            if more.count() and more.is_visible() and more.is_enabled():
                try:
                    more.click(timeout=1800)
                except BrowserError:
                    break
            else:
                page.evaluate("window.scrollBy(0, Math.max(600, window.innerHeight))")
            # Allow client-rendered hotel cards and lazy-loaded results to appear.
            page.wait_for_timeout(700)
        return DirectoryCheck(url, tuple(found.values()), complete)


def scan_directory(url):
    html, resolved = fetch_html(url)
    initial = parse_directory(html, resolved)
    if initial.complete and initial.names:
        return DirectoryCheck(url, initial.names, True)

    try:
        rendered = scan_browser(resolved)
    except DirectoryError:
        if not initial.names:
            raise
        rendered = DirectoryCheck(resolved, ())
    except (BrowserError, OSError):
        if not initial.names:
            raise DirectoryError("No hotel listings could be read. Check that the destination opens in a browser and try again.") from None
        rendered = DirectoryCheck(resolved, ())
    if rendered.complete and rendered.names:
        return DirectoryCheck(url, rendered.names, True)

    names = {name_key(name): name for name in (*initial.names, *rendered.names)}
    if not names:
        # An explicit zero in the parsed HTML is useful if the rendered page also confirms it.
        if initial.complete and rendered.complete:
            return DirectoryCheck(url, (), True)
        raise DirectoryError("No hotel listings could be read. This destination remains unchecked.")
    return DirectoryCheck(url, tuple(names.values()))
