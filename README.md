# Hotel Health Checker

Compare the sold-hotels workbook with a Virgin Atlantic Holidays destination page. Use the SharePoint supplier list to map destinations and check supplier status for hotels missing online.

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

1. Select **SharePoint**, enter the sales workbook and supplier view URLs and Entra app details under **Source settings**, then choose **Connect and load SharePoint**. Sign in with the work account that has permission to read both sources. Check the column mappings and choose a destination. The checker uses the supplier list's destination when the hotel maps to one unique destination. For other hotels it uses the workbook's destination column, if present.
2. The dashboard builds the hotel directory URL from your destination using `https://www.virginatlantic.com/holidays/destinations/<destination>-hotels`. Edit the URL slug if the site uses a different one. Open the page, load all hotels, paste the names one per line, and confirm you checked the full list.
3. Confirm which supplier status values mean on sale. The checker reads the list behind the supplied SharePoint view and applies the destination and status filters you choose in the dashboard.
4. Filter results by website matches, supplier matches or rows needing review. The CSV download contains the full report for the chosen destination.

**Upload files** remains available for a workbook and supplier export. With either mode, the public website check uses hotel names pasted from the destination page.

## Microsoft 365 setup for live SharePoint reads

A Microsoft 365 administrator needs to approve a single-tenant Entra app registration for this checker. In the registration, add **Mobile and desktop applications** with the redirect URI `http://localhost`. Add the **SharePoint** API delegated permission **AllSites.Read** and grant consent under your organisation's policy. This uses the signed-in user's existing SharePoint access. The app doesn't need a client secret. Give the checker the **Directory (tenant) ID** and **Application (client) ID** from the registration overview.

To prefill these values, create an ignored `sources.local.toml` file beside `app.py` with string keys `sales_workbook`, `supplier_list`, `tenant_id` and `client_id`. Locally run the app on the same computer where you will sign in. The connection is read-only and the downloaded data stays in the current Streamlit session. Use **Connect and load SharePoint** again to refresh both sources.

## Try the sample files

Choose **Sample data** in the dashboard for a Barbados example. It shows one website match, one on-sale supplier match, and one hotel without an on-sale match in the export. The fictional input files are also in `samples/`.
