from base64 import b64encode
from html import escape
from io import BytesIO

from PIL import Image

from app_storage import data_directory, replace_file


IMAGE_TYPES = {"JPEG": "image/jpeg", "PNG": "image/png", "WEBP": "image/webp"}
MAX_PHOTO_SIZE = 5 * 1024 * 1024


def photo_type(contents):
    if len(contents) > MAX_PHOTO_SIZE:
        raise ValueError("Choose an image under 5 MB.")
    try:
        with Image.open(BytesIO(contents)) as image:
            mime = IMAGE_TYPES.get(image.format)
            image.verify()
    except (OSError, SyntaxError, Image.DecompressionBombError):
        raise ValueError("Choose a readable JPG, PNG or WebP image.") from None
    if not mime:
        raise ValueError("Choose a JPG, PNG or WebP image.")
    return mime


def local_banner_folder():
    return data_directory() / "banner-photos"


def save_header_images(images):
    if not images or images.keys() - {"header", "logo"}:
        raise ValueError("Choose a hero image or logo.")
    for contents in images.values():
        photo_type(contents)
    folder = local_banner_folder()
    for slot, contents in images.items():
        replace_file(folder / slot, contents)


def image_data(paths):
    for path in paths:
        try:
            with path.open("rb") as file:
                contents = file.read(MAX_PHOTO_SIZE + 1)
            mime = photo_type(contents)
            return f"data:{mime};base64,{b64encode(contents).decode('ascii')}"
        except (OSError, ValueError):
            continue
    return None


def header_photo(bundled_folder):
    local = local_banner_folder()
    extensions = ("jpg", "jpeg", "png", "webp")
    return image_data([
        local / "header",
        *(bundled_folder / f"header.{ext}" for ext in extensions),
        *(local / role for role in ("coast", "city", "spa")),
        *(bundled_folder / f"{role}.{ext}" for role in ("coast", "city", "spa") for ext in extensions),
    ])


def brand_html(asset_dir):
    logo = image_data([
        local_banner_folder() / "logo",
        *(asset_dir / f"virgin-atlantic-holidays-logo.{ext}" for ext in ("png", "webp", "jpg", "jpeg")),
    ])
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
