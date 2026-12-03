from base64 import b64encode
from html import escape
from io import BytesIO

from PIL import Image

from review_store import confirmation_database


IMAGE_TYPES = {"JPEG": "image/jpeg", "PNG": "image/png", "WEBP": "image/webp"}
MAX_PHOTO_SIZE = 5 * 1024 * 1024


def image_data(paths):
    for path in paths:
        try:
            with path.open("rb") as file:
                contents = file.read(MAX_PHOTO_SIZE + 1)
            if len(contents) > MAX_PHOTO_SIZE:
                continue
            with Image.open(BytesIO(contents)) as image:
                mime = IMAGE_TYPES.get(image.format)
                image.verify()
            if mime:
                return f"data:{mime};base64,{b64encode(contents).decode('ascii')}"
        except (OSError, SyntaxError, Image.DecompressionBombError):
            continue
    return None


def header_photo(bundled_folder):
    local = confirmation_database().parent / "banner-photos"
    extensions = ("jpg", "jpeg", "png", "webp")
    return image_data([
        *(bundled_folder / f"header.{ext}" for ext in extensions),
        *(local / role for role in ("coast", "city", "spa")),
        *(bundled_folder / f"{role}.{ext}" for role in ("coast", "city", "spa") for ext in extensions),
    ])


def brand_html(asset_dir):
    logo = image_data(asset_dir / f"virgin-atlantic-holidays-logo.{ext}" for ext in ("png", "webp", "jpg"))
    mark = (
        f'<img class="holiday-logo" src="{logo}" alt="Virgin Atlantic Holidays">'
        if logo else '<span class="holiday-logo-text">Virgin Atlantic <strong>Holidays</strong></span>'
    )
    return f'<div class="holiday-brand">{mark}<span>HOTEL OPERATIONS</span></div>'


def banner_html(title, *, surface, heading, photo=None, detail=None):
    photo_element = f'<img class="banner-photo" src="{photo}" alt="">' if photo else ""
    detail_element = f'<p>{escape(detail)}</p>' if detail else ""
    variant = " banner-with-photo" if photo else ""
    return (
        f'<div class="site-banner {surface}{variant}">{photo_element}'
        f'<div class="banner-copy"><{heading}>{escape(title)}</{heading}>{detail_element}</div></div>'
    )
