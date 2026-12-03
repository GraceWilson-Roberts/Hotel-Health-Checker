import re
import unicodedata
from collections import Counter, defaultdict
from datetime import date, datetime
from numbers import Real

import pandas as pd

RECENT = "Sold recently"
OVERDUE = "Overdue"
MISSING_DATE = "No last-sold date"
CHECK_DATE = "Check last-sold date"
ON_SALE = "On sale"
OFF_SALE = "Off sale"
ONLINE = "Listed online"
UNASSIGNED = "Unassigned destination"
WEB_UNCHECKED = "Not checked"


def name_key(value):
    text = unicodedata.normalize("NFKD", str(value).casefold())
    text = "".join(character for character in text if not unicodedata.combining(character))
    text = text.replace("’", "").replace("'", "").replace("&", " and ")
    return " ".join(re.findall(r"[^\W_]+", text))


def code_key(value):
    if pd.isna(value):
        return ""
    if isinstance(value, Real) and not isinstance(value, bool) and float(value).is_integer():
        return str(int(value))
    return str(value).strip().upper()


def parse_sold_date(value):
    if pd.isna(value):
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if not isinstance(value, str) or not value.strip() or value.strip().isdigit():
        return None
    text = value.strip()
    if re.match(r"^\d{4}-\d{2}-\d{2}(?:$|[ T])", text):
        parsed = pd.to_datetime(text, errors="coerce")
    else:
        parsed = pd.to_datetime(text, errors="coerce", format="mixed", dayfirst=True)
    return None if pd.isna(parsed) else parsed.date()


def unique_labels(values):
    return {name_key(value): value for value in values if name_key(value)}


def sales_portfolio(sales, as_of, overdue_days):
    """Return one record per H code, and retain each uncoded sales row for review."""
    groups = defaultdict(list)
    for index, (code, hotel, destination, raw_date) in enumerate(sales):
        code = code_key(code)
        groups[("code", code) if code else ("row", index)].append(
            (code, str(hotel).strip(), str(destination).strip(), raw_date, parse_sold_date(raw_date))
        )

    portfolio = []
    for records in groups.values():
        dated = [row for row in records if row[4] is not None]
        latest = max(dated, key=lambda row: row[4]) if dated else records[0]
        code, hotel, _, _, sold = latest
        destinations = unique_labels(row[2] for row in records)
        names = unique_labels(row[1] for row in records)
        days_ago = (as_of - sold).days if sold and sold <= as_of else None
        invalid_date = any(row[4] is None and not pd.isna(row[3]) and bool(str(row[3]).strip()) for row in records)
        if sold and sold <= as_of:
            sales_status = OVERDUE if days_ago >= overdue_days else RECENT
        elif sold or invalid_date:
            sales_status = CHECK_DATE
        else:
            sales_status = MISSING_DATE
        notes = []
        if not code:
            notes.append("Missing sales H code")
        if invalid_date:
            notes.append("Unreadable sales date")
        if len(names) > 1:
            notes.append("Multiple hotel names for this sales H code")
        if len(destinations) > 1:
            notes.append("Multiple sales destinations for this H code")
        portfolio.append({
            "H code": code,
            "Hotel": hotel or next(iter(names.values()), ""),
            "Destination": next(iter(destinations.values())) if len(destinations) == 1 else UNASSIGNED,
            "Last sold": sold.isoformat() if sold else "",
            "Days since sold": days_ago,
            "Sales recency": sales_status,
            "Data notes": " · ".join(notes),
        })
    return pd.DataFrame(portfolio).astype({"Days since sold": "Int64"})


def add_salus(portfolio, salus_rows, on_sale, off_sale):
    by_code = defaultdict(list)
    if salus_rows is not None:
        for code, destination, supplier, status in salus_rows:
            if key := code_key(code):
                by_code[key].append((str(destination).strip(), str(supplier).strip(), str(status).strip()))

    results = []
    for hotel in portfolio.to_dict("records"):
        code = hotel["H code"]
        rows = by_code.get(code, [])
        statuses = {status for _, _, status in rows if status}
        destinations = unique_labels(destination for destination, _, _ in rows)
        if salus_rows is None:
            state = "Salus not loaded"
        elif not code:
            state = "Missing H code"
        elif not rows:
            state = "No H code match in Salus"
        elif len(destinations) > 1:
            state = "Review Salus destinations"
        elif any(status in on_sale for _, _, status in rows):
            state = ON_SALE
        elif all(status in off_sale for _, _, status in rows):
            state = OFF_SALE
        else:
            state = "Status unconfirmed"
        if len(destinations) == 1:
            hotel["Destination"] = next(iter(destinations.values()))
        hotel["Salus status"] = state
        hotel["Salus source statuses"] = " | ".join(sorted(statuses))
        hotel["On-sale suppliers"] = " | ".join(sorted({supplier for _, supplier, status in rows if supplier and status in on_sale})) if state == ON_SALE else ""
        results.append(hotel)
    report = pd.DataFrame(results).astype({"Days since sold": "Int64"})
    # Collapse case and punctuation differences in destination labels before grouping.
    labels = unique_labels(report["Destination"])
    report["Destination"] = report["Destination"].map(lambda value: labels[name_key(value)])
    return report


def add_website(report, evidence):
    names = defaultdict(set)
    duplicates = Counter(
        (destination, name_key(hotel))
        for destination, hotel in report[["Destination", "Hotel"]].itertuples(index=False, name=None)
    )
    for destination, check in evidence.items():
        for hotel in check.names:
            if key := name_key(hotel):
                names[destination, key].add(hotel)

    checks = []
    matches = []
    for destination, hotel in report[["Destination", "Hotel"]].itertuples(index=False, name=None):
        key = name_key(hotel)
        candidates = names[destination, key]
        if destination not in evidence:
            status = WEB_UNCHECKED
        elif not key:
            status = "Missing hotel name"
        elif duplicates[destination, key] > 1 or len(candidates) > 1:
            status = "Review duplicate name"
        elif candidates:
            status = ONLINE
        elif not evidence[destination].complete:
            status = "Unconfirmed · partial scan"
        else:
            status = "Not found on checked page"
        checks.append(status)
        matches.append(" | ".join(sorted(candidates)))
    return report.assign(**{"Website listing": checks, "Website match": matches})
