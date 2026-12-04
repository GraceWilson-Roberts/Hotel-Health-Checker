"""Scan an official VAH destination and save a file for the HTML dashboard."""

import argparse
from itertools import count
import json
from pathlib import Path
from urllib.parse import unquote, urlsplit, urlunsplit

from checker import name_key
from holiday_directory import DirectoryError, destination_url, scan_directory


USA_ALIASES = {"united states", "united states of america", "u s a"}


def capture_url(selection):
    if "://" in selection:
        return destination_url(selection)
    label = name_key(selection)
    slug = "usa" if label in USA_ALIASES else label.replace(" ", "-")
    return destination_url(slug)


def capture_payload(check):
    if not check.names:
        raise DirectoryError("No hotel listings were found to save.")
    parts = urlsplit(destination_url(check.url))
    public_url = urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))
    links = dict(check.hotel_links)
    images = dict(check.hotel_images)
    records = [
        {"name": name, "link": links.get(name_key(name), ""), "photo": images.get(name_key(name), "")}
        for name in check.names
    ]
    return {
        "type": "hotel-health-checker-directory",
        "version": 1,
        "source": public_url,
        "complete": check.complete,
        "listings": records,
    }


def save_capture(check, output_directory):
    capture = capture_payload(check)
    city = unquote(urlsplit(capture["source"]).path.rstrip("/").rsplit("/", 1)[-1]).lower()
    stem = name_key(city.removesuffix(".html").removesuffix("-hotels")).replace(" ", "-")
    stem = stem[:70] or "destination"
    data = json.dumps(capture, ensure_ascii=False)
    output_directory.mkdir(parents=True, exist_ok=True)
    for number in count():
        suffix = f"-{number + 1}" if number else ""
        path = output_directory / f"{stem}-hotel-listings{suffix}.json"
        try:
            file = path.open("x", encoding="utf-8")
        except FileExistsError:
            continue
        try:
            with file:
                file.write(data)
                file.write("\n")
        except OSError:
            path.unlink(missing_ok=True)
            raise
        return path


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destinations", nargs="*", help="Destination names, slugs, or official directory URLs. Quote names with spaces.")
    parser.add_argument("--output-dir", type=Path, default=Path.home() / "Downloads", help="Folder for the listing captures.")
    args = parser.parse_args(argv)
    selections = args.destinations
    if not selections:
        print("Enter a destination such as USA or Barbados, or paste its Virgin Atlantic Holidays directory address.")
        print("Separate destinations with commas to capture more than one.")
        try:
            selections = input("Destination: ").split(",")
        except EOFError:
            return 0
    selections = [value.strip() for value in selections if value.strip()]
    if not selections:
        return 0

    failed = False
    seen = set()
    for selection in selections:
        try:
            url = capture_url(selection)
            if url in seen:
                continue
            seen.add(url)
            print(f"Reading {selection}. If a browser window opens, complete any region or cookie prompt.", flush=True)
            result = scan_directory(url)
            path = save_capture(result, args.output_dir)
        except (DirectoryError, OSError) as error:
            print(f"{selection}: {error}")
            failed = True
            continue
        count_saved = len(result.names)
        label = "hotel listing" if count_saved == 1 else "hotel listings"
        print(f"Saved {count_saved:,} {label} to {path}")
        if not result.complete:
            print("This capture may be partial. The dashboard will leave unmatched hotels unconfirmed.")
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
