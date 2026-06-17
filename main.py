#!/usr/bin/env python3
"""
clientScraper — Web Agency Lead Generation Tool.

Scrapes Google Maps for businesses that need websites, scores them,
and exports a prioritized list to CSV.

Usage:
    python main.py --city "Austin, TX" --category plumbers
    python main.py --config config.yaml
    python main.py --city "Austin, TX" --category plumbers --max 100 --visible
"""

import argparse
import asyncio
import csv
import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path

import yaml

from scraper import GoogleMapsScraper, run_search
from scorer import process_leads, SEGMENTS


# ── Config Loading ──────────────────────────────────────────────────────────

def load_config(path: str = "config.yaml") -> dict:
    """Load YAML config file."""
    config_path = Path(path)
    if not config_path.exists():
        return {"cities": [], "categories": [], "scraper": {}, "output": {}}
    with open(config_path) as f:
        return yaml.safe_load(f) or {}


# ── Progress display ───────────────────────────────────────────────────────

async def print_progress(msg: str):
    """Simple progress callback that prints to stderr."""
    print(f"  {msg}", file=sys.stderr)


# ── CSV Export ──────────────────────────────────────────────────────────────

def export_csv(leads: list, output_dir: str = "output"):
    """Export leads to timestamped CSV file."""
    os.makedirs(output_dir, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    filepath = Path(output_dir) / f"leads_{timestamp}.csv"

    fieldnames = [
        "lead_score", "segment", "business_name", "category", "city",
        "address", "phone", "website", "website_status",
        "rating", "reviews", "latitude", "longitude", "place_id",
        "contacted",
    ]

    with open(filepath, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for lead in leads:
            row = {
                "lead_score": lead.lead_score,
                "segment": f"{lead.segment} — {SEGMENTS.get(lead.segment, {}).get('name', '')}",
                "business_name": lead.business_name,
                "category": lead.category,
                "city": lead.city,
                "address": lead.address,
                "phone": lead.phone,
                "website": lead.website,
                "website_status": lead.website_status,
                "rating": lead.rating,
                "reviews": lead.reviews,
                "latitude": lead.latitude,
                "longitude": lead.longitude,
                "place_id": lead.place_id,
                "contacted": "",
            }
            writer.writerow(row)

    print(f"\n📁 Exported {len(leads)} leads to {filepath}", file=sys.stderr)
    return filepath


def export_json(leads: list, output_dir: str = "output"):
    """Export leads to timestamped JSON file."""
    os.makedirs(output_dir, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    filepath = Path(output_dir) / f"leads_{timestamp}.json"

    data = []
    for lead in leads:
        data.append({
            "lead_score": lead.lead_score,
            "segment": lead.segment,
            "segment_label": SEGMENTS.get(lead.segment, {}).get("name", ""),
            "business_name": lead.business_name,
            "category": lead.category,
            "city": lead.city,
            "address": lead.address,
            "phone": lead.phone,
            "website": lead.website,
            "website_status": lead.website_status,
            "rating": lead.rating,
            "reviews": lead.reviews,
            "latitude": lead.latitude,
            "longitude": lead.longitude,
            "place_id": lead.place_id,
        })

    with open(filepath, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)

    print(f"\n📁 Exported {len(leads)} leads to {filepath}", file=sys.stderr)
    return filepath


# ── Summary ─────────────────────────────────────────────────────────────────

def print_summary(leads: list):
    """Print a summary of results to stderr."""
    total = len(leads)
    segments = {}
    for lead in leads:
        seg = lead.segment
        segments[seg] = segments.get(seg, 0) + 1

    print(f"\n{'='*50}", file=sys.stderr)
    print(f"  RESULTS SUMMARY", file=sys.stderr)
    print(f"{'='*50}", file=sys.stderr)
    print(f"  Total leads: {total}", file=sys.stderr)
    print(f"  Top score:   {max(l.lead_score for l in leads) if leads else 0}", file=sys.stderr)
    print(f"  Avg score:   {sum(l.lead_score for l in leads) // total if total else 0}", file=sys.stderr)
    print(f"\n  Segment breakdown:", file=sys.stderr)
    for seg_letter in sorted(segments.keys(), key=lambda s: SEGMENTS.get(s, {}).get("priority", 99)):
        label = SEGMENTS.get(seg_letter, {}).get("name", seg_letter)
        count = segments[seg_letter]
        bar = "█" * count if count <= 30 else "█" * 30 + "..."
        print(f"    {seg_letter}: {label:40s} {count:3d} {bar}", file=sys.stderr)
    print(f"\n  🔥 HOT LEADS (score >= 90):", file=sys.stderr)
    hot = [l for l in leads if l.lead_score >= 90]
    for lead in hot[:10]:
        print(f"    {lead.lead_score:3d} | {lead.business_name:30s} | {lead.phone:15s} | {lead.city}", file=sys.stderr)
    if len(hot) > 10:
        print(f"    ... and {len(hot) - 10} more", file=sys.stderr)
    if not hot:
        print(f"    (none)", file=sys.stderr)
    # Suggest API key if phone/website enrichment was limited
    _has_key = bool(os.environ.get("GOOGLE_PLACES_API_KEY", ""))
    if not _has_key:
        try:
            with open("config.yaml") as _f:
                _cfg = yaml.safe_load(_f) or {}
            _has_key = bool(_cfg.get("places_api_key", ""))
        except Exception:
            pass
    if not _has_key:
        print(f"\n  💡 Tip: Add your Google Places API key to config.yaml", file=sys.stderr)
        print(f"     to get phone numbers and websites reliably.", file=sys.stderr)
        print(f"     Get a free key: https://console.cloud.google.com/apis/credentials", file=sys.stderr)
    print(f"{'='*50}\n", file=sys.stderr)


# ── API Key Resolution ──────────────────────────────────────────────────────

def _resolve_api_key() -> str:
    """Return Places API key from config.yaml, then env var."""
    try:
        with open("config.yaml") as f:
            cfg = yaml.safe_load(f) or {}
        key = cfg.get("places_api_key", "")
        if key and key.strip():
            return key.strip()
    except (FileNotFoundError, yaml.YAMLError):
        pass
    return os.environ.get("GOOGLE_PLACES_API_KEY", "")


# ── Single Search ───────────────────────────────────────────────────────────

async def run_single_search(
    city: str,
    category: str,
    max_results: int,
    headless: bool,
    slow_mo: int,
    output_format: str,
    output_dir: str,
):
    """Run one search and export results."""
    print(f"\n{'─'*50}", file=sys.stderr)
    print(f"  Searching: {category} in {city}", file=sys.stderr)
    print(f"{'─'*50}", file=sys.stderr)

    leads = await run_search(
        category=category,
        city=city,
        max_results=max_results,
        headless=headless,
        slow_mo_ms=slow_mo,
        progress_callback=print_progress,
        places_api_key=_resolve_api_key(),
    )

    if not leads:
        print(f"  ⚠ No leads found for {category} in {city}", file=sys.stderr)
        return []

    # Score and classify
    leads = process_leads(leads)
    print_summary(leads)

    # Export
    if output_format == "json":
        export_json(leads, output_dir)
    else:
        export_csv(leads, output_dir)

    return leads


# ── Batch Search from Config ────────────────────────────────────────────────

async def run_batch_search(config: dict, args):
    """Run searches for all city+category combinations in config."""
    cities = config.get("cities", [])
    categories = config.get("categories", [])
    scraper_cfg = config.get("scraper", {})
    output_cfg = config.get("output", {})

    if not cities or not categories:
        print("❌ No cities or categories in config. Edit config.yaml first.", file=sys.stderr)
        return

    max_results = scraper_cfg.get("max_results_per_search", args.max)
    headless = scraper_cfg.get("headless", not args.visible)
    slow_mo = scraper_cfg.get("slow_mo_ms", args.slow_mo)
    output_format = output_cfg.get("format", args.format)
    output_dir = output_cfg.get("dir", args.output_dir)
    places_api_key = config.get("places_api_key", "") or _resolve_api_key()

    all_leads = []
    total_searches = len(cities) * len(categories)
    search_count = 0

    print(f"\n{'='*50}", file=sys.stderr)
    print(f"  BATCH SEARCH: {len(cities)} cities × {len(categories)} categories", file=sys.stderr)
    print(f"  Total searches: {total_searches}", file=sys.stderr)
    if places_api_key:
        print(f"  Places API: enabled", file=sys.stderr)
    print(f"{'='*50}\n", file=sys.stderr)

    async with GoogleMapsScraper(headless=headless, slow_mo_ms=slow_mo, places_api_key=places_api_key) as scraper:
        for city in cities:
            for category in categories:
                search_count += 1
                print(f"\n{'─'*50}", file=sys.stderr)
                print(f"  [{search_count}/{total_searches}] {category} in {city}", file=sys.stderr)
                print(f"{'─'*50}", file=sys.stderr)

                try:
                    leads = await scraper.search(
                        category=category,
                        city=city,
                        max_results=max_results,
                        progress_callback=print_progress,
                    )
                    if leads:
                        leads = process_leads(leads)
                        all_leads.extend(leads)
                        print(f"  ✓ {len(leads)} leads found", file=sys.stderr)
                    else:
                        print(f"  ⚠ No leads", file=sys.stderr)
                except Exception as e:
                    print(f"  ❌ Error: {e}", file=sys.stderr)
                    continue

    # Deduplicate by business name + city
    seen = set()
    unique_leads = []
    for lead in all_leads:
        key = (lead.business_name.lower().strip(), lead.city)
        if key not in seen:
            seen.add(key)
            unique_leads.append(lead)

    # Global scoring and sort
    unique_leads = process_leads(unique_leads)

    print(f"\n{'='*50}", file=sys.stderr)
    print(f"  BATCH COMPLETE", file=sys.stderr)
    print(f"  Total raw leads: {len(all_leads)}", file=sys.stderr)
    print(f"  Unique leads:    {len(unique_leads)}", file=sys.stderr)
    print(f"{'='*50}", file=sys.stderr)

    print_summary(unique_leads)

    if output_format == "json":
        export_json(unique_leads, output_dir)
    else:
        export_csv(unique_leads, output_dir)

    return unique_leads


# ── CLI ─────────────────────────────────────────────────────────────────────

def parse_args():
    parser = argparse.ArgumentParser(
        description="clientScraper — Find businesses that need websites.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # Quick single search:
  python main.py --city "Austin, TX" --category plumbers

  # Watch the browser work (not headless):
  python main.py --city "Austin, TX" --category hvac --visible

  # Get more results per search:
  python main.py --city "Austin, TX" --category "cleaning services" --max 100

  # Run all cities + categories from config.yaml:
  python main.py --config config.yaml

  # Batch with custom config file:
  python main.py --config my-targets.yaml
        """,
    )

    # Search mode: either single or batch
    parser.add_argument("--city", help="City to search (e.g. 'Austin, TX')")
    parser.add_argument("--category", help="Business category (e.g. 'plumbers')")
    parser.add_argument("--config", help="YAML config file for batch mode")

    # Scraper options
    parser.add_argument("--max", type=int, default=50, help="Max results per search (default: 50)")
    parser.add_argument("--visible", action="store_true", help="Show the browser (not headless)")
    parser.add_argument("--slow-mo", type=int, default=300, help="Delay between actions in ms (default: 300)")

    # Output options
    parser.add_argument("--format", choices=["csv", "json"], default="csv", help="Output format (default: csv)")
    parser.add_argument("--output-dir", default="output", help="Output directory (default: output/)")

    return parser.parse_args()


def main():
    args = parse_args()

    if args.config:
        # Batch mode from config file
        config = load_config(args.config)
        asyncio.run(run_batch_search(config, args))
    elif args.city and args.category:
        # Single search mode
        asyncio.run(run_single_search(
            city=args.city,
            category=args.category,
            max_results=args.max,
            headless=not args.visible,
            slow_mo=args.slow_mo,
            output_format=args.format,
            output_dir=args.output_dir,
        ))
    else:
        print("❌ Provide either --city + --category for a single search, or --config for batch mode.", file=sys.stderr)
        print("   See --help for examples.", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
