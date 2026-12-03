from dataclasses import dataclass
import json
import re
import shutil
from time import monotonic
from urllib.parse import unquote, urljoin, urlsplit, urlunsplit

from bs4 import BeautifulSoup
import requests
from playwright.sync_api import Error as BrowserError, sync_playwright

from checker import name_key


BASE = "https://www.virginatlantic.com/holidays/destinations/"
ALLOWED_HOSTS = {"www.virginatlantic.com", "virginatlantic.com", "holidays.virginatlantic.com"}
LOCALE_PREFIX = re.compile(r"^/(?:[a-z]{2}(?:-[a-z]{2})?|[a-z]{2}/[a-z]{2})(?=/holidays/)", re.I)
HOTEL_TYPES = {"hotel", "resort", "lodgingbusiness", "motel", "bedandbreakfast"}
MORE_RESULTS = re.compile(r"^(?:load|show|view|see) more(?: hotels| accommodations?| results?)?$", re.I)
RESULT_COUNT = re.compile(
    r"(?:showing\s+\d+\s*[-–]\s*\d+\s+of\s+(?P<range>[\d,]+)(?:\s+hotels?)?"
    r"|(?P<total>[\d,]+)\s+hotels?\s+(?:found|available))",
    flags=re.I,
)


class DirectoryError(Exception):
    pass


class DirectoryRedirectError(DirectoryError):
    pass


@dataclass(frozen=True)
class DirectoryCheck:
    url: str
    names: tuple[str, ...]
    complete: bool = False
    hotel_links: tuple[tuple[str, str], ...] = ()
    hotel_images: tuple[tuple[str, str], ...] = ()


def destination_url(value):
    value = value.strip()
    if "://" in value:
        if is_directory_address(value):
            return value
        raise DirectoryError("Use an official Virgin Atlantic Holidays destination page URL.")
    slug = value.lower().removesuffix("-hotels")
    if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", slug):
        raise DirectoryError("Enter the destination slug or the full Virgin Atlantic Holidays destination URL.")
    return f"{BASE}{slug}-hotels"


def holidays_path(url):
    try:
        parts = urlsplit(url)
        if parts.scheme != "https" or parts.hostname not in ALLOWED_HOSTS or parts.username is not None or parts.port is not None:
            return ""
    except ValueError:
        return ""
    path = unquote(parts.path).rstrip("/")
    if "\\" in path or "%" in path or any(part in {".", ".."} for part in path.split("/")):
        return ""
    return LOCALE_PREFIX.sub("", path, count=1)


def is_directory_address(url):
    path = holidays_path(url).lower().removesuffix(".html")
    if path.startswith("/holidays/destinations/"):
        return bool(path.rsplit("/", 1)[-1]) and not path.endswith("-browse")
    return bool(re.fullmatch(r"/holidays/[a-z0-9]+(?:-[a-z0-9]+)*-hotels", path))


def redirect_error(url):
    try:
        parts = urlsplit(url)
        target = (parts.hostname or "") + parts.path
    except ValueError:
        target = ""
    destination = f" It sent the scan to {target[:240]}." if target else ""
    return DirectoryRedirectError(
        "The website sent the scanner to a page outside the destination directory."
        + destination
        + " Open the directory in your browser and paste the final destination page address into the scanner."
    )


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
                yield clean_name(node.get("name")), node.get("url"), node.get("image")
            # Hotel search data sometimes carries a dedicated name field and a hotel code.
            if any(node.get(field) for field in ("hotelId", "hotelCode", "propertyId", "hCode")):
                yield (
                    clean_name(node.get("hotelName") or node.get("propertyName")),
                    node.get("hotelUrl") or node.get("url"),
                    node.get("hotelImage") or node.get("imageUrl") or node.get("image"),
                )
            pending.extend(reversed(list(node.values())))


def property_slug(href, url):
    try:
        path = holidays_path(urljoin(url, href)).removesuffix(".html")
    except ValueError:
        return ""
    if path.startswith("/holidays/destinations/") and path.endswith("-browse"):
        return path.rsplit("/", 1)[-1].removesuffix("-browse")
    match = re.fullmatch(r"/holidays/(?:accommodation|hotels)/([a-z0-9][a-z0-9-]+)", path, re.I)
    return match[1] if match else ""


def property_url(href, url):
    if isinstance(href, str) and property_slug(href, url):
        parts = urlsplit(urljoin(url, href))
        return urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))
    return ""


def image_url(value, base):
    if isinstance(value, list):
        return next((image for item in value if (image := image_url(item, base))), "")
    if isinstance(value, dict):
        return image_url(value.get("contentUrl") or value.get("url"), base)
    if not isinstance(value, str) or not value.strip():
        return ""
    try:
        image = urljoin(base, value.strip())
        parts = urlsplit(image)
        if (
            parts.scheme == "https" and parts.username is None and parts.port is None
            and re.fullmatch(r"[a-z0-9-]+(?:\.[a-z0-9-]+)*\.[a-z]{2,}", parts.hostname or "")
            and not (parts.hostname or "").endswith((".local", ".internal"))
            and not parts.path.lower().endswith((".svg", ".ico"))
        ):
            return image
    except ValueError:
        pass
    return ""


def thumbnail_url(thumbnail, base):
    sources = [thumbnail.get("data-src"), thumbnail.get("src")]
    for attr in ("data-srcset", "srcset"):
        if srcset := thumbnail.get(attr):
            sources.extend(part.split()[0] for part in srcset.split(",") if part.strip())
    return image_url(sources, base)


def parse_directory(html, url):
    soup = BeautifulSoup(html, "html.parser")
    main = soup.find("main") or soup.find(attrs={"role": "main"}) or soup
    names = {}
    hotel_links = {}
    hotel_images = {}
    for script in soup.select('script[type="application/ld+json"], script[type="application/json"]'):
        try:
            data = json.loads(script.string or "")
        except (ValueError, RecursionError):
            continue
        for name, href, image in structured_names(data):
            if name:
                key = name_key(name)
                names.setdefault(key, name)
                if link := property_url(href, url):
                    hotel_links.setdefault(key, link)
                if photo := image_url(image, url):
                    hotel_images.setdefault(key, photo)

    for element in main.select('[data-hotel-name], [itemtype$="/Hotel"] [itemprop="name"]'):
        name = clean_name(element.get("data-hotel-name") or element.get("content") or element.get_text(" ", strip=True))
        if name:
            key = name_key(name)
            names.setdefault(key, name)
            if photo := image_url(element.get("data-hotel-image"), url):
                hotel_images.setdefault(key, photo)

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
        if target := property_url(link["href"], url):
            hotel_links.setdefault(key, target)
        card = link.find_parent("article") or link.find_parent(attrs={
            "data-testid": re.compile(r"(?:hotel|property)[-_. ]?card", re.I),
        })
        thumbnail = link.find("img") or (card.find("img") if card else None)
        if thumbnail:
            if photo := thumbnail_url(thumbnail, url):
                hotel_images.setdefault(key, photo)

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
    return DirectoryCheck(url, tuple(names.values()), complete, tuple(hotel_links.items()), tuple(hotel_images.items()))


def fetch_html(url):
    # Keep first-party region cookies while following canonical links.
    with requests.Session() as session:
        for _ in range(5):
            if not is_directory_address(url):
                raise redirect_error(url)
            try:
                with session.get(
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
    raise DirectoryRedirectError("The destination page redirected too many times. Try opening it in your browser first.")


def launch_browser(playwright, *, visible=False):
    # Reuse an installed browser on Windows so there is no separate Chromium download.
    candidates = [{"channel": "msedge"}, {"channel": "chrome"}]
    if path := shutil.which("chromium"):
        candidates.append({"executable_path": path})
    candidates.append({})
    for options in candidates:
        try:
            return playwright.chromium.launch(headless=not visible, timeout=5500, **options)
        except BrowserError:
            continue
    raise DirectoryError("A rendered page needs Microsoft Edge, Google Chrome, or Playwright Chromium.")


def scan_browser(url, *, visible=False):
    with sync_playwright() as playwright, launch_browser(playwright, visible=visible) as browser:
        page = browser.new_page()
        response = page.goto(url, wait_until="domcontentloaded", timeout=15000)
        if (response is None or not response.ok) and is_directory_address(page.url):
            raise DirectoryError("The browser could not load the destination page.")
        deadline = monotonic() + (35 if visible else 12)
        found = {}
        hotel_links = {}
        hotel_images = {}
        complete = False
        while monotonic() < deadline:
            current_url = page.url
            if not is_directory_address(current_url):
                if not visible or urlsplit(current_url).hostname not in ALLOWED_HOSTS:
                    raise redirect_error(current_url)
                page.wait_for_timeout(700)
                continue
            try:
                html = page.content()
            except BrowserError:
                if page.is_closed():
                    raise
                page.wait_for_timeout(350)
                continue
            if page.url != current_url:
                continue
            result = parse_directory(html, current_url)
            found.update({name_key(name): name for name in result.names})
            hotel_links.update(result.hotel_links)
            hotel_images.update(result.hotel_images)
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
            if found and visible and deadline - monotonic() > 12:
                deadline = monotonic() + 12
        if not is_directory_address(page.url):
            raise redirect_error(page.url)
        return DirectoryCheck(url, tuple(found.values()), complete, tuple(hotel_links.items()), tuple(hotel_images.items()))


def scan_in_browser_window(url):
    try:
        rendered = scan_browser(url, visible=True)
    except (BrowserError, OSError):
        raise DirectoryError("The browser window closed or could not load the destination. Try the scan again and complete any region prompt.") from None
    if not rendered.names and not rendered.complete:
        raise DirectoryError("The browser opened the destination but did not find hotel listings. This destination remains unchecked.")
    return rendered


def scan_directory(url):
    if not is_directory_address(url):
        raise DirectoryError("Use an official Virgin Atlantic Holidays destination page URL.")
    try:
        html, resolved = fetch_html(url)
    except DirectoryRedirectError:
        return scan_in_browser_window(url)
    initial = parse_directory(html, resolved)
    if initial.complete and initial.names:
        return DirectoryCheck(url, initial.names, True, initial.hotel_links, initial.hotel_images)

    try:
        rendered = scan_browser(resolved)
    except DirectoryRedirectError:
        return scan_in_browser_window(url)
    except DirectoryError:
        if not initial.names:
            raise
        rendered = DirectoryCheck(resolved, ())
    except (BrowserError, OSError):
        if not initial.names:
            raise DirectoryError("No hotel listings could be read. Check that the destination opens in a browser and try again.") from None
        rendered = DirectoryCheck(resolved, ())
    if rendered.complete and rendered.names:
        links = dict((*initial.hotel_links, *rendered.hotel_links))
        images = dict((*initial.hotel_images, *rendered.hotel_images))
        return DirectoryCheck(url, rendered.names, True, tuple(links.items()), tuple(images.items()))

    names = {name_key(name): name for name in (*initial.names, *rendered.names)}
    if not names:
        # An explicit zero in the parsed HTML is useful if the rendered page also confirms it.
        if initial.complete and rendered.complete:
            return DirectoryCheck(url, (), True)
        raise DirectoryError("No hotel listings could be read. This destination remains unchecked.")
    links = dict((*initial.hotel_links, *rendered.hotel_links))
    images = dict((*initial.hotel_images, *rendered.hotel_images))
    return DirectoryCheck(url, tuple(names.values()), hotel_links=tuple(links.items()), hotel_images=tuple(images.items()))
