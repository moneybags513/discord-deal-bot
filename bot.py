import os, asyncio, re
from dotenv import load_dotenv
from playwright.async_api import async_playwright
import httpx

load_dotenv()
WEBHOOK = os.getenv("DISCORD_WEBHOOK_URL")

def parse_price(s):
    if not s: return None
    m = re.search(r'[\d,]+(?:\.\d{2})?', s.replace(',', ''))
    return float(m.group()) if m else None

async def send_discord(content):
    if not WEBHOOK: return
    try:
        async with httpx.AsyncClient(timeout=30) as c:
            await c.post(WEBHOOK, json={"content": content})
    except Exception as e:
        print("Discord error:", e)

async def handle_cookies(page):
    try:
        btn = await page.wait_for_selector("button:has-text('Accept') , button:has-text('Accept All')", timeout=3000)
        await btn.click()
    except:
        pass

async def scrape_site(page, name, url, extractor):
    await page.goto(url, wait_until="domcontentloaded", timeout=60000)
    await handle_cookies(page)
    await page.wait_for_timeout(4000)
    await page.screenshot(path=f"{name.lower()}_debug.png")
    items = await page.evaluate(extractor)
    deals = []
    for i in items:
        cur = parse_price(i['price'])
        orig = parse_price(i['original']) or cur
        if not cur or not orig or orig <=0: continue
        if cur >= 500: continue
        discount = (1 - cur/orig) * 100
        if discount >= 25:
            deals.append({
                "title": i['title'][:200],
                "url": i['href'],
                "price": f"${cur:.2f}",
                "original": f"${orig:.2f}",
                "discount": f"{discount:.0f}%"
            })
    return deals

async def main():
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True, args=["--disable-blink-features=AutomationControlled"])
        context = await browser.new_context(viewport={"width":1366,"height":768},
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124 Safari/537.36")
        page = await context.new_page()

        sites = [
            ("Walmart", "https://www.walmart.com/clearance", """() => {
                const out=[]; const links=Array.from(document.querySelectorAll('a[href*="/ip/"]'));
                for(const a of links.slice(0,80)){
                    const card=a.closest('[data-testid="product-card"],div')||document.body;
                    const title=a.innerText.trim(); if(!title||title.length<5) continue;
                    const priceCurrentEl=card.querySelector('[data-testid="price-current"],[data-testid="price"],span[data-testid="product-price"]');
                    const priceOriginalEl=card.querySelector('[data-testid="price-original"],s, strike, del');
                    const price=priceCurrentEl?priceCurrentEl.innerText.trim():'';
                    const original=priceOriginalEl?priceOriginalEl.innerText.trim():'';
                    if(price) out.push({title,price,original,href:a.href});
                } return out;
            }"""),
            ("Target", "https://www.target.com/c/clearance/-/N-5xtf3", """() => {
                const out=[]; const links=Array.from(document.querySelectorAll('a[data-test="product-title-link"]'));
                for(const a of links.slice(0,80)){
                    const card=a.closest('div')||document.body;
                    const title=a.innerText.trim();
                    const priceEl=card.querySelector('[data-test="product-price"]');
                    const price=priceEl?priceEl.innerText.trim():'';
                    const originalEl=card.querySelector('[data-test="product-price--strikethrough"],s, strike, del');
                    const original=originalEl?originalEl.innerText.trim():'';
                    if(price) out.push({title,price,original,href:a.href});
                } return out;
            }"""),
            ("Home Depot", "https://www.homedepot.com/b/Clearance/N-5yc1vZ1z0", """() => {
                const out=[]; const links=Array.from(document.querySelectorAll('a[href*="/p/"]'));
                for(const a of links.slice(0,80)){
                    const card=a.closest('div')||document.body;
                    const title=a.innerText.trim(); if(!title||title.length<5) continue;
                    const priceEl=card.querySelector('[data-testid="price"], .price-format, .price');
                    const price=priceEl?priceEl.innerText.trim():'';
                    const originalEl=card.querySelector('.price--strike, s, strike, del');
                    const original=originalEl?originalEl.innerText.trim():'';
                    if(price) out.push({title,price,original,href:a.href});
                } return out;
            }"""),
            ("Lowe's", "https://www.lowes.com/clearance", """() => {
                const out=[]; const links=Array.from(document.querySelectorAll('a[href*="/pl/"], a[data-testid="product-title-link"]'));
                for(const a of links.slice(0,80)){
                    const card=a.closest('div')||document.body;
                    const title=a.innerText.trim(); if(!title||title.length<5) continue;
                    const priceEl=card.querySelector('[data-testid="product-price"], .price');
                    const price=priceEl?priceEl.innerText.trim():'';
                    const originalEl=card.querySelector('[data-testid="product-compare-price"], .price--compare, s, strike, del');
                    const original=originalEl?originalEl.innerText.trim():'';
                    if(price) out.push({title,price,original,href:a.href});
                } return out;
            }"""),
        ]

        all_deals = []
        for name, url, extractor in sites:
            try:
                print(f"Scraping {name}...")
                deals = await scrape_site(page, name, url, extractor)
                print(f"{name}: {len(deals)} deals < $500 with >=25% off")
                for d in deals:
                    all_deals.append(f"{name} | {d['title']} - {d['price']} {d['discount']} off was {d['original']} | {d['url']}")
            except Exception as e:
                print(f"{name} error:", e)

        if all_deals:
            msg = "🔥 Resell Deals < $500 & >=25% OFF\n" + "\n".join(all_deals[:20])
            await send_discord(msg)
            print(msg)
        else:
            await send_discord("No deals found under $500 with 25%+ off")
        await browser.close()

if __name__ == "__main__":
    asyncio.run(main())
