import sqlite3
import time
import re
import urllib.parse
from datetime import datetime
from playwright.sync_api import sync_playwright

# --- CONFIG ---
DB_FILE = "king_soopers_data.db"

def get_items_to_update():
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute('''CREATE TABLE IF NOT EXISTS price_history (
        id INTEGER PRIMARY KEY AUTOINCREMENT, upc TEXT, check_date TEXT, price REAL, source TEXT)''')
    
    # --- UPDATED LOGIC ---
    # Select items that have NOT been checked in the last 30 days
    query = """
    SELECT DISTINCT upc, name 
    FROM items 
    WHERE upc != 'UNKNOWN' AND upc != 'FUEL'
    AND upc NOT IN (
        SELECT upc 
        FROM price_history 
        WHERE check_date >= date('now', '-30 days')
    )
    """
    c.execute(query)
    items = c.fetchall()
    conn.close()
    return items

def save_price(upc, price, source):
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    today = datetime.now().strftime("%Y-%m-%d")
    print(f"    [SAVE] {upc}: ${price}")
    c.execute("INSERT INTO price_history (upc, check_date, price, source) VALUES (?, ?, ?, ?)",
              (upc, today, price, source))
    conn.commit()
    conn.close()

def check_prices():
    items = get_items_to_update()
    if not items:
        print("[*] No items found to check (all updated within last 30 days).")
        return

    print(f"[*] Found {len(items)} items not updated in the last 30 days...")
    print("[*] Connecting to your open Chrome window...")

    with sync_playwright() as p:
        try:
            # CONNECT to existing browser on port 9222.
            # Use 127.0.0.1 (not 'localhost') so we don't hit IPv6 ::1, which
            # Chrome's debug server does not listen on (causes ECONNREFUSED).
            browser = p.chromium.connect_over_cdp("http://127.0.0.1:9222")
            context = browser.contexts[0]
            page = context.pages[0]
            print("[+] Successfully connected!")
        except Exception as e:
            print(f"\n[!] CONNECTION FAILED: {e}")
            print("Did you run the PowerShell command to launch Chrome?")
            return

        # Ensure we are on King Soopers
        if "kingsoopers.com" not in page.url:
            print("[*] Navigating to King Soopers...")
            page.goto("https://www.kingsoopers.com/", timeout=60000)

        for i, (upc, name) in enumerate(items):
            print(f"[{i+1}/{len(items)}] Checking {upc} ({name[:30]})...")
            
            try:
                # 1. Search
                safe_query = urllib.parse.quote(upc)
                
                # Navigate
                page.goto(f"https://www.kingsoopers.com/search?query={safe_query}", timeout=60000, wait_until="domcontentloaded")
                
                # 2. Check for "Access Denied"
                if "Access Denied" in page.title() or page.locator("text=Access Denied").count() > 0:
                    print("\n!!! ACCESS DENIED !!!")
                    print("Please solve the CAPTCHA in the browser window manually.")
                    input("Press Enter here once you have solved it and see the page...")
                    page.reload()

                # 3. Find Price with EXPLICIT WAIT
                # We scope to 'product-grid-container' to avoid grabbing prices from the sidebar cart
                price_selector = '[data-testid="product-grid-container"] [data-testid="product-item-unit-price"]'
                
                try:
                    # Wait up to 5 seconds for the price to render (This fixes the timing issue)
                    page.wait_for_selector(price_selector, state="attached", timeout=5000)
                    price_ele = page.locator(price_selector).first
                except:
                    # If timeout, set to None so we can check fallbacks or fail gracefully
                    price_ele = None

                val = None
                
                if price_ele:
                    # Preferred: Get the cleaner 'value' attribute ("2.29")
                    val = price_ele.get_attribute("value")
                    
                    # Backup: Parse text content if value is missing
                    if not val:
                        text = price_ele.text_content()
                        # Clean whitespace/newlines from <sup>/<span> tags before regex
                        # Turns "$ \n 2 \n .29" into "$2.29"
                        clean_text = text.replace('\n', '').replace(' ', '')
                        match = re.search(r'\$?(\d+\.\d+)', clean_text)
                        if match: val = match.group(1)
                    
                if val:
                    save_price(upc, float(val), "KingSoopers")
                    
                    # RANDOM SLEEP IS CRITICAL
                    import random
                    sleep_time = random.uniform(3.0, 6.0)
                    time.sleep(sleep_time)
                    continue
                
                # If we get here, no price was found. Check if the page says "No results"
                if page.locator("text=No results found").count() > 0:
                    print("    [-] Not found (Discontinued?).")
                else:
                    print("    [-] Found but no price detected (Check HTML structure).")

            except Exception as e:
                print(f"    [!] Error: {e}")
            
            # Sleep on error
            time.sleep(2)

        print("[*] Done.")
        # We disconnect, NOT close, so your window stays open
        context.close()  # Close the context we opened
        browser.close()  # This detaches from CDP without killing Chrome

if __name__ == "__main__":
    check_prices()