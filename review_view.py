from concurrent.futures import ThreadPoolExecutor
from html import escape
import sqlite3

import pandas as pd
import streamlit as st

from banner_photos import banner_html
from checker import CHECK_DATE, MISSING_DATE, OFF_SALE, ONLINE, ON_SALE, OVERDUE, POSSIBLE_MATCH, RECENT, UNASSIGNED, code_key, name_key
from holiday_directory import hotel_page_image
from review_store import save_confirmation


def spreadsheet_safe(value):
    text = "" if pd.isna(value) else str(value)
    if text.lstrip().startswith(("=", "+", "-", "@")) or text.startswith(("\t", "\r", "\n")):
        return "'" + text
    return text


def update_name(database, confirmations, destination, h_code, name):
    try:
        if database is None:
            key = (name_key(destination), code_key(h_code))
            if name:
                confirmations[key] = name
            else:
                confirmations.pop(key, None)
        else:
            save_confirmation(database, destination, h_code, name)
    except (OSError, ValueError, sqlite3.Error):
        st.error("Could not save the website name on this computer.")
        return
    st.toast("Website name confirmed." if name else "Website name confirmation removed.")
    st.rerun()


def review_name(hotel, check, confirmations, database, key):
    h_code, destination = hotel["H code"], hotel["Destination"]
    confirmed = hotel["Confirmed website name"]
    if not h_code or destination == UNASSIGNED or (not confirmed and (check is None or not check.names)):
        return
    with st.expander("Review website name"):
        if check is not None and check.names:
            preferred = hotel["Website match"]
            names = sorted(set(check.names), key=lambda name: (name.casefold(), name))
            selected = st.selectbox(
                "Name on the scanned website", names,
                index=names.index(preferred) if preferred in names else None, key=f"listing_{key}",
            )
            if st.button("Confirm name", key=f"confirm_{key}", disabled=selected is None or selected == confirmed):
                update_name(database, confirmations, destination, h_code, selected)
        if confirmed and st.button("Forget confirmed name", key=f"forget_{key}"):
            update_name(database, confirmations, destination, h_code, None)


def hotel_card(hotel, check, confirmations, database, key):
    photo = hotel["Hotel image"]
    if isinstance(photo, str) and photo:
        hint = "Photo of suggested listing" if hotel["Website listing"] == POSSIBLE_MATCH else "Hotel photo"
        st.html(f'<img class="hotel-photo" src="{escape(photo, quote=True)}" alt="{hint} · {escape(hotel["Website match"], quote=True)}" loading="lazy" referrerpolicy="no-referrer">')
        if hotel["Website listing"] == POSSIBLE_MATCH:
            st.caption(hint)
    else:
        message = "Scan the website for a photo" if check is None else "Photo unavailable"
        st.html(f'<div class="hotel-photo-empty">{message}</div>')
    st.subheader(hotel["Hotel"] or "Unnamed hotel")
    if hotel["H code"]:
        st.caption(f'H code {hotel["H code"]}')
    elif check is not None and check.names:
        st.caption("Add this hotel’s H code to save a name confirmation.")

    status_fields = (
        ("Sales", hotel["Sales recency"], {OVERDUE: "red", RECENT: "green"}),
        ("Salus", hotel["Salus status"], {OFF_SALE: "red", ON_SALE: "green"}),
        ("Website", hotel["Website listing"], {ONLINE: "green", POSSIBLE_MATCH: "amber"}),
    )
    badges = [
        f'<div class="hotel-status"><span>{label}</span><span class="status-{colours.get(status, "muted")}">{escape(status)}</span></div>'
        for label, status, colours in status_fields
    ]
    st.html('<div class="hotel-statuses">' + "".join(badges) + "</div>")
    if hotel["Last sold"]:
        st.caption(f'Last sold {hotel["Last sold"]}')
    if hotel["Website match"]:
        label = "Confirmed website name" if hotel["Confirmed website name"] else "Website name"
        st.html(f'<div class="hotel-website-name"><span>{label}</span>{escape(hotel["Website match"])}</div>')
        if pd.notna(hotel["Name similarity %"]) and hotel["Website listing"] == POSSIBLE_MATCH:
            st.caption(f'{hotel["Name similarity %"]}% name similarity')
    if hotel["Hotel page"]:
        st.link_button("Open hotel ↗", hotel["Hotel page"])
    review_name(hotel, check, confirmations, database, key)


def add_card_photos(items, destination):
    cache = st.session_state.setdefault("photo_lookups", {}).setdefault(destination, {})
    candidates = items.loc[items["Hotel image"].isna(), "Hotel page"].dropna().unique()
    pending = [link for link in candidates if link not in cache]
    if pending:
        with st.spinner("Looking on the hotel pages for missing photos…"), ThreadPoolExecutor(max_workers=4) as workers:
            cache.update(zip(pending, workers.map(hotel_page_image, pending)))
    return items.assign(**{"Hotel image": items["Hotel image"].fillna(items["Hotel page"].map(cache))})


def show_sales_breakdown(scope):
    with st.expander("Overdue and recently sold hotels"):
        recency = scope["Sales recency"]
        for column, status, ascending in zip(st.columns(2), (OVERDUE, RECENT), (False, True)):
            with column:
                subset = scope.loc[recency.eq(status), ["Hotel", "Last sold", "Days since sold", "Salus status"]]
                st.markdown(f"**{status} · {len(subset):,}**")
                if not subset.empty:
                    st.dataframe(subset.sort_values("Days since sold", ascending=ascending), hide_index=True, width="stretch", height=210)
                else:
                    st.caption("No hotels in this group.")


def show_report(report, destination, check, confirmations, database, banner_photo=None):
    overview = destination == "All destinations"
    scope = report if overview else report.loc[report["Destination"].eq(destination)]
    scope = scope.sort_values("Days since sold", ascending=False, na_position="last", kind="stable")
    left, right = st.columns([3, 1], vertical_alignment="center")
    title = "All sold hotels" if overview else f"{destination} hotels"
    if banner_photo:
        left.html(banner_html(title, banner_photo, surface="review-banner", heading="h3"))
    else:
        left.subheader(title)
    right.download_button(
        "Download CSV", scope.drop(columns="Hotel image").map(spreadsheet_safe).to_csv(index=False).encode("utf-8-sig"),
        "hotel-health-results.csv", "text/csv", width="stretch", key=f"export_{destination}",
    )
    if not overview:
        for column, label, value in zip(
            st.columns(5), ("Hotels", "Overdue", "Recently sold", "On sale in Salus", "Listed online"),
            (len(scope), scope["Sales recency"].eq(OVERDUE).sum(),
             scope["Sales recency"].eq(RECENT).sum(),
             scope["Salus status"].eq(ON_SALE).sum(), scope["Website listing"].eq(ONLINE).sum()),
        ):
            column.metric(label, value, border=True)
        show_sales_breakdown(scope)
    with st.container(key="review_filters"):
        filter_left, filter_middle, filter_right = st.columns(3)
        sales_filter = filter_left.selectbox(
            "Sales recency", ["Any recency", OVERDUE, RECENT, MISSING_DATE, CHECK_DATE], key=f"recency_{destination}",
        )
        status_filter = filter_middle.selectbox(
            "Salus status", ["Any status", *sorted(set(scope["Salus status"]))], key=f"salus_{destination}",
        )
        website_filter = filter_right.selectbox(
            "Website listing", ["Any listing", *sorted(set(scope["Website listing"]))], key=f"website_{destination}",
        )
    view = scope
    for column, value, any_value in (
        ("Sales recency", sales_filter, "Any recency"),
        ("Salus status", status_filter, "Any status"),
        ("Website listing", website_filter, "Any listing"),
    ):
        if value != any_value:
            view = view.loc[view[column].eq(value)]

    st.caption(f"{len(view):,} of {len(scope):,} hotels shown.")
    if view.empty:
        st.info("No hotels match these filters.")
        return
    layout = "Table" if overview else st.segmented_control(
        "Review layout", ["Hotel cards", "Table"], default="Hotel cards", key=f"layout_{destination}", label_visibility="collapsed",
    )
    if layout == "Table":
        st.dataframe(view, hide_index=True, width="stretch",
            column_order=["H code", "Hotel", "Destination", "Last sold", "Days since sold", "Sales recency",
                          "Salus status", "Website listing", "Name similarity %", "Website match", "Confirmed website name",
                          "Hotel page", "Directory page", "Other possible listings", "On-sale suppliers",
                          "Salus source statuses", "Data notes"],
            column_config={
                "Name similarity %": st.column_config.NumberColumn("Name similarity", format="%d%%"),
                "Hotel page": st.column_config.LinkColumn(display_text="Open hotel ↗"),
                "Directory page": st.column_config.LinkColumn(display_text="Open directory ↗"),
            },
        )
        return
    page_size = 12
    pages = (len(view) + page_size - 1) // page_size
    filter_key = f"{destination}_{sales_filter}_{status_filter}_{website_filter}"
    page = st.number_input("Page", min_value=1, max_value=pages, step=1, key=f"page_{filter_key}") if pages > 1 else 1
    items = view.iloc[(page - 1) * page_size:page * page_size]
    if check is not None and database is not None:
        items = add_card_photos(items, destination)
    with st.container(key="hotel_cards"):
        for position, (index, hotel) in enumerate(items.iterrows()):
            if position % 3 == 0:
                columns = st.columns(3, gap="medium")
            with columns[position % 3], st.container(border=True, key=f"hotel_card_{index}"):
                hotel_card(hotel, check, confirmations, database, f"{destination}_{index}")
