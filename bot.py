import os, yaml, sqlite3, asyncio, aiohttp
from datetime import datetime
from playwright.async_api import async_playwright
import discord_webhook

DB = "deals.db"
ZIP_CENTER = None
RADIUS_MILES = 15

def init_db():
    conn = sqlite3.connect(DB)
    conn.execute("""CREATE TABLE IF NOT EXISTS deals(
        id TEXT PRIMARY KEY, store TEXT, title TEXT, price REAL,
        url TEXT, first_seen TEXT, last_seen TEXT)""")
    conn.commit()
    return conn

def geocode_zip(zip_code):
    import aiohttp
    url = f"https://nominatim.openstreetmap.org/search?postalcode={zip_code}&country=US&format=json"
    headers = {"User-Agent": "deal-monitor-bot"}
    async def _fetch():
        async with aiohttp.ClientSession(headers=headers) as s:
            async with s.get(url) as r:
                data = await r.json()
                if data:
                    return float(data[0]["lat"]), float(data[0]["lon"])
    return asyncio.run(_fetch())

def haversine(lat1, lon1, lat2, lon2):
    from math import radians, sin, cos, sqrt, atan2
    R = 3958.8
    dlat = radians(lat2-lat1); dlon = radians(lon2-lon1)
    a = sin(dlat/2)**2 + cos(radians(lat1))*cos(radians(lat2))*sin(dlon/2)**2
    return 2*R*atan2(sqrt(a), sqrt(1-a))

async def find_stores(page, store_type, center_lat, center_lon):
    # Simple store locator scraping - works for Walmart/Target/HomeDepot
    stores = []
    if store_type == "walmart":
        await page.goto(f"https://www.walmart.com/store/finder?zip={ZIP_CENTER}")
        await page.wait_for_timeout(3000)
        # Get store list items
        items = await page.query_selector_all("a[data-testid='store-result']")
        for el in items[:20]:
            name = await el.inner_text()
            href = await el.get_attribute("href")
            # Walmart store pages have lat/lon in data attributes - simplified
            stores.append({"name": name, "url": f"https://www.walmart.com{href}"})
    elif store_type == "target":
        await page.goto(f"https://www.target.com/store-locator?zip={ZIP_CENTER}")
        await page.wait_for_timeout(3000)
        items = await page.query_selector_all("a[data-testid='store-card']")
        for el in items[:20]:
            href = await el.get_attribute("href")
            stores.append({"name":"Target", "url": f"https://www.target.com{href}"})
    elif store_type == "homedepot":
        await page.goto(f"https://www.homedepot.com/store-finder?zip={ZIP_CENTER}")
        await page.wait_for_timeout(3000)
        items = await page.query_selector_all("a.store-locator-result")
        for el in items[:20]:
            href = await el.get_attribute("href")
            stores.append({"name":"Home Depot", "url": f"https://www.homedepot.com{href}"})
    return stores

async def scrape_store_clearance(page, store, store_type):
    # Build store-specific clearance URL
    # This is a simplified example - you will need to inspect each store's URL pattern
    base = "https://www.walmart.com" if store_type=="walmart" else "https://www.target.com" if store_type=="target" else "https://www.homedepot.com"
    url = base + "/c/clearance"  # adjust per store
    await page.goto(url)
    await page.wait_for_timeout(4000)
    # Scrape items
    titles = await page.query_selector_all("[data-testid='product-title'], [data-test='product-title']")
    deals = []
    for t in titles[:30]:
        title = await t.inner_text()
        deals.append({"title": title.strip(), "price": 0.0, "url": url})
    return deals

async def main():
    global ZIP_CENTER
    with open("stores.yaml") as f:
        cfg = yaml.safe_load(f)
    ZIP_CENTER = cfg.get("zip_center","45242")
    RADIUS_MILES = cfg.get("radius_miles",15)
    center_lat, center_lon = geocode_zip(ZIP_CENTER)

    conn = init_db()
    webhook = discord_webhook.DiscordWebhook(url=os.environ["DISCORD_WEBHOOK_URL"])

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        page = await browser.new_page()
        for store_cfg in cfg["stores"]:
            stores = await find_stores(page, store_cfg["type"], center_lat, center_lon)
            # filter by radius if we have coords - simplified to first 10 stores
            for s in stores[:10]:
                deals = await scrape_store_clearance(page, s, store_cfg["type"])
                for d in deals:
                    # dedupe logic same as before
                    pass
        await browser.close()
