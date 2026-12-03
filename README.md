# Hotel Health Checker

Compare the sold-hotels file with a Virgin Atlantic Holidays destination page. For hotels without a website match, optionally check an export of the SharePoint supplier list.

## Run locally

Use Python 3.12. Run from the repository root.

### Windows (PowerShell)

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m streamlit run app.py --server.address 127.0.0.1 --browser.gatherUsageStats false
```

### macOS or Linux

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m streamlit run app.py --server.address 127.0.0.1 --browser.gatherUsageStats false
```

## Check a destination

1. Upload the sold-hotels CSV or Excel file (`.xlsx`). Select the hotel, destination, and last-sold date columns. Choose a destination, or enter its name if the file already contains just that destination.
2. Open the destination page. Load the full hotel list, then paste the displayed hotel names into the app, one per line.
3. To check supplier availability, upload a CSV or `.xlsx` export of the SharePoint list. Map the hotel and destination columns. If the export has no destination column, confirm it covers only the selected destination. Select the status values that mean a hotel is on sale, or confirm the export already contains only on-sale rows.
4. Review the results and download the CSV. A website match means the hotel appeared in the list you pasted. A supplier match reflects the contents of the export. Review duplicate names and naming differences before drawing conclusions about any unmatched hotel.

## Try the sample files

The `samples/` folder contains fictional data. Upload `sample-sales.csv`, choose Barbados, and paste the contents of `sample-website-hotels.txt`. Then upload `sample-suppliers.csv` and select `On sale` as the supplier status. The report shows one website match, one on-sale supplier match, and one hotel without an on-sale match in the export.
