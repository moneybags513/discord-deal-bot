import os, asyncio
from playwright.async_api import async_playwright
import httpx

WEBHOOK = os.getenv("DISCORD_WEBHOOK_URL")
SITES = [
    {"name":"Walmart Clearance","url":"https://www.walmart.com/c/clearance"},
    {"name":"Target Clearance","url":"https://www.target.com/c/clearance"},
    {"name":"Home Depot Clearance","url":"https://www.homedepot.com/b/Clearance/N-5yc1vZc2x"},
]

seen = set()

async def scrape(site):
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True, args=['--no-sandbox'])
        page = await browser.new_page()
        await page.goto(site["url"], timeout=60000)
        await page.wait_for_timeout(5000)
        items = await page.query_selector_all("a[href*='/ip/'], a[href*='/p/']")
        deals = []
        for el in items[:25]:
            href = await el.get_attribute('href')
            if not href: continue
            href = href if href.startswith('http') else 'https:'+href
            title = (await el.inner_text()).strip()[:120]
            if href not in seen:
                seen.add(href)
                deals.append({"title":title,"url":href,"store":site["name"]})
        await browser.close()
        return deals

async def send(d):
    payload = {
        "embeds": [{
            "title": f"{d['store']} Clearance",
            "description": d['title'],
            "url": d['url'],
            "color": 0x00ff00,
            "timestamp": "2024-01-01T00:00:00Z"
        }]
    }
    async with httpx.AsyncClient() as client:
        await client.post(WEBHOOK, json=payload)

async def main():
    for s in SITES:
        deals = await scrape(s)
        for d in deals:
            print(f"NEW {d['store']}: {d['title']}")
            await send(d)

asyncio.run(main())
