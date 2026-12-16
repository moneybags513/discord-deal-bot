import os, yaml, sqlite3, asyncio
from datetime import datetime
from playwright.async_api import async_playwright
import discord_webhook

DB = "deals.db"

def init_db():
    conn = sqlite3.connect(DB)
    conn.execute("""CREATE TABLE IF NOT EXISTS deals(
        id TEXT PRIMARY KEY, store TEXT, title TEXT, price REAL,
        url TEXT, store_id TEXT, distance_mi REAL,
        first_seen TEXT, last_seen TEXT)""")
    conn.commit()
    return conn

async def scrape_store(page, store_name, store_type, store_info):
    store_id = store_info["id"]
    distance = store_info["distance_mi"]
    deals = []
    
    if store_type == "walmart":
        url = f"https://www.walmart.com/store/{store_id}/c/clearance"
    elif store_type == "target":
        url = f"https://www.target.com/c/clearance/-/N-5xtg5?store={store_id}"
    else:
        url = f"https://www.homedepot.com/b/Clearance/N-5yc1v?store={store_id}"
    
    try:
        await page.goto(url, timeout=30000)
        await page.wait_for_timeout(4000)
        # Walmart / Target / Home Depot all use similar product links
        items = await page.query_selector_all("a[href*='/ip/'], a[href*='/p/'], a[data-test='product-title-link']")
        for el in items[:30]:
            href = await el.get_attribute("href")
            title = await el.inner_text()
            if not title or len(title.strip()) < 3: continue
            # price is in the parent card
            price = 0.0
            try:
                price_text = await el.locator("..").locator("span[data-automation-id='price'], .price, [class*='price']").first.inner_text()
                price = float(''.join(filter(lambda x: x.isdigit() or x=='.', price_text)))
            except: pass
            
            deal_id = f"{store_type}-{store_id}-{abs(hash(title))}"
            deals.append({
                "id": deal_id,
                "store": store_name,
                "title": title.strip()[:200],
                "price": price,
                "url": href if href.startswith('http') else f"https://www.walmart.com{href}",
                "store_id": store_id,
                "distance_mi": distance
            })
    except Exception as e:
        print(f"Error scraping {store_name} {store_id}: {e}")
    return deals

async def main():
    with open("stores_discovered.yaml") as f:
        cfg = yaml.safe_load(f)
    
    conn = init_db()
    webhook = discord_webhook.DiscordWebhook(url=os.environ["DISCORD_WEBHOOK_URL"])
    
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        page = await browser.new_page()
        
        for store_cfg in cfg["stores"]:
            name = store_cfg["name"]
            stype = store_cfg["type"]
            for store_info in store_cfg.get("store_ids", []):
                deals = await scrape_store(page, name, stype, store_info)
                for d in deals:
                    cur = conn.execute("SELECT id FROM deals WHERE id=?", (d["id"],)).fetchone()
                    if not cur:
                        conn.execute("""INSERT INTO deals VALUES (?,?,?,?,?,?,?,?,?)""",
                            (d["id"], d["store"], d["title"], d["price"], d["url"], d["store_id"], d["distance_mi"], datetime.utcnow().isoformat(), datetime.utcnow().isoformat()))
                        conn.commit()
                        embed = discord_webhook.DiscordEmbed(
                            title=f"{d['store']} Clearance - {d['distance_mi']}mi from 45242",
                            description=d["title"],
                            color=0x00ff00
                        )
                        embed.add_embed_field(name="Store ID", value=d["store_id"])
                        embed.add_embed_field(name="Price", value=f"${d['price']:.2f}" if d["price"]>0 else "See site")
                        embed.add_embed_field(name="URL", value=d["url"])
                        webhook.add_embed(embed)
                        await webhook.execute()
                        print(f"NEW: {d['store']} {d['title'][:80]}")
        
        await browser.close()

asyncio.run(main())
