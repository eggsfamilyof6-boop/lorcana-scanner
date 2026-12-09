"""Minimal client for eBay's official Browse API (read-only, public listings)."""
import base64
import json
import os
import time
import urllib.parse
import urllib.request

SHIP_TO_ZIP = "85142"  # Queen Creek, AZ

TOKEN_URL = "https://api.ebay.com/identity/v1/oauth2/token"
SEARCH_URL = "https://api.ebay.com/buy/browse/v1/item_summary/search"
ITEM_URL = "https://api.ebay.com/buy/browse/v1/item/"
SCOPE = "https://api.ebay.com/oauth/api_scope"
LORCANA_CATEGORY = "183454"  # CCG Individual Cards; searches also run without it as a fallback


class Ebay:
    def __init__(self, client_id=None, client_secret=None):
        self.client_id = (client_id or os.environ["EBAY_CLIENT_ID"]).strip()
        self.client_secret = (client_secret or os.environ["EBAY_CLIENT_SECRET"]).strip()
        self._token = None
        self._token_expires = 0
        self.calls = 0

    def _get_token(self):
        if self._token and time.time() < self._token_expires - 60:
            return self._token
        creds = base64.b64encode(f"{self.client_id}:{self.client_secret}".encode()).decode()
        body = urllib.parse.urlencode({"grant_type": "client_credentials", "scope": SCOPE}).encode()
        req = urllib.request.Request(TOKEN_URL, data=body, headers={
            "Authorization": f"Basic {creds}",
            "Content-Type": "application/x-www-form-urlencoded"})
        with urllib.request.urlopen(req, timeout=30) as r:
            data = json.load(r)
        self._token = data["access_token"]
        self._token_expires = time.time() + int(data.get("expires_in", 7200))
        return self._token

    def _get(self, url):
        req = urllib.request.Request(url, headers={
            "Authorization": f"Bearer {self._get_token()}",
            "X-EBAY-C-MARKETPLACE-ID": "EBAY_US",
            # quote shipping to Steven's area so calculated shipping comes back as a real number
            "X-EBAY-C-ENDUSERCTX": "contextualLocation=country%3DUS%2Czip%3D" + SHIP_TO_ZIP})
        for attempt in range(3):
            try:
                with urllib.request.urlopen(req, timeout=30) as r:
                    self.calls += 1
                    return json.load(r)
            except urllib.error.HTTPError as e:
                if e.code in (429, 500, 502, 503) and attempt < 2:
                    time.sleep(5 * (attempt + 1))
                    continue
                raise

    def search(self, query, max_items=400, filters=None, sort=None):
        """Yield item summaries for a keyword search (up to max_items)."""
        offset = 0
        while offset < max_items:
            params = {"q": query, "limit": "200", "offset": str(offset),
                      "fieldgroups": "EXTENDED"}
            if filters:
                params["filter"] = ",".join(filters)
            if sort:
                params["sort"] = sort
            data = self._get(SEARCH_URL + "?" + urllib.parse.urlencode(params))
            items = data.get("itemSummaries", [])
            yield from items
            if len(items) < 200 or not data.get("next"):
                break
            offset += 200

    def item(self, item_id):
        return self._get(ITEM_URL + urllib.parse.quote(item_id, safe=""))
