from datetime import date
from io import BytesIO
from pathlib import Path
from zipfile import BadZipFile
import sqlite3
import tomllib
from urllib.parse import urlsplit

import pandas as pd
import streamlit as st

from banner_photos import ROLES, banner_html, destination_photo, load_banner_photos, save_banner_photo
from checker import (
    CHECK_DATE, MISSING_DATE, ON_SALE, OVERDUE, RECENT, UNASSIGNED,
    add_salus, add_website, name_key, sales_portfolio,
)
from destination_map import destination_summary, world_chart
from holiday_directory import DirectoryCheck, DirectoryError, destination_url, scan_directory
from review_store import confirmation_database, read_confirmations
from review_view import show_report
from sharepoint_sources import SharePointError, SharePointReader, list_source, workbook_source

ROOT = Path(__file__).resolve().parent
SAMPLES = ROOT / "samples"
CODE_HEADERS = {"h code", "hcode", "hotel code", "property code"}
HOTEL_HEADERS = {"hotel", "hotel name", "property", "property name", "hotel description"}
DESTINATION_HEADERS = {"destination", "destination name", "resort", "location", "country"}
DATE_HEADERS = {"last sold", "last sold date", "last sale", "last sale date", "last booking date", "date last sold"}


def read_table(file, section, *, csv=False):
    try:
        if csv:
            return pd.read_csv(file, dtype=str, keep_default_na=False)
        with pd.ExcelFile(file, engine="openpyxl") as workbook:
            sheet = st.selectbox(f"{section} sheet", workbook.sheet_names)
            return workbook.parse(sheet, dtype=object, keep_default_na=False)
    except (ValueError, OSError, BadZipFile) as error:
        st.error(f"Could not read the file. {error}")
        return None


def read_upload(upload, section):
    return read_table(upload, section, csv=upload.name.lower().endswith(".csv"))


def connect_sharepoint(tenant, client, workbook_url, supplier_url, options):
    # Store data only for the current session and reset it when the sources change.
    identity = (tenant, client, workbook_url, supplier_url)
    stored = st.session_state.get("sharepoint_data", {})
    if stored.get("identity") != identity:
        stored = {"identity": identity}
        st.session_state["sharepoint_data"] = stored

    if options.button("Connect and load SharePoint", type="primary", disabled=not (tenant and client and (workbook_url or supplier_url))):
        stored = {"identity": identity}
        st.session_state["sharepoint_data"] = stored
        with st.spinner("Sign in to Microsoft to load the workbook and supplier list."):
            try:
                reader = SharePointReader(tenant, client)
            except SharePointError as error:
                options.error(str(error))
                return stored
            for key, label, url, parse, read in (
                ("workbook", "Sales workbook", workbook_url, workbook_source, reader.workbook),
                ("suppliers", "Supplier list", supplier_url, list_source, reader.supplier_list),
            ):
                if not url:
                    continue
                try:
                    stored[key] = read(parse(url))
                except SharePointError as error:
                    stored[f"{key}_error"] = f"{label} · {error}"

    for key in ("workbook_error", "suppliers_error"):
        if key in stored:
            options.error(stored[key])
    if "workbook" in stored and "suppliers" in stored:
        options.success("Sales workbook and supplier list loaded from SharePoint.")
    return stored


def choose_column(table, label, names, optional=False):
    columns = table.columns.tolist()
    index = next((i for i, column in enumerate(columns) if name_key(column) in names), None)
    if optional:
        columns = [None, *columns]
        index = 0 if index is None else index + 1
    return st.selectbox(label, columns, index=index, format_func=lambda value: "None" if value is None else str(value))


def private_link(label, url):
    try:
        parsed = urlsplit(url)
        host = parsed.hostname or ""
    except ValueError:
        st.caption("Enter the HTTPS SharePoint address in Source settings.")
        return
    if parsed.scheme == "https" and host.endswith(".sharepoint.com") and not parsed.username:
        st.link_button(label, url, width="stretch")
    elif url:
        st.caption("Enter the HTTPS SharePoint address in Source settings.")


def load_table(section, url, direct, live_data):
    private_link(f"Open {section} in SharePoint ↗", url)
    if direct:
        if live_data is None:
            st.caption(f"Connect to SharePoint to load {section}.")
            return None
        st.caption("Loaded from SharePoint")
        if section == "sales workbook":
            return read_table(BytesIO(live_data), "Sales workbook")
        return pd.DataFrame(live_data)
    upload = st.file_uploader(f"Upload {section}", type=["csv", "xlsx"])
    return read_upload(upload, section.capitalize()) if upload is not None else None


def sales_input(demo, workbook_url, direct, workbook):
    if demo:
        table = pd.read_csv(SAMPLES / "sample-sales.csv", dtype=str, keep_default_na=False)
        st.caption("Fictional sales workbook · as of 3 December 2026")
        return table[["H code", "Hotel", "Destination", "Last sold date"]].itertuples(index=False, name=None)

    table = load_table("sales workbook", workbook_url, direct, workbook)
    if table is None:
        return None
    if table.empty:
        st.info("The sales workbook has no hotel rows.")
        return None

    with st.expander("Match sales columns", expanded=not all(
        any(name_key(column) in headers for column in table.columns)
        for headers in (HOTEL_HEADERS, CODE_HEADERS, DATE_HEADERS)
    )):
        code = choose_column(table, "Sales H code", CODE_HEADERS, optional=True)
        hotel = choose_column(table, "Sales hotel name", HOTEL_HEADERS)
        destination = choose_column(table, "Sales destination", DESTINATION_HEADERS, optional=True)
        sold = choose_column(table, "Sales last-sold date", DATE_HEADERS)
    selected = [column for column in (code, hotel, destination, sold) if column is not None]
    if len(set(selected)) != len(selected):
        st.error("Choose a different sales column for each field.")
        return None
    if hotel is None or sold is None:
        return None
    if code is None:
        st.caption("Choose the sales H code column to match hotels to Salus.")
    return zip(
        table[code] if code is not None else [""] * len(table),
        table[hotel],
        table[destination] if destination is not None else [""] * len(table),
        table[sold],
    )


def salus_input(demo, supplier_url, direct, live_rows):
    if demo:
        table = pd.read_csv(SAMPLES / "sample-suppliers.csv", dtype=str, keep_default_na=False)
        return table[["H code", "Destination", "Supplier", "Status"]].itertuples(index=False, name=None), {"On sale"}, {"Off sale"}

    table = load_table("Salus supplier list", supplier_url, direct, live_rows)
    if table is None:
        return None, set(), set()
    if table.empty:
        st.info("Salus returned no supplier rows.")
        return [], set(), set()

    with st.expander("Match Salus columns and statuses", expanded=not all(
        any(name_key(column) in headers for column in table.columns)
        for headers in (CODE_HEADERS, {"status", "sale status", "on sale", "supplier status", "on sale status"})
    )):
        code = choose_column(table, "Salus H code", CODE_HEADERS)
        destination = choose_column(table, "Salus destination", DESTINATION_HEADERS, optional=True)
        supplier = choose_column(table, "Salus supplier name", {"supplier", "supplier name"}, optional=True)
        status = choose_column(table, "Salus sale status", {"status", "sale status", "on sale", "supplier status", "on sale status"}, optional=True)
        selected = [column for column in (code, destination, supplier, status) if column is not None]
        if len(set(selected)) != len(selected):
            st.error("Choose a different Salus column for each field.")
            return None, set(), set()
        if code is None:
            st.info("Choose the Salus H code column to match supplier rows.")
            return None, set(), set()
        choices = sorted(set(table[status].astype(str).str.strip()) - {""}) if status is not None else []
        on_sale = set(st.multiselect("Statuses that mean on sale", choices, default=[
            value for value in choices if name_key(value) == "on sale"
        ]))
        off_sale = set(st.multiselect("Statuses that mean off sale", choices, default=[
            value for value in choices if name_key(value) in {"off sale", "not on sale"}
        ]))
        if on_sale & off_sale:
            st.error("A Salus status can only mean on sale or off sale.")
            on_sale, off_sale = set(), set()

    return zip(
        table[code],
        table[destination] if destination is not None else [""] * len(table),
        table[supplier] if supplier is not None else [""] * len(table),
        table[status] if status is not None else [""] * len(table),
    ), on_sale, off_sale


def open_map_destination(chart_key):
    selection = st.session_state[chart_key].selection.get("destination_map", [])
    if selection and (destination := selection[0].get("Destination")):
        st.session_state["destination_tabs"] = destination
        st.session_state["expand_world_map"] = True
        st.session_state["map_focus"] = destination


def reset_world_view():
    st.session_state.pop("map_focus", None)


def destination_tabs(report, photos):
    totals = destination_summary(report)
    labels = ["All destinations", *totals["Destination"]]
    focus = st.session_state.get("map_focus")
    if focus not in labels:
        focus = None
    with st.container(border=True, key="map_panel"):
        left, right = st.columns([4, 1], vertical_alignment="center")
        title = f"Map · {focus}" if focus else "World map"
        photo = destination_photo(photos, focus) if focus else photos.get("city")
        if photo:
            left.html(banner_html(title, photo, surface="map-banner", heading="h3"))
        else:
            left.subheader(title)
        expanded = right.toggle("Expand map", key="expand_world_map")
        chart, unmapped, has_points = world_chart(totals, height=460 if expanded else 315, focus=focus)
        if has_points:
            if focus:
                summary = totals.loc[totals["Destination"].eq(focus)].iloc[0]
                st.caption(f'{summary["Overdue"]:,} overdue · {summary["Recently_sold"]:,} recently sold · {summary["Dates_to_review"]:,} dates to review')
                right.button("Reset world view", on_click=reset_world_view)
            else:
                st.caption("Click a marker to zoom into that destination and open its hotel review.")
            key = f"world_sales_map_{focus or 'overview'}"
            st.altair_chart(chart, width="stretch", on_select=lambda: open_map_destination(key),
                            selection_mode="destination_map", key=key)
        else:
            st.altair_chart(chart, width="stretch")
        if unmapped or not has_points:
            st.caption("Destination tabs also include hotels without a map marker.")
    tabs = st.tabs(labels, key="destination_tabs", on_change="rerun")
    return next((label, tab) for label, tab in zip(labels, tabs) if tab.open)


def website_evidence(destination, evidence):
    with st.expander(f"Check the website for {destination}", expanded=destination not in evidence):
        suggested = {
            "united states": "usa", "united states of america": "usa", "u s a": "usa",
        }.get(name_key(destination), name_key(destination).replace(" ", "-"))
        address = st.text_input(
            "Destination URL or slug", value=suggested, key=f"slug_{destination}",
            help="Use a slug such as usa, or paste the official destination page address from your browser.",
        )
        try:
            url = destination_url(address)
        except DirectoryError as error:
            evidence.pop(destination, None)
            st.caption(str(error))
            return

        check = evidence.get(destination)
        if check is not None and check.url != url:
            evidence.pop(destination)
            check = None
        left, right = st.columns([1, 2])
        if left.button("Scan hotel listings", key=f"scan_website_{destination}", type="primary"):
            with st.spinner(f"Reading hotel listings for {destination}. If a browser window opens, complete any region or cookie prompt there."):
                try:
                    check = scan_directory(url)
                    evidence[destination] = check
                    st.session_state.get("photo_lookups", {}).pop(destination, None)
                except DirectoryError as error:
                    evidence.pop(destination, None)
                    check = None
                    st.error(str(error))
        right.link_button("Open Virgin Atlantic Holidays directory ↗", url)
        if check is not None:
            if check.complete:
                st.success(f"Read all {len(check.names):,} hotels reported by the directory.")
            else:
                st.info(f"Read {len(check.names):,} hotel listings. The page did not confirm the full count, so unmatched hotels are unconfirmed.")


st.set_page_config(page_title="Hotel Health Checker | Virgin Atlantic Holidays", layout="wide")
st.html(ROOT / "dashboard.css")
photos = load_banner_photos(ROOT / "assets" / "banners")

config = ROOT / "sources.local.toml"
try:
    sources = tomllib.loads(config.read_text(encoding="utf-8")) if config.exists() else {}
except (OSError, tomllib.TOMLDecodeError):
    st.warning("Could not read sources.local.toml. Enter the settings below.")
    sources = {}

st.html("""
<div class="holiday-brand"><span>Virgin Atlantic<strong> Holidays</strong></span><span>HOTEL OPERATIONS</span></div>
""")
hero = st.empty()

toolbar, settings = st.columns([3, 2], vertical_alignment="top")
with toolbar:
    mode = st.segmented_control("Data source mode", ["SharePoint", "Upload files", "Sample data"], default="SharePoint", label_visibility="collapsed")
direct = mode in ("SharePoint", None)
demo = mode == "Sample data"
with settings:
    with st.expander("Banner photos"):
        st.caption("Choose JPG, PNG or WebP files up to 5 MB each.")
        uploads = {
            role: st.file_uploader(label, type=["jpg", "jpeg", "png", "webp"], key=f"banner_{role}")
            for role, label in ROLES.items()
        }
        if st.button("Apply banner photos", disabled=not any(uploads.values())):
            saved = []
            for role, upload in uploads.items():
                if upload is None:
                    continue
                try:
                    save_banner_photo(role, upload.getvalue())
                    saved.append(ROLES[role])
                except (ValueError, OSError) as error:
                    st.error(f"{ROLES[role]} could not be saved. {error}")
            if saved:
                st.success("Saved " + ", ".join(saved) + ".")
                photos = load_banner_photos(ROOT / "assets" / "banners")
    with st.expander("Source settings"):
        workbook_url = st.text_input("Sales workbook SharePoint URL", sources.get("sales_workbook", "")).strip()
        supplier_url = st.text_input("Salus SharePoint URL", sources.get("supplier_list", "")).strip()
        tenant_id = st.text_input("Entra directory (tenant) ID", sources.get("tenant_id", "")).strip()
        client_id = st.text_input("Entra application (client) ID", sources.get("client_id", "")).strip()
        st.caption("Use the Entra app registration your Microsoft 365 administrator approved for this checker.")
    if direct and not (tenant_id and client_id and (workbook_url or supplier_url)):
        st.caption("Add the source URLs and Entra app details in Source settings.")

hero.html(banner_html(
    "Hotel Health Checker", photos.get("coast") or photos.get("city") or photos.get("spa"),
    surface="holiday-hero", heading="h1",
    detail="Find hotels overdue for a sale and review their Salus status and website listing by destination.",
))
connected = connect_sharepoint(tenant_id, client_id, workbook_url, supplier_url, settings) if direct else {}

sales_column, salus_column = st.columns(2, gap="medium")
with sales_column, st.container(border=True, key="sales_panel"):
    st.subheader("Sold-hotels workbook")
    sales = sales_input(demo, workbook_url, direct, connected.get("workbook"))
with salus_column, st.container(border=True, key="supplier_panel"):
    st.subheader("Salus supplier status")
    st.caption("Match hotels across both sources by H code.")
    salus, on_sale, off_sale = salus_input(demo, supplier_url, direct, connected.get("suppliers"))

if sales is None:
    st.info("Load the sold-hotels workbook to see the dashboard, or choose Sample data for a walkthrough.")
    st.stop()

heading, threshold_column = st.columns([3, 1], vertical_alignment="center")
heading.subheader("Sales overview")
overdue_days = threshold_column.number_input("Overdue after (days)", min_value=1, max_value=3650, value=90, step=1)
portfolio = sales_portfolio(sales, date(2026, 12, 3) if demo else date.today(), overdue_days)
for column, label, value in zip(
    st.columns(4),
    ("Hotels in sales file", "Sold recently", "Overdue", "Dates to review"),
    (len(portfolio), int(portfolio["Sales recency"].eq(RECENT).sum()),
     int(portfolio["Sales recency"].eq(OVERDUE).sum()),
     int(portfolio["Sales recency"].isin([MISSING_DATE, CHECK_DATE]).sum())),
):
    column.metric(label, f"{value:,}", border=True)

report = add_salus(portfolio, salus, on_sale, off_sale)
if salus is not None:
    priority = report["Sales recency"].eq(OVERDUE) & report["Salus status"].eq(ON_SALE)
    st.caption(f"Overdue and still on sale in Salus · {priority.sum():,}")
destination, destination_tab = destination_tabs(report, photos)
evidence = {
    "Barbados": DirectoryCheck(destination_url("barbados"), tuple((SAMPLES / "sample-website-hotels.txt").read_text().splitlines()), True),
    "USA": DirectoryCheck(destination_url("usa"), ("Oceanline Resort", "Outrigger Reef Waikiki Beach Resort"), True),
} if demo else st.session_state.setdefault("website_evidence", {})
if demo:
    confirmations = st.session_state.setdefault("sample_confirmations", {})
    database = None
else:
    database = confirmation_database()
    try:
        confirmations = read_confirmations(database)
    except (OSError, sqlite3.Error):
        st.warning("Could not load name confirmations from this computer.")
        confirmations = {}

with destination_tab:
    if not demo and destination not in {"All destinations", UNASSIGNED}:
        website_evidence(destination, evidence)
    check = evidence.get(destination)
    photo = photos.get("spa") if destination == "All destinations" else destination_photo(photos, destination)
    show_report(add_website(report, evidence, confirmations), destination, check, confirmations, database, photo)
