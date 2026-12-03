import json
from pathlib import Path

import altair as alt
import pandas as pd

from checker import CHECK_DATE, MISSING_DATE, OVERDUE, RECENT, UNASSIGNED, name_key


# Reference points for common destinations. Unknown labels remain available in the table.
PLACES = {
    "usa": (-99, 39), "united states": (-99, 39), "united states of america": (-99, 39),
    "florida": (-81.5, 27.8), "orlando": (-81.38, 28.54), "miami": (-80.19, 25.76),
    "new york": (-74, 40.7), "new york city": (-74, 40.7), "boston": (-71.06, 42.36),
    "washington dc": (-77.04, 38.91), "atlanta": (-84.39, 33.75), "chicago": (-87.63, 41.88),
    "las vegas": (-115.14, 36.17), "nevada": (-116.42, 39.25), "california": (-119.4, 36.78),
    "los angeles": (-118.24, 34.05), "san francisco": (-122.42, 37.77),
    "hawaii": (-155.84, 20.83), "seattle": (-122.33, 47.61), "canada": (-106.35, 56.13),
    "toronto": (-79.38, 43.65), "vancouver": (-123.12, 49.28),
    "caribbean": (-69, 17), "barbados": (-59.54, 13.19), "jamaica": (-77.3, 18.1),
    "antigua": (-61.8, 17.1), "antigua and barbuda": (-61.8, 17.1),
    "st lucia": (-60.97, 13.9), "saint lucia": (-60.97, 13.9),
    "grenada": (-61.68, 12.1), "tobago": (-60.67, 11.25), "trinidad and tobago": (-61.22, 10.69),
    "bahamas": (-77.4, 25.1), "the bahamas": (-77.4, 25.1), "dominican republic": (-70.16, 18.73),
    "turks and caicos": (-71.8, 21.7), "cayman islands": (-81.24, 19.32),
    "mexico": (-102, 23.6), "cancun": (-86.85, 21.16), "riviera maya": (-87.08, 20.63),
    "costa rica": (-84.1, 9.75), "brazil": (-52, -10), "rio de janeiro": (-43.17, -22.91),
    "uk": (-2.5, 54), "united kingdom": (-2.5, 54), "london": (-0.13, 51.51),
    "france": (2.2, 46.6), "spain": (-3.7, 40.4), "italy": (12.6, 42.8), "greece": (23.7, 38),
    "south africa": (25, -29), "cape town": (18.42, -33.92), "johannesburg": (28.05, -26.2),
    "kenya": (38, 1), "egypt": (30.8, 27.2), "mauritius": (57.55, -20.25),
    "seychelles": (55.45, -4.62), "maldives": (73.5, 3.2), "sri lanka": (80.77, 7.87),
    "dubai": (55.27, 25.2), "abu dhabi": (54.38, 24.45), "uae": (54.5, 24),
    "united arab emirates": (54.5, 24), "middle east": (43, 28), "indian ocean": (72, -11),
    "india": (78.96, 20.59), "goa": (74.12, 15.3), "mumbai": (72.88, 19.08),
    "delhi": (77.21, 28.61), "thailand": (101, 15), "bangkok": (100.5, 13.76),
    "phuket": (98.39, 7.88), "singapore": (103.82, 1.35), "vietnam": (108, 15),
    "bali": (115.19, -8.41), "indonesia": (118, -3), "hong kong": (114.17, 22.32),
    "china": (104.2, 35.86), "japan": (138.25, 36.2), "australia": (134, -25),
}


def destination_summary(report):
    recency = report["Sales recency"]
    totals = report.assign(
        overdue=recency.eq(OVERDUE), recent=recency.eq(RECENT), date_review=recency.isin([CHECK_DATE, MISSING_DATE]),
    ).groupby("Destination", as_index=False).agg(
        Hotels=("Hotel", "size"), Overdue=("overdue", "sum"),
        Recently_sold=("recent", "sum"), Dates_to_review=("date_review", "sum"),
    )
    return totals.sort_values(["Overdue", "Hotels", "Destination"], ascending=[False, False, True])


def world_chart(totals, *, height=370, focus=None):
    world = json.loads((Path(__file__).resolve().parent / "assets" / "world-countries.topojson").read_text(encoding="utf-8"))
    terrain = alt.Chart(
        alt.InlineData(values=world, format=alt.TopoDataFormat(type="topojson", feature="countries"))
    ).mark_geoshape(fill="#e8e0e8", stroke="#fffafc", strokeWidth=0.45, clip=True)

    points = []
    excluded = []
    for row in totals.to_dict("records"):
        destination = row["Destination"]
        coordinates = PLACES.get(name_key(destination))
        if coordinates is None:
            if destination != UNASSIGNED:
                excluded.append(destination)
            continue
        longitude, latitude = coordinates
        points.append({
            **row, "Longitude": longitude, "Latitude": latitude,
            "Sales": "Overdue hotels" if row["Overdue"] else "No overdue hotels",
            "Active": destination == focus,
        })
    selection = alt.selection_point(name="destination_map", fields=["Destination"], on="click", toggle=False)
    chart = terrain
    if points:
        bubbles = alt.Chart(pd.DataFrame(points)).mark_circle(opacity=0.88, stroke="white", clip=True, cursor="pointer").encode(
            longitude="Longitude:Q", latitude="Latitude:Q",
            size=alt.Size("Hotels:Q", scale=alt.Scale(range=[120, 820]), legend=None),
            strokeWidth=alt.condition("datum.Active", alt.value(3.4), alt.value(1.6)),
            color=alt.Color("Sales:N", scale=alt.Scale(
                domain=["Overdue hotels", "No overdue hotels"], range=["#bf003d", "#663777"],
            ), legend=alt.Legend(title=None, orient="bottom-left")),
            tooltip=["Destination:N", "Hotels:Q", "Overdue:Q",
                     alt.Tooltip("Recently_sold:Q", title="Recently sold"),
                     alt.Tooltip("Dates_to_review:Q", title="Dates to review")],
        ).add_params(selection)
        chart = terrain + bubbles
    coordinates = PLACES.get(name_key(focus)) if focus else None
    if coordinates:
        longitude, latitude = coordinates
        chart = chart.project(type="mercator", rotate=[-longitude, 0, 0], center=[0, latitude], scale=680)
    else:
        chart = chart.project(type="equalEarth")
    return chart.properties(height=height).configure_view(stroke=None), excluded, bool(points)
