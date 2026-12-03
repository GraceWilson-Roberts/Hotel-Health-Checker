from collections import Counter
import re
from urllib.parse import parse_qs, quote, unquote, urljoin, urlsplit
from uuid import UUID

import msal
import requests


class SharePointError(Exception):
    pass


def parse_link(url):
    try:
        parts = urlsplit(url)
        host = parts.hostname or ""
        if parts.scheme != "https" or not re.fullmatch(r"[a-z0-9-]+\.sharepoint\.com", host):
            raise ValueError
        if parts.username or parts.port is not None:
            raise ValueError
    except ValueError:
        raise SharePointError("Enter a valid HTTPS link to your organisation’s SharePoint site.") from None
    return f"https://{host}", unquote(parts.path), parse_qs(parts.query)


def workbook_source(url):
    origin, path, query = parse_link(url)
    site, separator, _ = re.sub(r"^/:x:/r", "", path).partition("/_layouts/")
    try:
        if not separator:
            raise ValueError
        file_id = str(UUID(query["sourcedoc"][0].strip("{}")))
    except (KeyError, ValueError):
        raise SharePointError("Use the workbook link containing a sourcedoc file ID.") from None
    return origin, quote(site, safe="/"), file_id


def list_source(url):
    origin, path, _ = parse_link(url)
    match = re.fullmatch(r"(.*?)(/Lists/[^/]+)(?:/.*)?", path, flags=re.IGNORECASE)
    if not match:
        raise SharePointError("Use the SharePoint list or list view link containing /Lists/.")
    site, list_path = match.groups()
    return origin, quote(site, safe="/"), site + list_path


class SharePointReader:
    """Read files and list items through the current user's delegated access."""

    def __init__(self, tenant_id, client_id):
        try:
            tenant = str(UUID(tenant_id.strip()))
            client = str(UUID(client_id.strip()))
        except ValueError:
            raise SharePointError("Enter the Directory (tenant) ID and Application (client) ID from Entra.") from None
        try:
            self.app = msal.PublicClientApplication(
                client, authority=f"https://login.microsoftonline.com/{tenant}", timeout=15,
            )
        except (ValueError, requests.RequestException):
            raise SharePointError("Could not reach Microsoft sign-in or validate the Entra app settings.") from None

    def _token(self, origin):
        scopes = [f"{origin}/AllSites.Read"]
        accounts = self.app.get_accounts()
        try:
            result = self.app.acquire_token_silent(scopes, account=accounts[0]) if accounts else None
            if not result or "access_token" not in result:
                result = self.app.acquire_token_interactive(
                    scopes=scopes, login_hint=accounts[0].get("username") if accounts else None, timeout=180,
                )
        except (OSError, ValueError, requests.RequestException):
            raise SharePointError("Microsoft sign-in did not complete. Check the Entra app registration and try again.") from None
        if not result or "access_token" not in result:
            code = (result or {}).get("error")
            detail = f" ({code})" if isinstance(code, str) and re.fullmatch(r"[a-z_]{1,60}", code) else ""
            raise SharePointError(f"Microsoft did not grant SharePoint read access{detail}.")
        return result["access_token"]

    def _get(self, origin, token, url, *, params=None, binary=False):
        # A paginated response must keep its bearer token on the original SharePoint host.
        target = urljoin(origin, url)
        if not target.startswith(origin + "/"):
            raise SharePointError("SharePoint returned a paging link outside the configured site host.")
        try:
            response = requests.get(
                target,
                headers={
                    "Authorization": f"Bearer {token}",
                    "Accept": "application/octet-stream" if binary else "application/json;odata=nometadata",
                },
                params=params, timeout=(10, 60), allow_redirects=False,
            )
        except requests.RequestException:
            raise SharePointError("Could not reach SharePoint from this computer.") from None
        if not response.ok or response.is_redirect:
            raise SharePointError(f"SharePoint returned HTTP {response.status_code}. Check your access and the source link.")
        if binary:
            return response.content
        try:
            return response.json()
        except requests.exceptions.JSONDecodeError:
            raise SharePointError("SharePoint returned an unreadable response.") from None

    def _pages(self, origin, token, endpoint, params):
        visited = set()
        while endpoint:
            if endpoint in visited:
                raise SharePointError("SharePoint repeated a paging link. The list could not be loaded completely.")
            visited.add(endpoint)
            data = self._get(origin, token, endpoint, params=params)
            if not isinstance(data, dict) or not isinstance(data.get("value"), list):
                raise SharePointError("SharePoint returned an unexpected list format.")
            yield from data["value"]
            next_page = data.get("odata.nextLink") or data.get("@odata.nextLink")
            endpoint = urljoin(urljoin(origin, endpoint), next_page) if next_page else None
            params = None

    def workbook(self, source):
        origin, site, file_id = source
        contents = self._get(origin, self._token(origin), f"{site}/_api/web/GetFileById(guid'{file_id}')/$value", binary=True)
        if not contents.startswith(b"PK\x03\x04"):
            raise SharePointError("The SharePoint workbook response is not an Excel .xlsx file.")
        return contents

    def supplier_list(self, source):
        origin, site, list_path = source
        token = self._token(origin)
        base = f"{site}/_api/web/GetList(@path)"
        path = "'" + list_path.replace("'", "''") + "'"
        fields = self._pages(origin, token, base + "/fields", {
            "@path": path, "$select": "InternalName,Title", "$filter": "Hidden eq false",
        })
        labels = {row["InternalName"]: row["Title"] for row in fields}
        items = self._pages(origin, token, base + "/items", {
            "@path": path, "$select": "Id,FieldValuesAsText/*", "$expand": "FieldValuesAsText", "$top": 500,
        })
        duplicate_titles = Counter(labels.values())
        # Keep SharePoint display values for choice, person and lookup fields.
        rows = []
        for item in items:
            values = item.get("FieldValuesAsText")
            if not isinstance(values, dict):
                raise SharePointError("SharePoint did not return readable supplier field values.")
            rows.append({
                f"{label} [{name}]" if duplicate_titles.get(label, 0) > 1 else label: values.get(name, "") or ""
                for name, label in labels.items()
            })
        return rows
