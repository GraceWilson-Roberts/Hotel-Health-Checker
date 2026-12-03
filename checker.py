import re
import unicodedata
from collections import Counter, defaultdict


def name_key(value):
    text = unicodedata.normalize("NFKD", str(value).casefold())
    text = "".join(character for character in text if not unicodedata.combining(character))
    text = text.replace("’", "").replace("'", "").replace("&", " and ")
    return " ".join(re.findall(r"[^\W_]+", text))


def destinations_by_hotel(supplier_rows):
    options = defaultdict(dict)
    for hotel, destination in supplier_rows:
        hotel_key = name_key(hotel)
        destination = str(destination).strip()
        if hotel_key and (destination_key := name_key(destination)):
            options[hotel_key].setdefault(destination_key, destination)
    return {hotel: next(iter(names.values())) for hotel, names in options.items() if len(names) == 1}


def compare_hotels(sales, web_names, supplier_rows=None):
    """Compare records for one destination and keep the original sales values."""
    website = defaultdict(set)
    for name in web_names:
        if key := name_key(name):
            website[key].add(name.strip())

    suppliers = defaultdict(set)
    if supplier_rows is not None:
        for name, supplier in supplier_rows:
            if key := name_key(name):
                suppliers[key].add(supplier.strip())

    sales_counts = Counter(name_key(name) for name, _ in sales)
    results = []
    for name, last_sold in sales:
        key = name_key(name)
        web_matches = website.get(key, set())
        supplier_matches = suppliers.get(key, set())
        if not key:
            website_status = "Missing hotel name"
            supplier_status = "Needs hotel name"
        elif sales_counts[key] > 1 or len(web_matches) > 1:
            website_status = "Review duplicate names"
            supplier_status = "Needs manual review"
        elif web_matches:
            website_status = "Found on destination page"
            supplier_status = "Website match"
        else:
            website_status = "No match on destination page"
            if supplier_rows is None:
                supplier_status = "Supplier check needed"
            elif supplier_matches:
                supplier_status = "On sale in supplier export"
            else:
                supplier_status = "No on-sale match in export"

        results.append({
            "Hotel": name,
            "Last sold": last_sold,
            "Website check": website_status,
            "Website name": " | ".join(sorted(web_matches)),
            "Supplier check": supplier_status,
            "On-sale supplier": " | ".join(sorted(supplier_matches - {""}))
            if supplier_status == "On sale in supplier export" else "",
        })
    return results
