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
PLACEHOLDER_IMAGE = re.compile(r"(?:^|[\W_])(?:placeholder|spacer|pixel|logo|default[-_ ]?(?:image|og)|no[-_ ]?image)(?:[\W_]|$)", re.I)
RESULT_COUNT = re.compile(
    r"(?:showing\s+\d+\s*[-–]\s*\d+\s+of\s+(?P<range>[\d,]+)(?:\s+hotels?)?"
    r"|(?P<total>[\d,]+)\s+hotels?\s+(?:found|available))",
    flags=re.I,
)


class DirectoryError(Exception):
    pass


class DirectoryRedirectError(DirectoryError):
    pass


class DirectoryUnavailableError(DirectoryError):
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
        if (parts.scheme == "https" and parts.hostname in ALLOWED_HOSTS
                and re.fullmatch(r"/(?:[a-z]{2}/[a-z]{2}/)?error/system-unavailable\d*\.html/?", parts.path, re.I)):
            return DirectoryUnavailableError("Virgin Atlantic Holidays returned its system unavailable page. Try the scan again later.")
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
            and not PLACEHOLDER_IMAGE.search(unquote(f"{parts.path}?{parts.query}"))
        ):
            return image
    except ValueError:
        pass
    return ""


def thumbnail_url(thumbnail, base):
    sources = [thumbnail.get("data-hhc-current-src"), thumbnail.get("data-src"), thumbnail.get("data-lazy-src")]
    picture = thumbnail.find_parent("picture")
    responsive_tags = [thumbnail, *picture.find_all("source")] if picture else [thumbnail]
    for tag in responsive_tags:
        for attr in ("data-srcset", "srcset"):
            if srcset := tag.get(attr):
                sources.extend(part.split()[0] for part in srcset.split(",") if part.strip() and not part.lstrip().startswith("data:"))
    sources.append(thumbnail.get("src"))
    return image_url(sources, base)


def card_image(link, property_link, base):
    # Stay inside the smallest card that contains this property's link and a usable image.
    for depth, card in enumerate((link, *link.parents)):
        if depth > 5 or card.name in {"main", "body", "html", "[document]"}:
            break
        if depth and any(
            (other_property := property_url(other.get("href"), base)) and other_property != property_link
            for other in card.find_all("a", href=True)
        ):
            break
        if photo := image_url(card.get("data-hotel-image"), base):
            return photo
        for thumbnail in card.find_all("img"):
            if photo := thumbnail_url(thumbnail, base):
                return photo
    return ""


def parse_directory(html, url):
    soup = BeautifulSoup(html, "html.parser")
    main = soup.find("main") or soup.find(attrs={"role": "main"}) or soup
    names = {}
    hotel_links = {}
    hotel_images = {}
    listing_keys = {}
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
                    listing_keys.setdefault(link, key)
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
        target = property_url(link["href"], url)
        key = listing_keys.get(target, name_key(slug))
        name = next(
            (
                label for value in (link.get_text(" ", strip=True), link.get("aria-label"), link.get("title"))
                if (label := clean_name(value)) and name_key(label) == key
            ),
            slug.replace("-", " ").title(),
        )
        names.setdefault(key, name)
        if target:
            hotel_links.setdefault(key, target)
            if key not in hotel_images and (photo := card_image(link, target, url)):
                hotel_images[key] = photo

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


def fetch_html(url, *, hotel_page=False):
    # Keep first-party region cookies while following canonical links.
    with requests.Session() as session:
        for _ in range(3 if hotel_page else 5):
            allowed = property_url(url, url) if hotel_page else is_directory_address(url)
            if not allowed:
                raise redirect_error(url)
            try:
                with session.get(
                    url, headers={"Accept": "text/html, application/xhtml+xml"}, timeout=(3, 5) if hotel_page else (6, 12),
                    allow_redirects=False, stream=True,
                ) as response:
                    if response.is_redirect:
                        url = urljoin(url, response.headers["Location"])
                        continue
                    if response.status_code in {502, 503, 504}:
                        raise DirectoryUnavailableError(f"Virgin Atlantic Holidays is temporarily unavailable (HTTP {response.status_code}). Try the scan again later.")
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


def hotel_page_image(url):
    try:
        html, resolved = fetch_html(url, hotel_page=True)
    except DirectoryError:
        return ""
    key = name_key(property_slug(url, url))
    if key != name_key(property_slug(resolved, resolved)):
        return ""
    soup = BeautifulSoup(html, "html.parser")
    for metadata in soup.select('meta[property="og:image"], meta[property="og:image:secure_url"], meta[name="twitter:image"]'):
        if photo := image_url(metadata.get("content"), resolved):
            return photo
    images = dict(parse_directory(html, resolved).hotel_images)
    if photo := images.get(key):
        return photo
    heading = soup.select_one("main h1, [role='main'] h1")
    if heading and (photo := images.get(name_key(heading.get_text(" ", strip=True)))):
        return photo
    gallery = soup.find(attrs={"data-testid": re.compile(r"(?:hotel|property)[-_. ]?gallery", re.I)})
    if gallery:
        return next((photo for img in gallery.find_all("img") if (photo := thumbnail_url(img, resolved))), "")
    return ""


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
        if response and response.status in {502, 503, 504} and is_directory_address(page.url):
            raise DirectoryUnavailableError(f"Virgin Atlantic Holidays is temporarily unavailable (HTTP {response.status}). Try the scan again later.")
        if (response is None or not response.ok) and is_directory_address(page.url):
            raise DirectoryError("The browser could not load the destination page.")
        deadline = monotonic() + (35 if visible else 12)
        found = {}
        hotel_links = {}
        hotel_images = {}
        complete_count = None
        photo_deadline = None
        while monotonic() < deadline:
            current_url = page.url
            if not is_directory_address(current_url):
                error = redirect_error(current_url)
                if isinstance(error, DirectoryUnavailableError):
                    raise error
                if not visible or urlsplit(current_url).hostname not in ALLOWED_HOSTS:
                    raise error
                page.wait_for_timeout(700)
                continue
            try:
                page.eval_on_selector_all("img", "images => images.forEach(img => { if (img.currentSrc) img.dataset.hhcCurrentSrc = img.currentSrc; })")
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
                complete_count = len(found)
                if set(found).issubset(hotel_images):
                    break
                if photo_deadline is None:
                    photo_deadline = monotonic() + 3.5
                if monotonic() >= photo_deadline:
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
        return DirectoryCheck(url, tuple(found.values()), complete_count == len(found), tuple(hotel_links.items()), tuple(hotel_images.items()))


def scan_in_browser_window(url):
    try:
        rendered = scan_browser(url, visible=True)
    except (BrowserError, OSError):
        raise DirectoryError("The browser window closed or could not load the destination. Try the scan again and complete any region prompt.") from None
    if not rendered.names and not rendered.complete:
        raise DirectoryError("The browser opened the destination but did not find hotel listings. This destination remains unchecked.")
    return rendered


def scan_directory(url, *, allow_browser_window=True):
    if not is_directory_address(url):
        raise DirectoryError("Use an official Virgin Atlantic Holidays destination page URL.")
    try:
        html, resolved = fetch_html(url)
    except DirectoryUnavailableError as error:
        # Retry the original directory once in a normal, headless browser session.
        try:
            rendered = scan_browser(url)
        except DirectoryUnavailableError:
            raise
        except (DirectoryError, BrowserError, OSError):
            raise error from None
        if not rendered.names and not rendered.complete:
            raise error
        return rendered
    except DirectoryRedirectError:
        if not allow_browser_window:
            raise
        return scan_in_browser_window(url)
    initial = parse_directory(html, resolved)
    if initial.complete and initial.names and len(initial.hotel_images) >= len(initial.names):
        return DirectoryCheck(url, initial.names, True, initial.hotel_links, initial.hotel_images)

    try:
        rendered = scan_browser(resolved)
    except DirectoryUnavailableError:
        raise
    except DirectoryRedirectError:
        if not allow_browser_window:
            raise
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
    complete = initial.complete and len(names) == len(initial.names)
    return DirectoryCheck(url, tuple(names.values()), complete, tuple(links.items()), tuple(images.items()))
