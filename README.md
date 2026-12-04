# Hotel Health Checker

Review which hotels in the sales workbook are overdue, match supplier status from Salus by H code, and explore destination results on a world map.

## Standalone HTML edition

### Background scans on Windows

Download the full repository ZIP and extract it. Double-click **Open Hotel Health Checker.cmd**. The launcher opens the HTML dashboard in your browser using the existing Python 3.12 environment, or sets it up on first use. Keep the launcher window open while you use the dashboard.

Select a destination and click **Load VAH hotel listings**. The dashboard scans the official page in the background and adds the results automatically. If you already have a copy from **Save HTML with data**, use **Refresh data → Restore a saved HTML copy** once to bring your files and results into the browser used by the launcher.

### Use your regular browser for background scans

If the directory opens in Edge or Chrome and the background scan shows **System unavailable**, load the included browser extension once in the same browser profile where the directory works.

1. In Edge open `edge://extensions`. In Chrome open `chrome://extensions`.
2. Turn on **Developer mode**, choose **Load unpacked**, and select the `browser-extension` folder inside the extracted ZIP.
3. Refresh the dashboard at `http://127.0.0.1:8765`, then select a destination and click **Load VAH hotel listings**. The extension opens a background tab, reads the listings and closes the tab after the scan.

### Open the HTML directly

Download [hotel-health-checker.html](hotel-health-checker.html) using **Download raw file** on GitHub, then open it in Edge or Chrome. The file includes its own map and Excel reader and opens without Python. Use **Refresh data** for XLSX or CSV uploads and sample data.

Select a destination and click **Load VAH hotel listings**. The official directory opens in a new tab, and the dashboard imports the listings when the browser permits the request. If it cannot read the page directly, the import dialog offers a **Capture hotel listings** bookmark. Add the bookmark once, select it while viewing the official destination page, and import the JSON file it saves. The dialog also accepts an HTML page saved from the browser.

### Capture listings from Windows

Download the full repository ZIP and extract it. Double-click **Capture VAH listings.cmd** and enter a destination such as `USA` or paste the official VAH directory URL. You can separate multiple destinations with commas. The helper uses Python 3.12 and the app’s usual `hhc-venv` environment. If a browser window opens, complete any region or cookie prompt there. The helper reads the listing page and writes a JSON file to your **Downloads** folder.

In the HTML dashboard, select the same destination, open **Refresh data → Import VAH listings**, choose the JSON file, and click **Import listings**. Select **Save HTML with data** to keep those results in an updated copy.

Choose **Save HTML with data** after loading your files to download a self-contained copy with the current sales and Salus data, branding, imported website listings and confirmed names. Open that copy to work from the embedded data. To update it, use **Refresh data** and save a new HTML copy. Anyone with the saved copy can view the data it contains.

The original HTML edition also keeps changes in the browser that opened it when browser storage is available. Use the hosted Streamlit app for shared updates, live SharePoint sign-in or scans run from the server.

To rebuild after changing the HTML edition, run `python standalone/build.py` from the repository. The build fetches and verifies its pinned ExcelJS bundle. The generated HTML opens independently of those build files.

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

1. The dashboard opens with the saved sales workbook. Choose **Refresh data** to access data sources. In **Upload files**, choose an Excel or CSV file and select **Save shared file**. On a local installation, **SharePoint** also lets you use **Connect to SharePoint** with your workbook URL and approved Entra app details. Select **Done** to hide the controls. Adjust **Overdue after (days)** to change the 90-day threshold.
2. Load the Salus list from SharePoint using the same connection, or upload a Salus export. Map the **H code** column in both sources. The checker matches codes with case and surrounding spaces ignored and keeps leading zeros in text codes. Use text cells for codes with leading zeros in Excel. If there are multiple sales rows for a code, the checker uses the latest last-sold date. Sales rows without a code remain visible for review.
3. Confirm which Salus values mean on sale and off sale. A hotel is on sale if any matched supplier is explicitly on sale. It is off sale only when all matched rows are explicitly off sale. A unique Salus destination takes precedence over the workbook destination. The checker reads the list behind the supplied SharePoint view.
4. Click a marker to zoom into the destination and open its review tab. Use **Reset world view** to zoom out. Marker tooltips and the destination review show overdue and recently sold counts. Expand **Overdue and recently sold hotels** for the names and last-sold dates. Every destination has a tab, including those without a map marker.
5. Select a destination and choose **Scan hotel listings**. The app reads the Virgin Atlantic Holidays directory page and matches listings by hotel name. Use a destination slug or paste the official destination URL from your browser. If the automated request is redirected to a landing page, the app opens a browser window on your computer. Complete any region or cookie prompt there and return to the destination page before the scan times out. A match means the property was listed on that directory page. The scan does not establish bookability. Incomplete scans leave unmatched hotels unconfirmed. Filter the table and download all hotels or the selected destination as CSV.

**Upload files** remains available for a workbook and supplier export. With either mode, web scanning runs from your computer. If the page loads hotel cards with JavaScript, the app tries installed Microsoft Edge, Google Chrome or Chromium. The public site must be reachable from the machine running the app.

After a scan, **Hotel cards** use photos supplied by the directory, including images that load as the page scrolls. When a photo is missing and the listing has a hotel page link, the app checks that page for a photo as you review the cards.

**Possible match · review** suggests up to three similar directory names from the same destination. The percentage reflects name similarity, using distinctive words and spelling. Exact, unambiguous names are marked **Listed online**. Suggested matches leave the listing unconfirmed. **Open directory** links to the scanned page, and **Open hotel** appears when the scan finds an individual link for the best match. Scores, alternatives and links are included in the CSV.

To remember a match, open **Review website name** on a hotel card, select the name shown in the current scan, and choose **Confirm name**. Confirmations use the destination and H code and stay in the app’s data directory across restarts. The app still checks whether the confirmed name appears in a later scan before marking it **Listed online**. To correct a confirmation, choose another scanned name or select **Forget confirmed name**. Confirmations in **Sample data** last only for that session.

## Shared files

The uploaded sales workbook and Salus file are saved independently. They stay available to everyone on the same app until someone selects **Replace shared file** for that source. **Refresh data** reloads saved files and opens the replacement controls. Files read through a live SharePoint connection stay in the signed-in session.

For a hosted deployment, set `HOTEL_HEALTH_CHECKER_DATA_DIR` to a writable persistent storage directory shared by the app instances serving the site. The directory holds uploaded sales and Salus files, branding assets and name confirmations. Without that variable, the app uses `%LOCALAPPDATA%/HotelHealthChecker` on Windows or `~/.hotel-health-checker` elsewhere. Separate local installations have separate files.

## Host on an existing internal server

Ask IT whether a company-managed VM or internal app host is already available. This can avoid buying a new hosting subscription. Give IT the `hotel-health-checker-app` branch and ask for an HTTPS URL restricted to the team's Microsoft Entra group.

1. Use Python 3.12 and install `requirements.txt`. Set `HOTEL_HEALTH_CHECKER_HOSTED=1` and point `HOTEL_HEALTH_CHECKER_DATA_DIR` at a persistent directory writable by the app's service account.
2. Run Streamlit as a managed service. If the reverse proxy runs on the same machine, use `python -m streamlit run app.py --server.address 127.0.0.1 --server.port 8501 --server.headless true --browser.gatherUsageStats false`. The HTTPS reverse proxy should authenticate each user and forward WebSocket connections. Keep the Streamlit port behind the proxy.
3. Test the link with a team account and an account outside the allowed group. Upload a test workbook, restart the service and confirm the same workbook opens for a second team account.

Hosted mode uses shared uploads and hides the desktop SharePoint sign-in. Website scans run from the server. The server needs access to the public directory and any headless browser it uses. A directory that requires a region prompt in a visible browser may remain unchecked.

## Microsoft 365 setup for live SharePoint reads

A Microsoft 365 administrator needs to approve a single-tenant Entra app registration for this checker. In the registration, add **Mobile and desktop applications** with the redirect URI `http://localhost`. Add the **SharePoint** API delegated permission **AllSites.Read** and grant consent under your organisation's policy. This uses the signed-in user's existing SharePoint access. The app doesn't need a client secret. Give the checker the **Directory (tenant) ID** and **Application (client) ID** from the registration overview.

To prefill these values, create an ignored `sources.local.toml` file beside `app.py` with string keys `sales_workbook`, `supplier_list`, `tenant_id` and `client_id`. Locally run the app on the same computer where you will sign in. The connection is read-only and the downloaded data stays in the current Streamlit session. Use **Connect and load SharePoint** again to refresh both sources.

## Header branding

Select **Edit branding** below the banner to upload a hero image, a Virgin Atlantic Holidays logo, or both. The logo replaces the brand text in the upper left. Images are shared across the app’s users and take precedence over bundled files. You can supply bundled assets as `assets/banners/header.jpg` and `assets/virgin-atlantic-holidays-logo.png`.

The dashboard uses Century Gothic when it is installed in a viewer’s browser environment. To use it for the whole site, upload approved regular and bold font files through **Edit branding**. The app accepts WOFF2, WOFF, TTF and OTF files up to 5 MB and keeps them in the app’s shared data directory.

## Try the sample files

Choose **Sample data** to explore example hotels across five destinations. Select **USA** to see the Outrigger name suggestion. Sample sale dates, H codes and supplier statuses are fictional. The map works locally using the World Atlas 2.0.2 country outlines, derived from Natural Earth and bundled with its licence in `assets/`.
