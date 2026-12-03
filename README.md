# Hotel Health Checker

Review which hotels in the sales workbook are overdue, match supplier status from Salus by H code, and explore destination results on a world map.

## Run locally

Use Python 3.12. Run from the repository root.

### Windows (PowerShell)

```powershell
py -3.12 -m venv "$env:USERPROFILE\hhc-venv"
& "$env:USERPROFILE\hhc-venv\Scripts\python.exe" -m pip install -r requirements.txt
& "$env:USERPROFILE\hhc-venv\Scripts\python.exe" -m streamlit run app.py --server.address 127.0.0.1 --browser.gatherUsageStats false
```

### macOS or Linux

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m streamlit run app.py --server.address 127.0.0.1 --browser.gatherUsageStats false
```

## Check a destination

1. Start with the sales workbook. In **Upload files**, upload an Excel or CSV file. In **SharePoint**, enter the workbook URL and approved Entra app details under **Source settings**, then choose **Connect and load SharePoint**. The sales overview is available before loading Salus. Adjust **Overdue after (days)** to change the 90-day threshold.
2. Load the Salus list from SharePoint using the same connection, or upload a Salus export. Map the **H code** column in both sources. The checker matches codes with case and surrounding spaces ignored and keeps leading zeros in text codes. Use text cells for codes with leading zeros in Excel. If there are multiple sales rows for a code, the checker uses the latest last-sold date. Sales rows without a code remain visible for review.
3. Confirm which Salus values mean on sale and off sale. A hotel is on sale if any matched supplier is explicitly on sale. It is off sale only when all matched rows are explicitly off sale. A unique Salus destination takes precedence over the workbook destination. The checker reads the list behind the supplied SharePoint view.
4. Click a marker to zoom into the destination and open its review tab. Use **Reset world view** to zoom out. Marker tooltips and the destination review show overdue and recently sold counts. Expand **Overdue and recently sold hotels** for the names and last-sold dates. Every destination has a tab, including those without a map marker.
5. Select a destination and choose **Scan hotel listings**. The app reads the Virgin Atlantic Holidays directory page and matches listings by hotel name. Use a destination slug or paste the official destination URL from your browser. If the automated request is redirected to a landing page, the app opens a browser window on your computer. Complete any region or cookie prompt there and return to the destination page before the scan times out. A match means the property was listed on that directory page. The scan does not establish bookability. Incomplete scans leave unmatched hotels unconfirmed. Filter the table and download all hotels or the selected destination as CSV.

**Upload files** remains available for a workbook and supplier export. With either mode, web scanning runs from your computer. If the page loads hotel cards with JavaScript, the app tries installed Microsoft Edge, Google Chrome or Chromium. The public site must be reachable from the machine running the app.

After a scan, **Hotel cards** use photos supplied by the directory, including images that load as the page scrolls. When a photo is missing and the listing has a hotel page link, the app checks that page for a photo as you review the cards.

**Possible match · review** suggests up to three similar directory names from the same destination. The percentage reflects name similarity, using distinctive words and spelling. Exact, unambiguous names are marked **Listed online**. Suggested matches leave the listing unconfirmed. **Open directory** links to the scanned page, and **Open hotel** appears when the scan finds an individual link for the best match. Scores, alternatives and links are included in the CSV.

To remember a match, open **Review website name** on a hotel card, select the name shown in the current scan, and choose **Confirm name**. Confirmations use the destination and H code and stay on this computer across restarts. The app still checks whether the confirmed name appears in a later scan before marking it **Listed online**. To correct a confirmation, choose another scanned name or select **Forget confirmed name**. Confirmations in **Sample data** last only for that session.

## Microsoft 365 setup for live SharePoint reads

A Microsoft 365 administrator needs to approve a single-tenant Entra app registration for this checker. In the registration, add **Mobile and desktop applications** with the redirect URI `http://localhost`. Add the **SharePoint** API delegated permission **AllSites.Read** and grant consent under your organisation's policy. This uses the signed-in user's existing SharePoint access. The app doesn't need a client secret. Give the checker the **Directory (tenant) ID** and **Application (client) ID** from the registration overview.

To prefill these values, create an ignored `sources.local.toml` file beside `app.py` with string keys `sales_workbook`, `supplier_list`, `tenant_id` and `client_id`. Locally run the app on the same computer where you will sign in. The connection is read-only and the downloaded data stays in the current Streamlit session. Use **Connect and load SharePoint** again to refresh both sources.

## Banner photos

Open **Banner photos**, choose a coastal, city or resort and spa photo from your computer, and select **Apply banner photos**. The coastal photo is used for the dashboard hero, the city photo for the world map and USA destinations, and the spa photo for the overview hotel review banner. Destination tabs use a suitable available photo. Uploads stay on this computer and load again when you reopen the app.

## Try the sample files

Choose **Sample data** to explore example hotels across five destinations. Select **USA** to see the Outrigger name suggestion. Sample sale dates, H codes and supplier statuses are fictional. The map works locally using the World Atlas 2.0.2 country outlines, derived from Natural Earth and bundled with its licence in `assets/`.
