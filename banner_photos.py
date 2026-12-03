from base64 import b64encode
from html import escape
from io import BytesIO
from pathlib import Path
import os
from tempfile import NamedTemporaryFile

from PIL import Image

from checker import name_key
from review_store import confirmation_database


ROLES = {"coast": "Coastal photo", "city": "City photo", "spa": "Resort and spa photo"}
IMAGE_TYPES = {"JPEG": "image/jpeg", "PNG": "image/png", "WEBP": "image/webp"}
MAX_PHOTO_SIZE = 5 * 1024 * 1024
CITY_DESTINATIONS = {
    "usa", "us", "united states", "united states of america", "new york", "new york city", "nyc",
    "orlando", "miami", "las vegas", "los angeles", "san francisco", "boston", "chicago",
}
COAST_DESTINATIONS = {
    "barbados", "caribbean", "jamaica", "antigua", "antigua and barbuda", "grenada", "st lucia",
    "saint lucia", "tobago", "bahamas", "the bahamas", "turks and caicos", "maldives",
    "mauritius", "seychelles", "indian ocean",
}


def local_banner_folder():
    return confirmation_database().parent / "banner-photos"


def photo_type(contents):
    if len(contents) > MAX_PHOTO_SIZE:
        raise ValueError("Use an image under 5 MB.")
    try:
        with Image.open(BytesIO(contents)) as image:
            mime = IMAGE_TYPES.get(image.format)
            image.verify()
    except (OSError, SyntaxError, Image.DecompressionBombError):
        raise ValueError("Use a readable JPG, PNG or WebP image.") from None
    if not mime:
        raise ValueError("Use a JPG, PNG or WebP image.")
    return mime


def save_banner_photo(role, contents):
    if role not in ROLES:
        raise ValueError("Choose a banner photo slot.")
    photo_type(contents)
    folder = local_banner_folder()
    folder.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=folder, delete=False) as temporary:
        name = Path(temporary.name)
        try:
            temporary.write(contents)
            temporary.close()
            os.replace(name, folder / role)
        finally:
            name.unlink(missing_ok=True)


def load_banner_photos(bundled_folder):
    photos = {}
    local = local_banner_folder()
    for role in ROLES:
        for path in (local / role, *(bundled_folder / f"{role}.{ext}" for ext in ("jpg", "png", "webp"))):
            try:
                with path.open("rb") as file:
                    contents = file.read(MAX_PHOTO_SIZE + 1)
                mime = photo_type(contents)
            except (OSError, ValueError):
                continue
            photos[role] = f"data:{mime};base64,{b64encode(contents).decode('ascii')}"
            break
    return photos


def destination_photo(photos, destination):
    key = name_key(destination)
    if key in CITY_DESTINATIONS:
        choices = ("city", "spa", "coast")
    elif key in COAST_DESTINATIONS:
        choices = ("coast", "spa", "city")
    else:
        choices = ("spa", "coast", "city")
    return next((photos[role] for role in choices if role in photos), None)


def banner_html(title, photo, *, surface, heading, detail=None):
    photo_element = f'<img class="banner-photo" src="{photo}" alt="">' if photo else ""
    detail_element = f'<p>{escape(detail)}</p>' if detail else ""
    variant = " banner-with-photo" if photo else ""
    return (
        f'<div class="site-banner {surface}{variant}">{photo_element}'
        f'<div class="banner-copy"><{heading}>{escape(title)}</{heading}>{detail_element}</div></div>'
    )
