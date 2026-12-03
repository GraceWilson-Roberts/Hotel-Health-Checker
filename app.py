from datetime import date
from zipfile import BadZipFile

import pandas as pd
import streamlit as st

from checker import compare_hotels, name_key


def read_upload(upload, label):
    try:
        if upload.name.lower().endswith(".csv"):
            return pd.read_csv(upload, dtype=str, keep_default_na=False)
        with pd.ExcelFile(upload, engine="openpyxl") as workbook:
            sheet = st.selectbox(f"{label} sheet", workbook.sheet_names)
            return workbook.parse(sheet, dtype=object, keep_default_na=False)
    except (ValueError, OSError, BadZipFile) as error:
        st.error(f"Could not read {label.lower()}. {error}")
        st.stop()


def choose_column(table, label, names, optional=False):
    columns = table.columns.tolist()
    index = next((i for i, column in enumerate(columns) if name_key(column) in names), None)
    if optional:
        columns = [None, *columns]
        index = 0 if index is None else index + 1
    return st.selectbox(label, columns, index=index, format_func=lambda value: value or "None")


def date_text(value):
    if isinstance(value, date):
        return value.strftime("%Y-%m-%d")
    return str(value)


def spreadsheet_safe(value):
    text = str(value)
    if text.lstrip().startswith(("=", "+", "-", "@")) or text.startswith(("\t", "\r", "\n")):
        return "'" + text
    return text


st.set_page_config(page_title="Hotel Health Checker", layout="wide")
st.title("Hotel Health Checker")
st.write("Check sold hotels against one Virgin Atlantic Holidays destination page at a time.")

sales_file = st.file_uploader("Sold hotels", type=["csv", "xlsx"])
if sales_file is None:
    st.stop()
sales = read_upload(sales_file, "Sold hotels")
if sales.empty:
    st.info("The selected file or sheet has no hotel rows.")
    st.stop()

hotel_column = choose_column(sales, "Hotel name column", {"hotel", "hotel name", "property name"})
destination_column = choose_column(sales, "Destination column", {"destination", "resort", "location"}, optional=True)
sold_column = choose_column(sales, "Last sold date column", {"last sold", "last sold date", "last sale date"})
if hotel_column is None or sold_column is None:
    st.stop()
selected_columns = [hotel_column, sold_column]
if destination_column is not None:
    selected_columns.append(destination_column)
if len(set(selected_columns)) != len(selected_columns):
    st.error("Choose a different column for each field.")
    st.stop()

if destination_column is None:
    destination = st.text_input("Destination in this file", help="Use a sold-hotels file that contains only this destination.").strip()
else:
    destinations = sales[destination_column].astype(str).str.strip()
    if destinations.eq("").any():
        st.caption(f"{destinations.eq('').sum()} sales rows have a blank destination and are excluded.")
    destination = st.selectbox("Destination", sorted(set(destinations) - {""}), index=None)
    sales = sales.loc[destinations.eq(destination)]
if not destination:
    st.stop()

st.subheader(f"Destination page hotels in {destination}")
web_text = st.text_area("Paste the hotel names as shown on the page, one per line", key=f"website_{destination}")
web_names = [line.strip() for line in web_text.splitlines() if name_key(line)]
if not web_names and not st.checkbox("I checked the destination page and it showed no hotels", key=f"empty_website_{destination}"):
    st.stop()

st.subheader("Supplier cross-reference")
supplier_file = st.file_uploader("SharePoint supplier export (optional)", type=["csv", "xlsx"])
supplier_rows = None
if supplier_file is not None:
    supplier_table = read_upload(supplier_file, "Supplier export")
    supplier_hotel = choose_column(supplier_table, "Supplier hotel column", {"hotel", "hotel name", "property name"})
    supplier_destination = choose_column(supplier_table, "Supplier destination column", {"destination", "resort", "location"}, optional=True)
    supplier_name = choose_column(supplier_table, "Supplier name column", {"supplier", "supplier name"}, optional=True)
    supplier_status = choose_column(supplier_table, "Supplier sale status column", {"status", "sale status", "on sale"}, optional=True)
    selected_columns = [column for column in [supplier_hotel, supplier_destination, supplier_name, supplier_status] if column is not None]
    scope_confirmed = supplier_destination is not None
    if not scope_confirmed:
        scope_confirmed = st.checkbox(f"This supplier export covers only {destination}", key=f"supplier_scope_{destination}")
    if supplier_hotel is None or len(set(selected_columns)) != len(selected_columns):
        st.info("Choose a hotel column and a different column for each additional supplier field.")
    elif scope_confirmed:
        status_options = []
        if supplier_status is not None:
            status_options = sorted(set(supplier_table[supplier_status].astype(str).str.strip()) - {""})
        if supplier_destination is not None:
            supplier_destinations = supplier_table[supplier_destination].map(name_key)
            in_destination = supplier_destinations.eq(name_key(destination))
            if not in_destination.any():
                st.info("The supplier export has no rows for this destination.")
            scope_confirmed = bool(in_destination.any())
            supplier_table = supplier_table.loc[in_destination]
        if supplier_status is None:
            status_confirmed = st.checkbox("All rows in scope are already filtered to on-sale hotels")
        else:
            statuses = supplier_table[supplier_status].astype(str).str.strip()
            on_sale = st.multiselect("Values that mean the hotel is on sale", status_options)
            status_confirmed = bool(on_sale)
            supplier_table = supplier_table.loc[statuses.isin(on_sale)]
        if status_confirmed and scope_confirmed:
            names = supplier_table[supplier_name].astype(str) if supplier_name is not None else [""] * len(supplier_table)
            supplier_rows = list(zip(supplier_table[supplier_hotel].astype(str), names))

sales_rows = list(zip(sales[hotel_column].astype(str), sales[sold_column].map(date_text)))
report = pd.DataFrame(compare_hotels(sales_rows, web_names, supplier_rows))
report.insert(0, "Destination", destination)
found = report["Website check"].eq("Found on destination page")
st.subheader("Results")
st.write(f"{len(report)} sales rows · {found.sum()} matched on the destination page · {(~found).sum()} to review")
st.caption("Page matching uses hotel names. Review aliases, alternate spellings, and any hotels the page only shows after loading more results.")
st.dataframe(report, hide_index=True, width="stretch")
st.download_button("Download results as CSV", report.map(spreadsheet_safe).to_csv(index=False).encode("utf-8-sig"), "hotel-health-results.csv", "text/csv")
