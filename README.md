# Hotel Health Checker

Compare the sold-hotels file with a Virgin Atlantic Holidays destination page. For hotels without a website match, optionally check an export of the SharePoint supplier list.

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

1. In **Source settings**, paste the workbook and supplier view URLs to open them in a signed-in browser. Download the sales workbook, upload it under **Sold hotels**, and choose a destination. Check the column mapping if necessary.
2. The dashboard builds the hotel directory URL from your destination using `https://www.virginatlantic.com/holidays/destinations/<destination>-hotels`. Edit the URL slug if the site uses a different one. Open the page, load all hotels, paste the names one per line, and confirm you checked the full list.
3. To check supplier availability, upload a CSV or `.xlsx` export of the SharePoint list. Confirm the column mapping and choose the statuses that mean on sale. If the export lacks a destination column, confirm it covers only the chosen destination.
4. Filter results by website matches, supplier matches or rows needing review. The CSV download contains the full report for the chosen destination.

The dashboard opens each source in your browser. It compares the files and hotel names you supply locally. To prefill the SharePoint links across local sessions, create an ignored `sources.local.toml` file beside `app.py` with `sales_workbook` and `supplier_list` HTTPS URL strings.

## Try the sample files

Choose **Sample data** in the dashboard for a Barbados example. It shows one website match, one on-sale supplier match, and one hotel without an on-sale match in the export. The fictional input files are also in `samples/`.
