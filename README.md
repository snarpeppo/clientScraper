# clientScraper

Find local businesses that need a website — then sell them one.

clientScraper automates Google Maps searches, extracts business leads with their website status, scores them by sales priority, and exports a ready-to-use list. Built for web agencies who want to skip the manual research and go straight to the pitch.

## How It Works

```
Google Maps  ──→  Playwright scraper  ──→  Lead scores  ──→  CSV dashboard
                     ↓                           ↑
              Detail panel click-through     Lead Priority Score
              (finds hidden websites)        (Ghost → Facebook → Has Site)
```

The scraper works in two phases:
1. **Phase 1** — Extract everything visible in search result cards (name, rating, phone, address).
2. **Phase 2** — Click each result to open the sidebar panel and extract the website URL (Google Maps hides it in cards for some categories like restaurants, bars, hotels).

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
  - "Torino, TO"       # Italy: "City, Province"
  # - "Austin, TX"     # US:   "City, State"

categories:
  - "Bar"              # Italian hospitality
  - "Ristorante"
  - "Pizzeria"
  # - "plumbers"       # US trades
  # - "hair salons"    # Personal services
```

### 3. Run

```bash
# Batch mode (all cities × all categories from config.yaml)
python main.py --config config.yaml

# Single search
python main.py --city "Torino, TO" --category "Bar"

# Watch the browser work (not headless)
python main.py --config config.yaml --visible
```

### 4. View Results

Open `dashboard.html` in a browser and drag your CSV file onto the page.

---

## CLI Reference

| Flag | Default | Description |
|------|---------|-------------|
| `--city` | — | City to search (e.g., `"Torino, TO"`). Required for single search. |
| `--category` | — | Business category (e.g., `"Bar"`). Required for single search. |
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
python main.py --city "Milan, MI" --category "Ristorante" --format json
```

---

## Configuration File

`config.yaml` controls everything. See `config.example.yaml` for a documented template.

### Cities

Format depends on your locale:
- **Italy**: `"City, Province"` — e.g., `"Milan, MI"`, `"Rome, RM"`, `"Naples, NA"`
- **US**: `"City, State"` — e.g., `"Austin, TX"`, `"Denver, CO"`, `"Miami, FL"`

Each city is searched once per category.

### Categories

Grouped by sales priority tiers (higher tiers = higher no-website rate):

| Tier | Examples | No-Site Rate | Sales Cycle |
|------|----------|-------------|-------------|
| 1 — Trades | plumbers, electricians, contractors | Very high | Short |
| 2 — Hospitality (IT) | Bar, Ristorante, Pizzeria, Hotel | High (website hidden in card) | Short |
| 3 — Personal Services | hair salons, auto repair, barbers | Medium | Medium |
| 4 — Professional | dentists, lawyers, accountants | Low | Long |

For Italian hospitality categories, Google Maps hides the website link in the search card — the scraper automatically clicks through to the detail panel to find it.

### Scraper Settings

| Setting | Default | Notes |
|---------|---------|-------|
| `max_results_per_search` | `50` | Higher = more leads but slower Phase 2 (each card is clicked individually). |
| `headless` | `true` | Set to `false` to watch the browser. Override with `--visible`. |
| `slow_mo_ms` | `200` | Increase to 500-1000 if Google rate-limits you. |
| `scroll_pause_ms` | `1000` | Pause between scrolls to trigger infinite loading. |
| `max_scroll_attempts` | `20` | Prevents infinite loops if results keep loading. |

---

## Google Places API (recommended for phone & website)

The scraper extracts business names, ratings, and addresses from search result cards. For phone numbers and website URLs, it can use the **Google Places API** — much more reliable than web scraping the place pages.

### Setup

```bash
# 1. Go to https://console.cloud.google.com/apis/credentials
# 2. Create a project, enable "Places API"
# 3. Create an API key (restrict it to Places API)
# 4. Set the environment variable:

export GOOGLE_PLACES_API_KEY="your_key_here"

# Or add it to your shell profile (~/.zshrc, ~/.bashrc):
# echo 'export GOOGLE_PLACES_API_KEY="your_key_here"' >> ~/.zshrc
```

### How it works

After extracting card data, the scraper calls:
```
https://maps.googleapis.com/maps/api/place/details/json
  ?place_id=<from the card>
  &fields=website,formatted_phone_number,international_phone_number
  &key=<your_key>
```

The Places API free tier ($200/month credit) covers **~100K requests** — a full batch run of 450 searches costs pennies.

### Without the API key

Without the key, the scraper falls back to a browser click-through approach to open each card and read the sidebar panel. This is **unreliable** — Google Maps frequently changes its layout and blocks automated browsers from seeing business details.

The tool works in either case, but **phone numbers will be empty** and **website detection is spotty** without the API key.

---

## Dashboard

Open `dashboard.html` in any browser (no server needed). 

**What it shows:**
- Total leads and segment breakdown
- Filter by city, category, or segment
- Sortable table with all fields
- Action buttons for each lead

**How to use:**
1. Run the scraper to generate a CSV file in `output/`
2. Open `dashboard.html`
3. Drag the CSV file onto the page
4. Filter by segment "Ghost — No Website" to find your best leads

---

## Lead Scoring

Each lead gets a **Lead Priority Score (0–100)** and a **segment letter**:

| Segment | Name | Description |
|---------|------|-------------|
| **A** | Ghost — No Website | No website, no social media. **Best prospects.** |
| **B** | Instagram-Only | Only Instagram presence. Easy conversion. |
| **C** | Facebook-Only | Facebook page only. Second-best prospects. |
| **D** | Social Media Both | Facebook + Instagram but no site. |
| **E** | Has Site but No Social | Has a website but no social media. Partial need. |
| **F** | Weak Site | Website exists but low quality (low score). |
| **G** | Has Site (no score) | Website exists, unclassified. |
| **H** | Feature Gap | Has a site but missing key features (booking, etc.). |
| **I** | Strong Site | Full web presence. **Lowest priority.** |

Sort by `lead_score` (descending) to prioritize: higher score = more likely to convert.

---

## Tips & Troubleshooting

### Google blocks the scraper
- Increase `slow_mo_ms` to 500-1000
- Don't run more than 100 searches per session
- Use a VPN or run from a different IP if you get persistent CAPTCHAs

### Website extraction shows "no site" for every business
Some categories genuinely have no websites (that's why we're looking for them). For Italian hospitality, the scraper attempts to click through to the place page — but Google Maps may block this in automated browsers. **Set up the Places API key** for reliable phone/website detection.

### Phone numbers are all empty
Same root cause — phone numbers are hidden in the same place as websites. The Places API (`GOOGLE_PLACES_API_KEY`) fills both fields reliably.

### Browser crashes after many searches (EPIPE error)
This is a Playwright memory issue for very long sessions. Workaround:
```bash
# Run each category individually instead of batch
python main.py --city "Torino, TO" --category "Bar"
python main.py --city "Torino, TO" --category "Ristorante"
# ... etc
```

### I want to test with US data
Change locale settings in `config.yaml`:
```yaml
scraper:
  locale: "en-US"
  timezone: "America/Chicago"
```
Or just target US cities in your config.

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
├── dashboard.html       # CSV visualizer (self-contained)
├── config.yaml          # Your configuration
├── config.example.yaml  # Documented template
├── README.md            # This file
└── output/              # Generated CSV/JSON files
```

---

## License

Internal tool — use freely for your web agency.
