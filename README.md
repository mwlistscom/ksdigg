# King Soopers / Kroger Purchase Tracker

A desktop tool that scrapes your **King Soopers** (Kroger) online purchase
history into a local database, periodically checks current shelf prices, and
generates a visual report so you can see what you buy, how often, and how
prices change over time.

It runs entirely on your machine using a real browser window — you log in
yourself, and your data and login session never leave your computer.

> **Personal use only.** This automates *your own* account in *your own*
> browser. Be respectful of King Soopers' Terms of Service and don't hammer
> their servers — the price checker deliberately waits several seconds between
> lookups.

---

## Features

- 🛒 **Scrape purchase history** — pulls every order receipt (item, quantity,
  price paid, UPC) into a local SQLite database.
- 💲 **Track prices** — looks up current prices for items you've bought and
  records a price history.
- 📊 **Visual report** — an HTML report with a Pareto spending chart, top
  items, category price trends, monthly spending, and per-item price history.
- 🖥️ **Simple GUI** — one window to run everything, with a live log and
  database overview. No command line needed for day-to-day use.

---

## Prerequisites

- **Windows 10/11**
- **Python 3.10+** — get it from [python.org](https://www.python.org/downloads/)
  or `winget install Python.Python.3.12`
- **Google Chrome**

---

## Install

1. **Clone the repository:**
   ```powershell
   git clone https://github.com/mwlistscom/ksdigg.git
   cd ksdigg
   ```

2. **Run the setup script** (creates the virtual environment, installs
   dependencies, and downloads the Playwright browser):
   ```powershell
   powershell -ExecutionPolicy Bypass -File setup.ps1
   ```

That's it. Setup creates the `venv\`, `chrome_profile\`, and `debug_dumps\`
folders for you — none of those are part of the repo.

---

## Usage

Launch the GUI by double-clicking **`run_gui.bat`**, or run:

```powershell
.\venv\Scripts\python.exe gui.py
```

Then work top-to-bottom through the buttons:

| Step | Button | What it does |
|------|--------|--------------|
| ① | **Scrape History** | Opens a browser. **Log in** and go to *My Purchases*; scraping starts automatically and walks every page of your history. |
| ② | **Launch Chrome (debug)** | Opens a separate Chrome on port 9222 using a saved profile. **Log in here once** — required before checking prices. |
| ③ | **Check Prices** | Looks up current prices for items not refreshed in the last 30 days. Can take a while (it waits between lookups on purpose). |
| ④ | **Generate Report** | Builds `king_soopers_report.html`. Use **Open HTML Report** to view it. |

The **Database Overview** cards show how much data you've collected, and the
**Output Log** streams progress. You can **Stop** a running task at any time;
already-saved data is kept and re-runs skip what's already done.

> If a CAPTCHA appears during a price check, solve it in the Chrome window, then
> type anything into the GUI's "Send to task" box and press Enter to continue.

---

## How it works

| File | Role |
|------|------|
| `gui.py` | The desktop control panel (Tkinter, standard library only). |
| `scrape_kroger.py` | Logs in via a real browser and parses purchase receipts. |
| `check_prices.py` | Attaches to the debug Chrome and records current prices. |
| `generate_report.py` | Builds the HTML report with charts. |
| `inspect_db.py` | Prints a quick summary of the database tables. |
| `king_soopers_data.db` | Your local SQLite database (created on first scrape). |

The scrapers are written to tolerate King Soopers' frequent markup changes:
they anchor on receipt **text** (UPCs, prices, quantities) and stable
`data-testid` attributes rather than fragile CSS classes, with multiple
fallback strategies. If a page ever can't be parsed, its HTML is saved to
`debug_dumps\` so the parser can be updated from a real example.

---

## Data & privacy

Everything stays local. The `.gitignore` deliberately excludes your database,
generated reports, the `chrome_profile\` (which holds your login session), and
any `cookies.json` — so cloning or pushing this repo never shares your personal
purchase data.

---

## Troubleshooting

- **"No working Python interpreter found" / venv won't run** — install Python
  3.10+ and either re-run `setup.ps1` or pick the interpreter at the top of the
  GUI window.
- **Check Prices fails to connect / `ECONNREFUSED`** — click **Launch Chrome
  (debug)** first and make sure you're logged in there. The price checker
  connects to that window on `127.0.0.1:9222`.
- **Scrape gets stuck on "Waiting for order list"** — make sure the browser is
  on the *My Purchases* page showing your orders; log in if needed.
- **A receipt shows "Parsed 0 items"** — the site markup may have changed; the
  page is saved in `debug_dumps\` for inspection.

---

## License

[MIT](LICENSE) © 2026 Jules Potvin
