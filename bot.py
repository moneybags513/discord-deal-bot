import os, yaml, sqlite3, asyncio, aiohttp
from datetime import datetime
from playwright.async_api import async_playwright
import discord_webhook
from math import radians, sin, cos, sqrt, atan2

DB = "deals.db"
ZIP_CENTER = "45242"
RADIUS_MILES = 15

def init_db():
    conn = sqlite3.connect(DB)
    conn.execute("""CREATE TABLE IF NOT EXISTS deals(
        id TEXT PRIMARY KEY, store TEXT, title TEXT, price REAL,
        url TEXT, first_seen TEXT, last_seen TEXT)""")
    conn.commit()
    return conn

def haversine(lat1, lon1, lat2, lon2):
    R = 3958.8
    dlat = radians(lat2-lat1); dlon = radians(lon2-lon1)
    a = sin(dlat/2)**2 + cos(radians(lat1))*cos(radians(lat2))*sin(dlon/2)**2
    return 2*R*atan2(sqrt(a), sqrt(1-a))

async def geocode(query):
    url = f"https://nominatim.openstreetmap.org/search?q={query}&format=json&limit=1"
    headers = {"User-Agent": "deal-monitor-bot"}
    async with aiohttp.ClientSession(headers=headers) as s:
        async with s.get(url) as r:
            data = await r.json()
            if data:
                return float(data[0]["lat"]), float(data[0]["lon"])
    return None, None

async def find_nearby_stores(page, store_type):
    stores = []
    if store_type == "walmart":
        await page.goto(f"https://www.walmart.com/store/finder?zip={ZIP_CENTER}")
        await page.wait_for_timeout(4000)
        items = await page.query_selector_all("a[href*='/store/']")
        seen = set()
        for el in items:
            href = await el.get_attribute("href")
            if not href or "/store/" not in href: continue
            store_id = href.split("/store/")[1].split("?")[0]
            if store_id in seen: continue
            seen.add(store_id)
            name = await el.inner_text()
            addr = await el.get_attribute("aria-label") or name
            stores.append({"id": store_id, "name": "Walmart", "address": addr, "url": f"https://www.walmart.com/store/{store_id}"})
    elif store_type == "target":
        await page.goto(f"https://www.target.com/store-locator/find?zip={ZIP_CENTER}")
        await page.wait_for_timeout(4000)
        items = await page.query_selector_all("a[href*='/stores/']")
        seen = set()
        for el in items:
            href = await el.get_attribute("href")
            if not href or "/stores/" not in href: continue
            store_id = href.split("/stores/")[1].split("?")[0]
            if store_id in seen: continue
            seen.add(store_id)
            stores.append({"id": store_id, "name": "Target", "address": "Target", "url": f"https://www.target.com{href}"})
    elif store_type == "homedepot":
        await page.goto(f"https://www.homedepot.com/store-finder?zip={ZIP_CENTER}")
        await page.wait_for_timeout(4000)
        items = await page.query_selector_all("a[href*='/stores/']")
        seen = set()
        for el in items:
            href = await el.get_attribute("href")
            if not href or "/stores/" not in href: continue
            store_id = href.split("/stores/")[1].split("?")[0]
            if store_id in seen: continue
            seen.add(store_id)
            stores.append({"id": store_id, "name": "Home Depot", "address": "Home Depot", "url": f"https://www.homedepot.com{href}"})
    return stores[:15]

async def filter_by_radius(stores, center_lat, center_lon):
    filtered = []
    for s in stores:
        # Try geocode address
        lat, lon = await geocode(s.get("address", ZIP_CENTER))
        if lat and lon:
            dist = haversine(center_lat, center_lon, lat, lon)
            if dist <= RADIUS_MILES:
                s["distance"] = round(dist,1)
                filtered.append(s)
        else:
            # assume within radius if geocode fails
            s["distance"] = "?"
            filtered.append(s)
    return filtered

async def scrape_clearance(page, store, store_type):
    deals = []
    if store_type == "walmart":
        url = f"https://www.walmart.com/store/{store['id']}/c/clearance"
    elif store_type == "target":
        url = f"https://www.target.com/c/clearance/-/N-5xtg5?store={store['id']}"
    else:
        url = f"https://www.homedepot.com/b/Clearance/N-5yc1v?store={store['id']}"
    
    try:
        await page.goto(url, timeout=30000)
        await page.wait_for_timeout(4000)
        items = await page.query_selector_all("a[href*='/ip/'], a[href*='/p/']")
        for el in items[:20]:
            href = await el.get_attribute("href")
            title = await el.inner_text()
            if not title or len(title)<3: continue
            price_el = await el.query_selector("span, div")
            price = 0.0
            # fallback price scrape
            deals.append({
                "id": f"{store['id']}-{hash(title)}",
                "store": store['name'],
                "title": title.strip()[:200],
                "price": price,
                "url": f"https://www.walmart.com{href}" if store_type=="walmart" else href,
                "store_id": store['id'],
                "distance": store.get("distance")
            })
    except:
        pass
    return deals

async def main():
    with open("stores.yaml") as f:
        cfg = yaml.safe_load(f)
    global ZIP_CENTER, RADIUS_MILES
    ZIP_CENTER = cfg.get("zip_center","45242")
    RADIUS_MILES = cfg.get("radius_miles",15)
    
    center_lat, center_lon = await geocode(ZIP_CENTER)
    if not center_lat: 
        print("Could not geocode zip"); return

    conn = init_db()
    webhook = discord_webhook.DiscordWebhook(url=os.environ["DISCORD_WEBHOOK_URL"])

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        page = await browser.new_page()
        for cfg_store in cfg["stores"]:
            store_type = cfg_store["type"]
            raw_stores = await find_nearby_stores(page, store_type)
            stores = await filter_by_radius(raw_stores, center_lat, center_lon)
            print(f"{cfg_store['name']}: {len(stores)} stores within {RADIUS_MILES}mi")
            for s in stores:
                deals = await scrape_clearance(page, s, store_type)
                for d in deals:
                    # dedupe
                    cur = conn.execute("SELECT price FROM deals WHERE id=?", (d["id"],)).fetchone()
                    if cur:
                        conn.execute("UPDATE deals SET last_seen=? WHERE id=?", (datetime.utcnow().isoformat(), d["id"]))
                    else:
                        conn.execute("INSERT INTO deals VALUES (?,?,?,?,?,?,?)",
                            (d["id"], d["store"], d["title"], d["price"], d["url"], datetime.utcnow().isoformat(), datetime.utcnow().isoformat()))
                        conn.commit()
                        embed = discord_webhook.DiscordEmbed(title=f"{d['store']} Clearance - {d['distance']}mi", description=d["title"], color=0x00ff00)
                        embed.add_embed_field(name="Store ID", value=d["store_id"])
                        embed.add_embed_field(name="URL", value=d["url"])
                        webhook.add_embed(embed)
                        await webhook.execute()
        await browser.close()

asyncio.run(main())
