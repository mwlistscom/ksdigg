import os
import sqlite3
import time
import re
import sys
import json
import configparser
from playwright.sync_api import sync_playwright
from bs4 import BeautifulSoup

# --- CONSTANTS ---
CONFIG_FILE = "config.ini"
COOKIE_FILE = "cookies.json"
DB_FILE = "king_soopers_data.db"

# --- STEALTH ---
def apply_stealth(page):
    page.add_init_script("""
        Object.defineProperty(navigator, 'webdriver', { get: () => undefined });
        window.navigator.chrome = { runtime: {} };
        Object.defineProperty(navigator, 'plugins', { get: () => [1, 2, 3, 4, 5] });
        Object.defineProperty(navigator, 'languages', { get: () => ['en-US', 'en'] });
    """)

# --- DATABASE ---
def setup_database():
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute('''CREATE TABLE IF NOT EXISTS orders (
        order_id TEXT PRIMARY KEY, order_date TEXT, total_cost REAL)''')
    c.execute('''CREATE TABLE IF NOT EXISTS items (
        id INTEGER PRIMARY KEY AUTOINCREMENT, order_id TEXT, upc TEXT, name TEXT,
        quantity INTEGER, unit_price REAL, total_price REAL, purchase_date TEXT,
        FOREIGN KEY(order_id) REFERENCES orders(order_id))''')
    conn.commit()
    return conn

# --- PARSING LOGIC ---
# These patterns are anchored to the *text* of a receipt, not to CSS class
# names, so they survive the site's frequent styling/markup changes.
RE_UPC = re.compile(r'UPC:\s*(\d+)', re.I)
RE_QTY = re.compile(r'([\d.]+)\s*x\s*\$?([\d.]+)', re.I)   # "1 x $6.99 each"
RE_WEIGHT = re.compile(r'([\d.]+)\s*(?:lb|kg|oz)\s*(?:@|x)\s*\$?([\d.]+)', re.I)  # "1.42 lb @ $2.99"
RE_PRICE = re.compile(r'-?\$\s*([\d,]+\.\d{2})')
# UPC also appears inside product image URLs (.../front/0001111082556)
RE_IMG_UPC = re.compile(r'/(?:front|center)/(\d{8,})')
# ...and inside product page links (/p/<name>/0005200006662)
RE_PRODUCT_UPC = re.compile(r'/p/[^"\s]*?/(\d{8,})')
RE_RECEIVED = re.compile(r'Received:\s*([\d.]+)', re.I)


def _save_debug(html_content, order_id, reason):
    """Self-diagnosis: keep a copy of any page we couldn't parse."""
    try:
        os.makedirs("debug_dumps", exist_ok=True)
        safe = re.sub(r'[^0-9A-Za-z._-]', '_', str(order_id))[:80]
        path = os.path.join("debug_dumps", f"{safe}.html")
        with open(path, "w", encoding="utf-8") as f:
            f.write(html_content)
        print(f"    [!] {reason}. Saved page for review -> {path}")
    except Exception:
        pass


def _parse_fuel(soup, html_content, order_id, date_str, conn):
    c = conn.cursor()
    count = 0
    # Strategy 1: original product-card markup. Strategy 2: any block that
    # mentions gallons / a fuel price.
    blocks = soup.find_all("div", attrs={"data-testid": "PH-ProductCard"})
    if not blocks:
        blocks = [b for b in soup.find_all(["div", "li"])
                  if "gal" in b.get_text(" ").lower() and "$" in b.get_text()]
    for block in blocks:
        try:
            text = block.get_text(" ", strip=True)
            qm = re.search(r'([\d.]+)\s*gal', text, re.I)
            qty = float(qm.group(1)) if qm else 1.0
            data_tag = block.find("data")
            if data_tag and data_tag.get("value"):
                price = float(data_tag.get("value"))
            else:
                pm = RE_PRICE.search(text)
                price = float(pm.group(1).replace(",", "")) if pm else 0.0
            if price <= 0:
                continue
            print(f"    -> Saving Fuel: {qty} gal @ ${price}")
            c.execute('''INSERT INTO items (order_id, upc, name, quantity, unit_price, total_price, purchase_date)
                         VALUES (?, ?, ?, ?, ?, ?, ?)''',
                      (order_id, "FUEL", "Kroger® Premium Gasoline", qty, price, price, date_str))
            count += 1
        except Exception:
            continue
    conn.commit()
    return count


def _looks_like_item(text):
    """A receipt item line has a UPC, or a qty-price pattern, or '$ + name'."""
    return bool(RE_UPC.search(text) or RE_QTY.search(text) or RE_WEIGHT.search(text))


def _parse_detail_cards(soup, order_id, date_str, conn):
    """Fallback parser for the purchase *detail* page (always reachable) when
    the /image/ receipt can't be read. Detail cards carry the item name, the
    UPC (embedded in the product link / image URL rather than as 'UPC:' text),
    the Paid price and the Received quantity.
    """
    c = conn.cursor()
    cards = soup.select('[data-testid^="list-style-product-card"]')
    count = 0
    seen = set()
    for card in cards:
        try:
            # Name: card aria-label, else the description headline.
            name = card.get("aria-label")
            if not name:
                nm = card.select_one('[data-testid="cart-page-item-description"]')
                name = nm.get_text(strip=True) if nm else None
            name = (name or "UNKNOWN ITEM").strip()

            # UPC: from the product link, then the image URL.
            upc = "UNKNOWN"
            link = card.select_one('a[href*="/p/"]')
            if link and link.get("href"):
                pm = RE_PRODUCT_UPC.search(link["href"])
                if pm:
                    upc = pm.group(1)
            if upc == "UNKNOWN":
                img = card.find("img", src=RE_IMG_UPC)
                if img and img.get("src"):
                    im = RE_IMG_UPC.search(img["src"])
                    if im:
                        upc = im.group(1)

            text = card.get_text(" ", strip=True)
            qty = 1.0
            rm = RE_RECEIVED.search(text)
            if rm:
                qty = float(rm.group(1))

            # Unit price: prefer the "Paid:" current price, else the unit-price tag.
            unit_price = None
            paid_el = card.select_one('.citrus-Price--current-price')
            if paid_el:
                pm = RE_PRICE.search(paid_el.get_text())
                if pm:
                    unit_price = float(pm.group(1).replace(",", ""))
            if unit_price is None:
                data_tag = card.select_one('[data-testid="product-item-unit-price"]')
                if data_tag and data_tag.get("value"):
                    try:
                        unit_price = float(data_tag["value"])
                    except ValueError:
                        pass
            if unit_price is None:
                continue  # no price (e.g. unavailable / not charged)

            total_price = round(unit_price * qty, 2)
            key = (upc, name, total_price)
            if key in seen:
                continue
            seen.add(key)

            c.execute('''INSERT INTO items (order_id, upc, name, quantity, unit_price, total_price, purchase_date)
                         VALUES (?, ?, ?, ?, ?, ?, ?)''',
                      (order_id, upc, name, qty, unit_price, total_price, date_str))
            count += 1
        except Exception:
            continue
    conn.commit()
    return count


def parse_receipt(html_content, order_id, date_str, conn):
    """Parse one receipt's HTML. Returns the number of items saved."""
    soup = BeautifulSoup(html_content, 'html.parser')
    c = conn.cursor()

    if "Fuel Items" in html_content or "Fuel Item" in html_content:
        return _parse_fuel(soup, html_content, order_id, date_str, conn)

    # --- Locate item blocks (most -> least specific) ---
    blocks = soup.select('div[style*="break-inside"]')
    if not blocks:
        # Fallbacks for future markup: testid-based, then list rows.
        blocks = soup.select('[data-testid*="item-detail" i], [data-testid*="receipt-item" i]')
    if not blocks:
        blocks = soup.find_all("li")

    count = 0
    seen = set()
    for block in blocks:
        try:
            text = block.get_text(" ", strip=True)
            if not _looks_like_item(text):
                continue

            # --- UPC: from text, else from a product-image URL ---
            upc = "UNKNOWN"
            m = RE_UPC.search(text)
            if m:
                upc = m.group(1)
            else:
                img = block.find("img", src=RE_IMG_UPC) or block.find("img")
                if img and img.get("src"):
                    im = RE_IMG_UPC.search(img["src"])
                    if im:
                        upc = im.group(1)

            # --- Quantity & unit price: "N x $U" or weight "W lb @ $U" ---
            qty, unit_price = 1.0, None
            qm = RE_QTY.search(text) or RE_WEIGHT.search(text)
            if qm:
                qty = float(qm.group(1))
                unit_price = float(qm.group(2))

            # --- Line total: first $ amount in the block (the row price) ---
            prices = [float(p.replace(",", "")) for p in RE_PRICE.findall(text)]
            total_price = prices[0] if prices else (unit_price or 0.0)
            if unit_price is None:
                unit_price = total_price / qty if qty else total_price

            # --- Name: element before the price; fall back to text head ---
            name = None
            name_el = block.find(class_=re.compile(r'font-medium'))
            if name_el:
                name = name_el.get_text(strip=True)
            if not name:
                head = re.split(r'\$', text, 1)[0].strip()
                name = head or "UNKNOWN ITEM"

            # De-dupe (the same block can be matched by overlapping selectors)
            key = (upc, name, total_price)
            if key in seen:
                continue
            seen.add(key)

            c.execute('''INSERT INTO items (order_id, upc, name, quantity, unit_price, total_price, purchase_date)
                         VALUES (?, ?, ?, ?, ?, ?, ?)''',
                      (order_id, upc, name, qty, unit_price, total_price, date_str))
            count += 1
        except Exception:
            continue

    conn.commit()

    # Fallback: if the receipt page yielded nothing, we may have landed on the
    # detail page instead (no 'UPC:' text). Parse its product cards.
    if count == 0:
        count = _parse_detail_cards(soup, order_id, date_str, conn)
        if count:
            print("    (parsed from detail page)", end=" ")

    if count == 0:
        _save_debug(html_content, order_id, "Parsed 0 items (markup may have changed)")
    else:
        print(f"    -> Parsed {count} items.")
    return count


def reveal_receipt(page, href):
    """Return the HTML of the itemized receipt for an order.

    The paid-price receipt lives at /mypurchases/image/<id> (the /detail/ page
    only shows current reorder prices). We navigate there directly to avoid the
    brittle 'View Receipt' button click, but fall back to that button, and
    finally to the detail page (fuel receipts), so a single layout change can't
    take the whole scrape down.
    """
    base = "https://www.kingsoopers.com"

    # Strategy 1: go straight to the receipt-image URL.
    image_href = href.replace("/detail/", "/image/")
    try:
        page.goto(base + image_href, timeout=60000, wait_until="domcontentloaded")
        try:
            page.wait_for_selector("text=Item Details", timeout=8000)
        except Exception:
            pass
        html = page.content()
        if "Item Details" in html or "Fuel Item" in html or "UPC:" in html:
            return html
    except Exception:
        pass

    # Strategy 2: open the detail page and follow its real 'Receipt' link.
    # The detail page links to the receipt as <a aria-label="View Receipt"
    # href="/mypurchases/image/...">Receipt</a>; reading that href is more
    # robust than assuming the /detail/ -> /image/ rewrite never changes.
    page.goto(base + href, timeout=60000, wait_until="domcontentloaded")
    if page.locator("h2:has-text('Fuel Items')").count() > 0:
        print(" (Fuel)", end="")
        return page.content()

    try:
        link = page.locator('a[href*="/mypurchases/image/"], a[aria-label="View Receipt"]').first
        if link.count():
            rec = link.get_attribute("href")
            if rec:
                page.goto(base + rec, timeout=60000, wait_until="domcontentloaded")
                try:
                    page.wait_for_selector("text=Item Details", timeout=8000)
                except Exception:
                    pass
                return page.content()
    except Exception:
        pass

    # Strategy 3: legacy button, then whatever the detail page has
    # (the parser will save it to debug_dumps/ if it's unusable).
    for sel in ['button[data-testid="PH-view-receipt-button"]',
                'button:has-text("View Receipt")',
                'a:has-text("Receipt")']:
        try:
            btn = page.locator(sel).first
            if btn.count():
                btn.click(timeout=8000)
                try:
                    page.wait_for_selector("text=Item Details", timeout=8000)
                except Exception:
                    pass
                return page.content()
        except Exception:
            continue

    return page.content()


# --- MAIN ---
def scrape_purchases():
    # Only clear items to avoid deleting price history if we ran check_prices already
    conn = setup_database()
    
    with sync_playwright() as p:
        print("[*] Launching Browser...")
        browser = p.chromium.launch(
            headless=False,
            slow_mo=500,
            args=['--disable-blink-features=AutomationControlled', '--disable-http2']
        )
        context = browser.new_context(viewport={"width": 1600, "height": 900}, locale="en-US")

        # Load cookies
        if os.path.exists(COOKIE_FILE):
            try:
                with open(COOKIE_FILE, 'r') as f:
                    cookies = json.load(f)
                    clean = []
                    for c in cookies:
                        if 'sameSite' in c and c['sameSite'] not in ["Strict", "Lax", "None"]: c['sameSite'] = "None"
                        for k in ['hostOnly', 'session', 'storeId', 'id', 'expirationDate']: c.pop(k, None)
                        clean.append(c)
                    context.add_cookies(clean)
                print("[*] Cookies loaded.")
            except: pass

        page = context.new_page()
        apply_stealth(page)

        print("[*] Navigating to Purchase History...")
        page.goto("https://www.kingsoopers.com/mypurchases", timeout=60000)

        # --- ROBUST LOGIN VERIFICATION ---
        print("\n" + "="*60)
        print("LOGIN CHECK")
        print("If you are not logged in, please log in now in the browser window.")
        print("Ensure you are on the 'My Purchases' page showing your order list.")
        print("="*60 + "\n")

        while True:
            try:
                # Check for the order card element
                if page.locator('[data-testid="PO-NonPendingPurchase"]').first.is_visible(timeout=3000):
                    print("[+] Order list detected! Starting scrape...")
                    break
                else:
                    print("[-] Waiting for order list... (Please navigate to My Purchases if not there)")
                    time.sleep(3)
            except:
                print("[-] Waiting for login...")
                time.sleep(3)

        # --- DETERMINE PAGE COUNT (dynamic, from the pagination control) ---
        max_page = 50  # sane fallback cap
        try:
            labels = page.locator('nav[aria-label="Pagination"] a[aria-label^="Page "]').all()
            nums = []
            for lab in labels:
                mm = re.search(r'\d+', lab.get_attribute("aria-label") or "")
                if mm:
                    nums.append(int(mm.group()))
            if nums:
                max_page = max(nums)
                print(f"[*] Detected {max_page} page(s) of purchase history.")
        except Exception:
            pass

        # --- SCRAPE LOOP ---
        for page_num in range(1, max_page + 1):
            print(f"[*] Processing Page {page_num}...")
            
            # FORCE Navigation to the specific page index
            target_url = f"https://www.kingsoopers.com/mypurchases?tab=purchases&page={page_num}"
            try:
                page.goto(target_url, timeout=60000, wait_until="domcontentloaded")

                # Check for "No orders found" (End of History). Use count() so we
                # don't burn 5s waiting on a message that isn't there.
                if page.locator("text=No orders found").count() > 0:
                    print("[-] 'No orders found' message detected. Reached end of history.")
                    break

                # Wait for orders to be present. state='attached' (not the default
                # 'visible') because order cards on later pages sit inside collapsed
                # month accordions (height:0), so they exist but aren't visible.
                page.wait_for_selector('[data-testid="PO-NonPendingPurchase"]',
                                       state="attached", timeout=15000)
            except Exception as e:
                print(f"[-] Could not load orders for page {page_num}. Ending loop.")
                print(f"    Debug Error: {e}")
                break

            # Find all links
            order_handles = page.locator('a[href*="/mypurchases/detail/"]').all()
            order_urls = [h.get_attribute("href") for h in order_handles if h.get_attribute("href")]
            
            print(f"    Found {len(order_urls)} orders.")
            if len(order_urls) == 0: break

            for href in order_urls:
                try:
                    date_str = href.split("~")[2] if "~" in href else "Unknown"
                    order_id = href.split("detail/")[1]
                except: date_str, order_id = "Unknown", href

                c = conn.cursor()
                c.execute("SELECT 1 FROM orders WHERE order_id = ?", (order_id,))
                if c.fetchone():
                    print(f"    [SKIP] {date_str}")
                    continue

                print(f"    [PROCESS] {date_str}...", end="", flush=True)

                try:
                    html = reveal_receipt(page, href)
                    c.execute("INSERT OR IGNORE INTO orders (order_id, order_date) VALUES (?, ?)", (order_id, date_str))
                    conn.commit()
                    parse_receipt(html, order_id, date_str, conn)

                except Exception as e:
                    print(f" [FAILED] {e}")
                    continue

        browser.close()
    conn.close()
    print("\n[*] All Done.")

if __name__ == "__main__":
    scrape_purchases()