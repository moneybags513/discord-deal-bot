import os, yaml, asyncio, sqlite3
from playwright.async_api import async_playwright
import aiohttp

WEBHOOK_URL = os.getenv("DISCORD_WEBHOOK_URL")
DB_PATH = "deals.db"

with open("stores.yaml") as f:
    CONFIG = yaml.safe_load(f)

conn = sqlite3.connect(DB_PATH)
conn.execute("CREATE TABLE IF NOT EXISTS seen (key TEXT PRIMARY KEY)")
conn.commit()

def is_seen(key):
    cur = conn.execute("SELECT 1 FROM seen WHERE key=?", (key,))
    return cur.fetchone() is not None

def mark_seen(key):
    conn.execute("INSERT OR IGNORE INTO seen VALUES (?)", (key,))
    conn.commit()

async def send_discord(embed):
    payload = {"embeds": [embed]}
    async with aiohttp.ClientSession() as s:
        await s.post(WEBHOOK_URL, json=payload)

async def scrape_store(page, store):
    await page.goto(store['url'], wait_until="domcontentloaded", timeout=60000)
    await page.wait_for_timeout(3000)
    items = await page.query_selector_all(store['selectors']['item'])
    deals = []
    for el in items[:30]:
        try:
            title = await el.inner_text()
            link = await el.get_attribute('href') or store['url']
            card = await el.query_selector('..') or el
            price_el = await card.query_selector(store['selectors']['price'])
            if not price_el: continue
            price_text = await price_el.inner_text()
            price = float(''.join(c for c in price_text if c.isdigit() or c=='.'))
            card_text = await card.inner_text()
            is_clearance = any(k.lower() in card_text.lower() for k in store.get('clearance_keywords',[]))
            if not is_clearance: continue
            margin = (price*2.2 - price)/price
            if margin < store['min_margin']: continue
            key = f"{store['name']}|{title}|{price}"
            if is_seen(key): continue
            mark_seen(key)
            deals.append({"title":title,"price":price,"link":link if link.startswith('http') else 'https:'+link,"store":store['name']})
        except Exception:
            continue
    return deals

async def main():
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        context = await browser.new_context(user_agent="Mozilla/5.0")
        page = await context.new_page()
        for store in CONFIG['stores']:
            deals = await scrape_store(page, store)
            for d in deals:
                embed = {
                    "title": f"{d['store']} - CLEARANCE",
                    "description": f"**{d['title']}**\nPrice: ${d['price']:.2f} | Est. Margin: ~120%",
                    "url": d['link'],
                    "color": 65280
                }
                await send_discord(embed)
                await asyncio.sleep(1)
        await browser.close()
    conn.close()

asyncio.run(main())
