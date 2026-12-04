from datetime import date
from io import BytesIO
import os
from pathlib import Path
from zipfile import BadZipFile
import sqlite3
import tomllib
from urllib.parse import urlsplit

import pandas as pd
import streamlit as st

from banner_photos import banner_html, brand_html, header_photo, save_header_images
from brand_fonts import brand_font_style, font_type, save_fonts
from checker import (
    CHECK_DATE, MISSING_DATE, ON_SALE, OVERDUE, RECENT, UNASSIGNED,
    add_salus, add_website, name_key, sales_portfolio,
)
from destination_map import destination_summary, world_chart
from holiday_directory import DirectoryCheck, DirectoryError, destination_url, scan_directory
from review_store import confirmation_database, read_confirmations
from review_view import show_report
from sharepoint_sources import SharePointError, SharePointReader, list_source, workbook_source
from shared_uploads import read_shared_upload, save_shared_upload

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


def shared_table(slot, section, *, refreshing):
    try:
        saved = read_shared_upload(slot)
    except (ValueError, OSError):
        st.error(f"Could not read the shared {section}. You can upload a replacement.")
        saved = None

    if refreshing:
        with st.form(f"shared_upload_{slot}", border=False, clear_on_submit=True):
            upload = st.file_uploader(f"Upload {section}", type=["csv", "xlsx"], key=f"upload_{slot}")
            submitted = st.form_submit_button("Replace shared file" if saved else "Save shared file")
        if submitted and upload is None:
            st.error("Choose a file to save.")
        elif submitted:
            try:
                saved = save_shared_upload(slot, upload.name, upload.getvalue())
            except (ValueError, OSError) as error:
                st.error(f"Could not save the shared {section}. {error}")
            else:
                st.success("Shared file saved.")
    if saved is None:
        return None
    st.text(f"Shared file · {saved.name}")
    return read_table(BytesIO(saved.contents), section.capitalize(), csv=saved.is_csv)


def connect_sharepoint(tenant, client, workbook_url, supplier_url, options, *, connect):
    # Store data only for the current session and reset it when the sources change.
    identity = (tenant, client, workbook_url, supplier_url)
    stored = st.session_state.get("sharepoint_data", {})
    if stored.get("identity") != identity:
        stored = {"identity": identity}
        st.session_state["sharepoint_data"] = stored

    if connect:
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


@st.dialog("Connect to SharePoint")
def sharepoint_dialog(sources):
    with st.form("sharepoint_connection", border=False):
        workbook = st.text_input("Sales workbook SharePoint URL", sources.get("sales_workbook", "")).strip()
        supplier = st.text_input("Salus SharePoint URL", sources.get("supplier_list", "")).strip()
        tenant = st.text_input("Entra directory (tenant) ID", sources.get("tenant_id", "")).strip()
        client = st.text_input("Entra application (client) ID", sources.get("client_id", "")).strip()
        if st.form_submit_button("Connect and load SharePoint", type="primary"):
            if not tenant or not client or not (workbook or supplier):
                st.error("Enter the tenant ID, client ID and at least one SharePoint URL.")
                return
            st.session_state["sharepoint_sources"] = {
                "sales_workbook": workbook, "supplier_list": supplier,
                "tenant_id": tenant, "client_id": client,
            }
            st.session_state["connect_sharepoint_now"] = True
            st.rerun()


@st.dialog("Edit branding")
def branding_dialog():
    with st.form("header_images", border=False):
        st.caption("Choose JPG, PNG or WebP files up to 5 MB each.")
        hero = st.file_uploader("Hero image", type=["jpg", "jpeg", "png", "webp"])
        logo = st.file_uploader("Virgin Atlantic Holidays logo", type=["jpg", "jpeg", "png", "webp"])
        st.caption("Add approved web font files if Century Gothic is unavailable on a viewer’s computer.")
        regular = st.file_uploader("Century Gothic regular", type=["woff2", "woff", "ttf", "otf"])
        bold = st.file_uploader("Century Gothic bold", type=["woff2", "woff", "ttf", "otf"])
        submitted = st.form_submit_button("Save branding", type="primary")
    if submitted:
        photos = {slot: upload.getvalue() for slot, upload in (("header", hero), ("logo", logo)) if upload is not None}
        fonts = {slot: upload.getvalue() for slot, upload in (("regular", regular), ("bold", bold)) if upload is not None}
        if not photos and not fonts:
            st.error("Choose an image or font file to save.")
            return
        try:
            for contents in fonts.values():
                font_type(contents)
            if photos:
                save_header_images(photos)
            save_fonts(fonts)
        except (OSError, ValueError) as error:
            st.error(str(error))
        else:
            st.rerun()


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
        st.caption("Use an HTTPS SharePoint address when connecting.")
        return
    if parsed.scheme == "https" and host.endswith(".sharepoint.com") and not parsed.username:
        st.link_button(label, url, width="stretch")
    elif url:
        st.caption("Use an HTTPS SharePoint address when connecting.")


def load_table(slot, section, url, direct, live_data, *, refreshing):
    private_link(f"Open {section} in SharePoint ↗", url)
    if direct:
        if live_data is None:
            st.caption(f"Connect to SharePoint to load {section}.")
            return None
        st.caption("Loaded from SharePoint")
        if section == "sales workbook":
            return read_table(BytesIO(live_data), "Sales workbook")
        return pd.DataFrame(live_data)
    return shared_table(slot, section, refreshing=refreshing)


def sales_input(demo, workbook_url, direct, workbook, *, refreshing):
    if demo:
        table = pd.read_csv(SAMPLES / "sample-sales.csv", dtype=str, keep_default_na=False)
        st.caption("Fictional sales workbook · as of 3 December 2026")
        return table[["H code", "Hotel", "Destination", "Last sold date"]].itertuples(index=False, name=None)

    table = load_table("sales", "sales workbook", workbook_url, direct, workbook, refreshing=refreshing)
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


def salus_input(demo, supplier_url, direct, live_rows, *, refreshing):
    if demo:
        table = pd.read_csv(SAMPLES / "sample-suppliers.csv", dtype=str, keep_default_na=False)
        return table[["H code", "Destination", "Supplier", "Status"]].itertuples(index=False, name=None), {"On sale"}, {"Off sale"}

    table = load_table("salus", "Salus supplier list", supplier_url, direct, live_rows, refreshing=refreshing)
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


def destination_tabs(report):
    totals = destination_summary(report)
    labels = ["All destinations", *totals["Destination"]]
    focus = st.session_state.get("map_focus")
    if focus not in labels:
        focus = None
    with st.container(border=True, key="map_panel"):
        left, right = st.columns([4, 1], vertical_alignment="center")
        title = f"Map · {focus}" if focus else "World map"
        left.html(banner_html(title, surface="map-banner", heading="h3"))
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


def website_evidence(destination, evidence, *, hosted):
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
            loading = f"Reading hotel listings for {destination}."
            if not hosted:
                loading += " If a browser window opens, complete any region or cookie prompt there."
            with st.spinner(loading):
                try:
                    check = scan_directory(url, allow_browser_window=not hosted)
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
if font_css := brand_font_style():
    st.html(font_css)

config = ROOT / "sources.local.toml"
try:
    sources = tomllib.loads(config.read_text(encoding="utf-8")) if config.exists() else {}
except (OSError, tomllib.TOMLDecodeError):
    st.warning("Could not read sources.local.toml. Use Connect to SharePoint to enter the details.")
    sources = {}

st.html(brand_html(ROOT / "assets"))
hero_photo = header_photo(ROOT / "assets" / "banners")
st.html(banner_html(
    "Hotel Health Checker", surface="holiday-hero", heading="h1", photo=hero_photo,
    detail="Find hotels overdue for a sale and review their Salus status and website listing by destination.",
))

hosted = os.environ.get("HOTEL_HEALTH_CHECKER_HOSTED", "").lower() in {"1", "true", "yes"}
modes = ["Upload files", "Sample data"] if hosted else ["SharePoint", "Upload files", "Sample data"]
mode = st.session_state.get("active_data_mode", "Upload files")
if mode not in modes:
    mode = "Upload files"
refreshing = st.session_state.get("refreshing_data", False)

toolbar, connection = st.columns([3, 2], vertical_alignment="center")
with toolbar:
    refresh_button, brand_button = st.columns([1, 2], vertical_alignment="center")
    refresh_button.button(
        "Done" if refreshing else "Refresh data", type="primary", on_click=st.session_state.update,
        args=({"refreshing_data": not refreshing},),
    )
    if brand_button.button("Edit branding", type="tertiary"):
        branding_dialog()
    if refreshing:
        mode = st.segmented_control(
            "Data source mode", modes, default=mode, key="data_source_mode", label_visibility="collapsed",
        ) or mode
        st.session_state["active_data_mode"] = mode
direct = mode == "SharePoint"
demo = mode == "Sample data"
sources = st.session_state.get("sharepoint_sources", sources)
workbook_url = sources.get("sales_workbook", "")
supplier_url = sources.get("supplier_list", "")
connected = {}
if direct:
    if refreshing and connection.button("Connect to SharePoint", type="primary"):
        sharepoint_dialog(sources)
    connected = connect_sharepoint(
        sources.get("tenant_id", ""), sources.get("client_id", ""), workbook_url, supplier_url, connection,
        connect=st.session_state.pop("connect_sharepoint_now", False),
    )
elif refreshing and not demo:
    connection.caption("Saved files are available to everyone using this site.")

sales_column, salus_column = st.columns(2, gap="medium")
with sales_column, st.container(border=True, key="sales_panel"):
    st.subheader("Sold-hotels workbook")
    sales = sales_input(demo, workbook_url, direct, connected.get("workbook"), refreshing=refreshing)
with salus_column, st.container(border=True, key="supplier_panel"):
    st.subheader("Salus supplier status")
    st.caption("Match hotels across both sources by H code.")
    salus, on_sale, off_sale = salus_input(demo, supplier_url, direct, connected.get("suppliers"), refreshing=refreshing)

if sales is None:
    if refreshing:
        st.info("Load the sold-hotels workbook to see the dashboard, or choose Sample data for a walkthrough.")
    else:
        st.info("Select Refresh data to load a sales workbook or explore sample data.")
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
destination, destination_tab = destination_tabs(report)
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
        website_evidence(destination, evidence, hosted=hosted)
    check = evidence.get(destination)
    show_report(add_website(report, evidence, confirmations), destination, check, confirmations, database)
