from base64 import b64encode

from app_storage import data_directory, replace_file


FONT_FORMATS = {
    b"wOF2": ("font/woff2", "woff2"),
    b"wOFF": ("font/woff", "woff"),
    b"OTTO": ("font/otf", "opentype"),
    b"\x00\x01\x00\x00": ("font/ttf", "truetype"),
    b"true": ("font/ttf", "truetype"),
}
FONT_SLOTS = {"regular": 400, "bold": 700}
MAX_FONT_SIZE = 5 * 1024 * 1024


def font_type(contents):
    if len(contents) > MAX_FONT_SIZE:
        raise ValueError("Choose a font file under 5 MB.")
    signature = contents[:4]
    if len(contents) < 44 or signature not in FONT_FORMATS:
        raise ValueError("Choose a valid WOFF2, WOFF, TTF or OTF font file.")
    if signature in {b"wOFF", b"wOF2"}:
        if int.from_bytes(contents[8:12], "big") != len(contents):
            raise ValueError("The font file is incomplete.")
    else:
        count = int.from_bytes(contents[4:6], "big")
        if count == 0 or 12 + 16 * count > len(contents):
            raise ValueError("The font file is incomplete.")
        for offset in range(12, 12 + 16 * count, 16):
            start = int.from_bytes(contents[offset + 8:offset + 12], "big")
            length = int.from_bytes(contents[offset + 12:offset + 16], "big")
            if start + length > len(contents):
                raise ValueError("The font file is incomplete.")
    return FONT_FORMATS[signature]


def save_fonts(fonts):
    if fonts.keys() - FONT_SLOTS.keys():
        raise ValueError("Choose the regular or bold font slot.")
    for contents in fonts.values():
        font_type(contents)
    for slot, contents in fonts.items():
        replace_file(data_directory() / "fonts" / slot, contents)


def brand_font_style():
    rules = []
    for slot, weight in FONT_SLOTS.items():
        try:
            with (data_directory() / "fonts" / slot).open("rb") as file:
                contents = file.read(MAX_FONT_SIZE + 1)
            mime, font_format = font_type(contents)
        except (OSError, ValueError):
            continue
        data = b64encode(contents).decode("ascii")
        family = "Century Gothic Shared Bold" if slot == "bold" else "Century Gothic Shared"
        rules.append(
            f'@font-face {{font-family:"{family}";'
            f'src:url("data:{mime};base64,{data}") format("{font_format}");'
            f'font-weight:{weight};font-display:swap;}}'
        )
    if rules:
        return "<style>" + "".join(rules) + "</style>"
    return ""
