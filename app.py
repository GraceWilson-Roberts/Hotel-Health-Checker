from datetime import date
from io import BytesIO
from pathlib import Path
from zipfile import BadZipFile
import tomllib
from urllib.parse import urlsplit

import pandas as pd
import streamlit as st

from checker import compare_hotels, destinations_by_hotel, name_key
from sharepoint_sources import SharePointError, SharePointReader, list_source, workbook_source

ROOT = Path(__file__).resolve().parent
SAMPLES = ROOT / "samples"
DESTINATION_BASE = "https://www.virginatlantic.com/holidays/destinations/"
WEBSITE_MATCH = "Found on destination page"
SUPPLIER_MATCH = "On sale in supplier export"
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

    if options.button("Connect and load SharePoint", type="primary", disabled=not all(identity)):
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


def date_text(value):
    if isinstance(value, date):
        return value.strftime("%Y-%m-%d")
    return str(value)


def spreadsheet_safe(value):
    text = str(value)
    if text.lstrip().startswith(("=", "+", "-", "@")) or text.startswith(("\t", "\r", "\n")):
        return "'" + text
    return text


def sales_panel(demo, workbook_url, direct, workbook):
    if demo:
        return pd.read_csv(SAMPLES / "sample-sales.csv", dtype=str, keep_default_na=False), "Hotel", "Last sold date", "Destination"

    private_link("Open SharePoint workbook ↗", workbook_url)
    if direct:
        if workbook is None:
            st.caption("Connect to SharePoint to load the sales workbook.")
            return None
        st.caption("Live SharePoint workbook")
        sales = read_table(BytesIO(workbook), "Sales workbook")
    else:
        upload = st.file_uploader("Upload the sales workbook", type=["csv", "xlsx"])
        if upload is None:
            return None
        sales = read_upload(upload, "Sales workbook")
    if sales is None:
        return None
    if sales.empty:
        st.info("The selected sheet contains no hotel rows.")
        return None

    guesses = [
        any(name_key(column) in headers for column in sales.columns)
        for headers in (HOTEL_HEADERS, DESTINATION_HEADERS, DATE_HEADERS)
    ]
    with st.expander("Match workbook columns", expanded=not all(guesses)):
        hotel = choose_column(sales, "Hotel name column", HOTEL_HEADERS)
        sold = choose_column(sales, "Last sold date column", DATE_HEADERS)
        destination = choose_column(sales, "Destination column", DESTINATION_HEADERS, optional=True)
    if hotel is None or sold is None:
        return None
    selected = [column for column in (hotel, sold, destination) if column is not None]
    if len(set(selected)) != len(selected):
        st.error("Choose a different workbook column for each field.")
        return None
    return sales, hotel, sold, destination


def website_panel(destination, demo):
    if not destination:
        st.caption("Choose a destination to open its hotel directory.")
        return [], False
    suggested_slug = {
        "united states": "usa", "united states of america": "usa", "u s a": "usa",
    }.get(name_key(destination), name_key(destination).replace(" ", "-"))
    slug = st.text_input(
        "Destination URL slug",
        value=suggested_slug,
        key=f"slug_{demo}_{destination}",
        help="The part before -hotels in the website address. For example, usa.",
    )
    clean_slug = slug.removesuffix("-hotels")
    if clean_slug and all(part.isascii() and part.isalnum() for part in clean_slug.split("-")):
        st.link_button("Open hotel directory ↗", f"{DESTINATION_BASE}{clean_slug.lower()}-hotels", width="stretch")
    else:
        st.caption("Use letters, numbers and hyphens for the URL slug.")

    if demo:
        names = (SAMPLES / "sample-website-hotels.txt").read_text().splitlines()
        st.caption("Sample directory hotel · " + ", ".join(names))
        return names, True

    confirmation_key = f"website_confirmed_{destination}_{clean_slug}"
    pasted = st.text_area(
        "Hotels shown on the page",
        placeholder="Paste one hotel name per line",
        key=f"website_{destination}_{clean_slug}",
        help="Load the full hotel list before copying names.",
        on_change=st.session_state.pop,
        args=(confirmation_key, None),
    )
    names = [line.strip() for line in pasted.splitlines() if name_key(line)]
    confirmed = st.checkbox(
        "I checked the full destination page",
        key=confirmation_key,
        help="Confirm after copying all listed hotels, or after verifying that the page shows zero hotels.",
    )
    return names, confirmed


def supplier_mapping(demo, supplier_url, direct, live_rows):
    if demo:
        table = pd.read_csv(SAMPLES / "sample-suppliers.csv", dtype=str, keep_default_na=False)
        st.caption("Sample export · Barbados")
        return table, "Hotel", "Destination", "Supplier", "Status", "sample"

    private_link("Open SharePoint supplier list ↗", supplier_url)
    if direct:
        if live_rows is None:
            st.caption("Connect to SharePoint to load the supplier list.")
            return None
        st.caption(f"Live SharePoint list · {len(live_rows):,} rows")
        if not live_rows:
            return None
        table = pd.DataFrame(live_rows)
        source_key = "sharepoint"
    else:
        upload = st.file_uploader("Upload the supplier export", type=["csv", "xlsx"])
        if upload is None:
            return None
        table = read_upload(upload, "Supplier export")
        source_key = upload.file_id
    if table is None:
        return None
    with st.expander("Match supplier columns"):
        hotel = choose_column(table, "Supplier hotel column", HOTEL_HEADERS | {"title"})
        region = choose_column(table, "Supplier destination column", DESTINATION_HEADERS, optional=True)
        supplier = choose_column(table, "Supplier name column", {"supplier", "supplier name"}, optional=True)
        status = choose_column(table, "Supplier sale status column", {"status", "sale status", "on sale", "supplier status"}, optional=True)
    columns = [column for column in (hotel, region, supplier, status) if column is not None]
    if hotel is None or len(set(columns)) != len(columns):
        st.info("In Match supplier columns, choose a hotel column and a different column for each field.")
        return None
    return table, hotel, region, supplier, status, source_key


def active_suppliers(destination, mapping, direct, demo):
    table, hotel, region, supplier, status, source_key = mapping
    if region is None:
        if direct:
            st.info("Choose the SharePoint destination column before checking suppliers.")
            return None
        if not st.checkbox(f"This export covers only {destination}", key=f"supplier_scope_{destination}"):
            return None
        scoped = table
    else:
        scoped = table.loc[table[region].map(name_key).eq(name_key(destination))]
        if scoped.empty:
            st.info("The supplier source has no rows for this destination.")
            return None

    if status is None:
        if direct:
            st.info("Choose the SharePoint sale-status column before checking suppliers.")
            return None
        if not st.checkbox("This export contains only on-sale hotels", key=f"prefiltered_{destination}"):
            return None
    else:
        available = sorted(set(table[status].astype(str).str.strip()) - {""})
        active = ["On sale"] if demo else st.multiselect(
            "Values that mean on sale", available,
            default=[value for value in available if name_key(value) == "on sale"] if direct else [],
            key=f"active_status_{destination}_{source_key}_{status}",
        )
        if not active:
            return None
        scoped = scoped.loc[scoped[status].astype(str).str.strip().isin(active)]

    names = scoped[supplier].astype(str) if supplier is not None else [""] * len(scoped)
    return list(zip(scoped[hotel].astype(str), names))


def show_report(sales, hotel, sold, destination, website_names, suppliers, direct):
    rows = list(zip(sales[hotel].astype(str), sales[sold].map(date_text)))
    report = pd.DataFrame(compare_hotels(rows, website_names, suppliers))
    report.insert(0, "Destination", destination)
    on_website = report["Website check"].eq(WEBSITE_MATCH)
    on_sale = report["Supplier check"].eq(SUPPLIER_MATCH)
    needs_review = ~(on_website | on_sale)
    if direct:
        report["Supplier check"] = report["Supplier check"].replace({
            SUPPLIER_MATCH: "On sale in SharePoint",
            "No on-sale match in export": "No on-sale match in SharePoint",
        })

    for column, label, value in zip(
        st.columns(4),
        ("Hotels checked", "Listed online", "On sale with supplier", "Needs review"),
        (len(report), int(on_website.sum()), int(on_sale.sum()), int(needs_review.sum())),
    ):
        column.metric(label, value, border=True)
    left, right = st.columns([4, 1], vertical_alignment="center")
    left.subheader(f"{destination} results")
    right.download_button(
        "Download CSV",
        report.map(spreadsheet_safe).to_csv(index=False).encode("utf-8-sig"),
        "hotel-health-results.csv",
        "text/csv",
        width="stretch",
    )
    view = st.segmented_control("Filter results", ["All hotels", "Needs review", "Listed online", "On sale with supplier"], default="All hotels", label_visibility="collapsed")
    filters = {"Needs review": needs_review, "Listed online": on_website, "On sale with supplier": on_sale}
    visible = report.loc[filters[view]] if view in filters else report
    st.dataframe(visible, hide_index=True, width="stretch", column_order=[
        "Hotel", "Last sold", "Website check", "Supplier check", "On-sale supplier", "Website name",
    ])
    st.caption("Matches use hotel names. Review aliases and duplicates before acting on an unmatched row. The CSV includes all results for this destination.")


st.set_page_config(page_title="Hotel Health Checker | Virgin Atlantic Holidays", layout="wide")
st.html(ROOT / "dashboard.css")

config = ROOT / "sources.local.toml"
sources = tomllib.loads(config.read_text(encoding="utf-8")) if config.exists() else {}

st.html("""
<div class="holiday-brand"><span>Virgin Atlantic<strong> Holidays</strong></span><span>HOTEL OPERATIONS</span></div>
<div class="holiday-hero">
  <h1>Hotel Health Checker</h1>
  <div>See which sold hotels appear online and which need a supplier check.</div>
</div>
""")

toolbar, settings = st.columns([3, 2], vertical_alignment="top")
with toolbar:
    mode = st.segmented_control(
        "Data source mode", ["SharePoint", "Upload files", "Sample data"],
        default="SharePoint", selection_mode="single", label_visibility="collapsed",
    )
direct = mode == "SharePoint" or mode is None
demo = mode == "Sample data"
with settings:
    with st.expander("Source settings"):
        workbook_url = st.text_input("Sales workbook SharePoint URL", sources.get("sales_workbook", "")).strip()
        supplier_url = st.text_input("Supplier list SharePoint URL", sources.get("supplier_list", "")).strip()
        tenant_id = st.text_input("Entra directory (tenant) ID", sources.get("tenant_id", "")).strip()
        client_id = st.text_input("Entra application (client) ID", sources.get("client_id", "")).strip()
        st.caption("Use the Entra app registration your Microsoft 365 administrator approved for this checker.")
    if direct and not all((workbook_url, supplier_url, tenant_id, client_id)):
        st.caption("Add the source URLs and Entra app details in Source settings to connect.")

connected = connect_sharepoint(tenant_id, client_id, workbook_url, supplier_url, settings) if direct else {}

sales_column, directory_column, supplier_column = st.columns([1, 1, 1], gap="medium")
with supplier_column:
    supplier_card = st.container(border=True, key="supplier_panel")
with supplier_card:
    st.markdown("### Supplier status")
    st.caption("Cross-check hotels missing from the directory.")
    mapping = supplier_mapping(demo, supplier_url, direct, connected.get("suppliers"))

with sales_column, st.container(border=True, key="sales_panel"):
    st.markdown("### Sold hotels")
    st.caption("Use the last-sold workbook to select your destination.")
    sales_source = sales_panel(demo, workbook_url, direct, connected.get("workbook"))
    destination = None
    if sales_source is not None:
        sales, hotel, sold, destination_field = sales_source
        destinations = sales[destination_field].astype(str).str.strip() if destination_field is not None else None
        if direct and mapping is not None and mapping[2] is not None:
            table, supplier_hotel, region, _, _, _ = mapping
            lookup = destinations_by_hotel(table[[supplier_hotel, region]].itertuples(index=False, name=None))
            matched = sales[hotel].map(name_key).map(lookup)
            st.caption(f"{matched.notna().sum():,} rows matched a destination in SharePoint.")
            destinations = matched.fillna("") if destinations is None else matched.fillna(destinations)
        if destinations is None and direct:
            st.info("Choose the hotel and destination columns in the SharePoint supplier list to map this workbook.")
        elif destinations is None:
            destination = st.text_input("Destination in this file", help="Use a file that contains only this destination.").strip()
        else:
            names = sorted(set(destinations) - {""})
            if destinations.eq("").any():
                st.caption(f"{destinations.eq('').sum()} rows have no destination and are excluded.")
            destination = st.selectbox("Destination", names, index=0 if len(names) == 1 else None)
            sales = sales.loc[destinations.eq(destination)]

with directory_column, st.container(border=True, key="directory_panel"):
    st.markdown("### Hotel directory")
    st.caption("Check the Virgin Atlantic Holidays website.")
    website_names, page_checked = website_panel(destination, demo)

with supplier_card:
    suppliers = active_suppliers(destination, mapping, direct, demo) if destination and mapping is not None else None

with st.container(key="results_panel"):
    if destination and page_checked:
        show_report(sales, hotel, sold, destination, website_names, suppliers, direct)
    else:
        st.markdown("### Results")
        if not destination:
            st.info("Load your sales workbook and choose a destination to begin.")
        else:
            st.info("Check the full hotel directory and confirm it to see results.")
