# clientScraper

Find local businesses that need a website — then sell them one.

clientScraper automates Google Maps searches, extracts business leads with their online presence status, scores them by sales priority, and exports a ready-to-use list. Built for web agencies who want to skip the manual research and go straight to the pitch.

## How It Works

```
Google Maps  ──→  Playwright  ──→  Places API (phone + website)  ──→  CSV with scores  ──→  Dashboard
                    ↓                         ↑
             Phase 1: extract card data    Lead Priority Score
             Phase 2: enrich via API       (Ghost → Facebook-Only → Has Site)
```

The scraper works in two phases:

1. **Phase 1** — Extract everything visible in search result cards (name, rating, address, place_id).
2. **Phase 2** — Enrich each lead with phone and website via **Google Places API** (reliable) or, as a fallback without an API key, click-through to the place page (unreliable).

---

## Quick Start

### 1. Install

```bash
# Requires Python 3.9+
pip install playwright
python -m playwright install chromium

# Clone the repo (if you haven't already)
git clone <your-repo-url>
cd clientScraper
```

### 2. Configure

```bash
cp config.example.yaml config.yaml
```

Edit `config.yaml` to set your target cities and business categories:

```yaml
cities:
  - "Torino, TO"
  - "Milano, MI"

categories:
  - "Bar"
  - "Ristorante"
  - "Pizzeria"
```

### 3. Add a Google Places API key (recommended)

Open `config.yaml` and paste your key:

```yaml
places_api_key: "AIzaSy..."
```

This is needed for **reliable phone and website extraction**. Without it, those fields will be empty.

Get a free key at https://console.cloud.google.com/apis/credentials (enable "Places API", free tier covers ~100K requests/month).

### 4. Run

```bash
# Batch mode (all cities × all categories from config.yaml)
python main.py --config config.yaml

# Single search
python main.py --city "Torino, TO" --category "Bar"

# Watch the browser work (not headless)
python main.py --config config.yaml --visible
```

### 5. View Results

Open `dashboard.html` in a browser and drag your CSV file onto the page.

Use the **✅ Contacted** column to mark leads you've already reached out to. Click **💾 Save CSV** to download an updated CSV with your contact status.

---

## CLI Reference

| Flag | Default | Description |
|------|---------|-------------|
| `--city` | — | City to search (e.g. `"Torino, TO"`). Required for single search. |
| `--category` | — | Business category (e.g. `"Bar"`). Required for single search. |
| `--config` | — | YAML config file for batch mode. |
| `--max` | `50` | Max results per search. |
| `--visible` | `false` | Show the browser (not headless). Useful for debugging. |
| `--slow-mo` | `300` | Delay (ms) between actions. Higher = safer from rate limits. |
| `--format` | `csv` | Output format: `csv` or `json`. |
| `--output-dir` | `output/` | Where to save exported files. |

### Examples

```bash
# Quick test — 5 results, watch the browser
python main.py --city "Torino, TO" --category "Bar" --max 5 --visible

# Full batch with more results per search
python main.py --config config.yaml --max 100

# Export as JSON for programmatic processing
python main.py --city "Milano, MI" --category "Ristorante" --format json
```

---

## Configuration File

`config.yaml` controls everything. See `config.example.yaml` for a documented template.

### Cities

Format: `"City, Province"` — e.g. `"Milano, MI"`, `"Roma, RM"`.

Each city is searched once per category.

### Categories

Grouped by sales priority tiers (higher = more likely to need a website):

| Tier | Examples | No-Site Rate | Sales Cycle |
|------|----------|-------------|-------------|
| 1 — Hospitality (IT) | Bar, Ristorante, Pizzeria, Hotel | High (hidden in card) | Short |
| 2 — Trades | plumbers, electricians, contractors | Very high | Short |
| 3 — Personal Services | hair salons, auto repair, barbers | Medium | Medium |
| 4 — Professional | dentists, lawyers, accountants | Low | Long |

For Italian hospitality categories, Google Maps hides both website and phone in the search result cards. The scraper recovers them automatically via the Places API.

### Scraper Settings

| Setting | Default | Notes |
|---------|---------|-------|
| `max_results_per_search` | `50` | Higher = more leads but slower Phase 2. |
| `headless` | `true` | Set to `false` to watch the browser. Override with `--visible`. |
| `slow_mo_ms` | `200` | Increase to 500-1000 if Google rate-limits you. |
| `scroll_pause_ms` | `1000` | Pause between scrolls to trigger infinite loading. |
| `max_scroll_attempts` | `20` | Prevents infinite loops if results keep loading. |

---

## Google Places API (recommended for phone & website)

The scraper extracts business names, ratings, and addresses from search result cards. For phone numbers and website URLs, it uses the **Google Places API** — much more reliable than scraping place pages.

### Setup

Paste the key directly in `config.yaml`:

```yaml
places_api_key: "AIzaSy..."
```

Or set it as an environment variable:

```bash
export GOOGLE_PLACES_API_KEY="AIzaSy..."
```

### How it works

After extracting card data, the scraper calls:

```
https://maps.googleapis.com/maps/api/place/details/json
  ?place_id=<from the card>
  &fields=website,formatted_phone_number,international_phone_number
  &key=<your_key>
```

The Places API free tier ($200/month credit) covers **~100K requests** — a full batch run costs pennies.

### Without the API key

Without the key, the scraper falls back to a browser click-through approach: it opens each card and tries to read the sidebar panel. This is **unreliable** — Google Maps frequently changes its layout and blocks automated browsers from seeing business details.

Either way, **phone numbers will be empty** and **website detection spotty** without the API key.

---

## Dashboard

Open `dashboard.html` in any browser (no server needed).

**What it shows:**
- Total leads and segment breakdown
- Filter by city, category, segment, and website status
- Sortable table with all fields
- Action buttons for each lead (call, open site, copy)
- Contacted checkbox — mark leads you've already reached out to

**How to use:**
1. Run the scraper to generate a CSV file in `output/`
2. Open `dashboard.html`
3. Drag the CSV file onto the page
4. Filter by segment "Ghost — No Website" to find your best leads
5. **Check the ✅ box** on leads you've contacted — state is saved automatically in your browser
6. Click **💾 Save CSV** to download a CSV with your contact status baked in

### Contacted Column

The CSV now includes a `contacted` column (empty by default). When you toggle a lead in the dashboard:
- The state is saved to `localStorage` (persists across page reloads)
- You can re-export the CSV via **💾 Save CSV** — the resulting file will have `contacted` set to `true` for marked leads
- On re-import, the dashboard respects both the CSV value and any previously saved changes

---

## Lead Scoring

Each lead gets a **Lead Priority Score (0–100)** and a **segment letter**:

| Segment | Name | Description |
|---------|------|-------------|
| **A** | Ghost — No Website | No website, no social media. **Best prospects.** |
| **B** | Facebook-Only | Only Facebook/Instagram presence. |
| **H** | Feature Gap | Has a site but missing key features (booking, contact, etc.). |
| **I** | Strong Site | Full web presence. **Lowest priority.** |

Sort by `lead_score` (descending) to prioritize: higher score = more likely to convert.

---

## Tips & Troubleshooting

### Google blocks the scraper
- Increase `slow_mo_ms` to 500-1000
- Don't run more than 100 searches per session
- Use a VPN or run from a different IP if you get persistent CAPTCHAs

### "No site" for every business
Some categories genuinely have no websites (that's why you're looking for them). For Italian hospitality, the Places API is very reliable. **Set up the API key.**

### Phone numbers are all empty
Same root cause — phone numbers are hidden in the same places as websites. The Places API fills both. **Set up the API key.**

### Browser crashes after many searches (EPIPE error)
This is a Playwright memory issue for very long sessions. Workaround:
```bash
# Run each category individually instead of batch
python main.py --city "Torino, TO" --category "Bar"
python main.py --city "Torino, TO" --category "Ristorante"
# ... etc
```

### Dashboard doesn't show data
- Make sure you dragged the CSV onto the page (not opened it)
- Check the browser console for errors (Cmd+Option+J on Mac)
- The CSV must have the expected columns (generated by this scraper)

---

## File Structure

```
clientScraper/
├── main.py              # CLI entry point
├── scraper.py           # Google Maps automation (Playwright)
├── scorer.py            # Lead scoring engine
├── dashboard.html       # CSV visualizer (self-contained, zero dependencies)
├── config.yaml          # Your configuration
├── config.example.yaml  # Documented template
├── README.md            # This file
└── output/              # Generated CSV/JSON files
```

---

## License

Internal tool — use freely for your web agency.
