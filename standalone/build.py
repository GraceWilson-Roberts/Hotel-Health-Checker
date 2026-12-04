"""Build the offline HTML edition with a pinned, vendored workbook reader."""

import argparse
import ast
import csv
import hashlib
import json
from pathlib import Path
from urllib.request import urlopen


ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "standalone"
ASSETS = ROOT / "assets"
VENDOR_URL = "https://cdn.jsdelivr.net/npm/exceljs@4.4.0/"
VENDOR_SHA = "7e49da68588e250dbb8bba190d2caa8ab3787cc0284bda1d8b2f805c4df742c9"
LICENSE_SHA = "2ed526b7e7c7681dc2347995b5036ddf73dc27d0539cdea59b6d4a72b63a57a0"


def verified_text(path, relative_url, expected):
    if path:
        data = path.read_bytes()
    else:
        with urlopen(VENDOR_URL + relative_url, timeout=20) as response:
            data = response.read()
    if hashlib.sha256(data).hexdigest() != expected:
        raise ValueError(f"Checksum mismatch for {relative_url}.")
    return data.decode("utf-8")


def sample_rows(filename, columns):
    with (ROOT / "samples" / filename).open(encoding="utf-8", newline="") as source:
        return [{key: row[header] for key, header in columns.items()} for row in csv.DictReader(source)]


def bundled_data():
    python_map = ast.parse((ROOT / "destination_map.py").read_text(encoding="utf-8"))
    places = next(
        ast.literal_eval(statement.value)
        for statement in python_map.body
        if isinstance(statement, ast.Assign)
        and any(isinstance(target, ast.Name) and target.id == "PLACES" for target in statement.targets)
    )
    barbados = (ROOT / "samples" / "sample-website-hotels.txt").read_text(encoding="utf-8").splitlines()
    return {
        "places": places,
        "topology": json.loads((ASSETS / "world-countries.topojson").read_text(encoding="utf-8")),
        "sales": sample_rows("sample-sales.csv", {
            "code": "H code", "hotel": "Hotel", "destination": "Destination", "date": "Last sold date",
        }),
        "salus": sample_rows("sample-suppliers.csv", {
            "code": "H code", "destination": "Destination", "supplier": "Supplier", "status": "Status",
        }),
        "evidence": {
            "barbados": {"complete": True, "listings": [{"name": name} for name in barbados]},
            "usa": {"complete": True, "listings": [
                {"name": "Oceanline Resort"}, {"name": "Outrigger Reef Waikiki Beach Resort"},
            ]},
        },
    }


def build(vendor_path, license_path):
    vendor = verified_text(vendor_path, "dist/exceljs.min.js", VENDOR_SHA)
    vendor = vendor.removesuffix("\n//# sourceMappingURL=exceljs.min.js.map").removesuffix(
        "\n//# sourceMappingURL=exceljs.min.js.map\n"
    )
    license_text = verified_text(license_path, "LICENSE", LICENSE_SHA)
    map_license = (ASSETS / "world-atlas.LICENSE").read_text(encoding="utf-8")
    data = json.dumps(bundled_data(), ensure_ascii=True, separators=(",", ":")).replace("<", r"\u003c")
    directory = (ROOT / "browser-extension" / "directory.js").read_text(encoding="utf-8")
    script = directory + "\n" + (SOURCE / "app.js").read_text(encoding="utf-8")
    html = (SOURCE / "index.html").read_text(encoding="utf-8")
    html = html.replace("<!-- BUNDLED DATA -->", f"<!-- World Atlas licence\n{map_license}-->\n<script>const BUNDLE = {data};</script>")
    html = html.replace("<!-- BUNDLED WORKBOOK READER -->", f"<!-- ExcelJS licence\n{license_text}-->\n<script>\n{vendor}\n</script>")
    html = html.replace("<!-- APP SCRIPT -->", f"<script>\n{script}\n</script>")
    (ROOT / "hotel-health-checker.html").write_text(html, encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--vendor", type=Path)
    parser.add_argument("--license", type=Path)
    args = parser.parse_args()
    build(args.vendor, args.license)
