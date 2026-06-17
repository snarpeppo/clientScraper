"""
clientScraper — Google Maps lead scraper.

Uses Playwright to automate Google Maps searches and extract
business listings with website status, phone, ratings, and address.
"""

import asyncio
import json
import os
import re
import time
import urllib.request
from dataclasses import dataclass, field, asdict
from typing import Callable, Optional
from urllib.parse import quote

from playwright.async_api import async_playwright, Page, Browser


# ── Data Model ──────────────────────────────────────────────────────────────

@dataclass
class BusinessLead:
    """Structured lead extracted from Google Maps."""
    business_name: str = ""
    category: str = ""
    city: str = ""
    address: str = ""
    phone: str = ""
    website: str = ""
    rating: float = 0.0
    reviews: int = 0
    has_website: bool = False
    website_is_facebook: bool = False
    website_is_instagram: bool = False
    latitude: float = 0.0
    longitude: float = 0.0
    place_id: str = ""
    lead_score: int = 0
    segment: str = ""
    contacted: bool = False

    @property
    def website_status(self) -> str:
        if not self.has_website:
            return "none"
        if self.website_is_facebook:
            return "facebook"
        if self.website_is_instagram:
            return "instagram"
        return "has_site"


# ── Scraper Class ───────────────────────────────────────────────────────────

class GoogleMapsScraper:
    """
    Scrapes Google Maps for businesses in a given category + city.

    Uses a two-phase extraction:
      Phase 1 — extract all visible card data (name, rating, phone, address)
      Phase 2 — for leads without websites, navigate to each place page to
                extract the website (hidden in cards for some categories)
    """

    # Domains that indicate a business is using social instead of a real site
    SOCIAL_DOMAINS = [
        "facebook.com", "fb.com", "instagram.com", "linktr.ee",
        "linkin.bio", "twitter.com", "x.com", "tiktok.com", "yelp.com",
    ]

    def __init__(self, headless: bool = True, slow_mo_ms: int = 300, places_api_key: str = ""):
        self.headless = headless
        self.slow_mo = slow_mo_ms
        self.places_api_key = places_api_key or os.environ.get("GOOGLE_PLACES_API_KEY", "")
        self._playwright = None
        self._browser: Optional[Browser] = None
        self._page: Optional[Page] = None

    async def __aenter__(self):
        await self.start()
        return self

    async def __aexit__(self, *args):
        await self.close()

    async def start(self):
        """Launch browser and open a new page."""
        self._playwright = await async_playwright().start()
        self._browser = await self._playwright.chromium.launch(
            headless=self.headless,
            args=[
                "--disable-blink-features=AutomationControlled",
                "--no-sandbox",
                "--disable-dev-shm-usage",
            ],
        )
        context = await self._browser.new_context(
            viewport={"width": 1400, "height": 900},
            user_agent=(
                "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/125.0.0.0 Safari/537.36"
            ),
            locale="en-US",
            timezone_id="America/Chicago",
            geolocation={"latitude": 30.2672, "longitude": -97.7431},  # Austin, TX
            permissions=["geolocation"],
        )
        # Stealth: override webdriver detection
        await context.add_init_script("""
            Object.defineProperty(navigator, 'webdriver', { get: () => false });
        """)
        self._page = await context.new_page()

    async def close(self):
        """Clean up browser resources."""
        if self._browser:
            await self._browser.close()
        if self._playwright:
            await self._playwright.stop()

    # ── Public API ──────────────────────────────────────────────────────────

    async def search(
        self,
        category: str,
        city: str,
        max_results: int = 50,
        scroll_pause_ms: int = 1500,
        max_scroll_attempts: int = 30,
        progress_callback: Optional[Callable] = None,
    ) -> list[BusinessLead]:
        """
        Search Google Maps for businesses in a category+city.

        Two-phase extraction:
          1. Extract card data (name, rating, reviews, phone, address)
          2. Click through to place pages for website extraction
        """
        query = f"{category} in {city}"
        url = f"https://www.google.com/maps/search/{quote(query)}/"

        page = self._page
        page.set_default_timeout(30000)

        if progress_callback:
            await progress_callback(f"Searching: {query}")

        # Navigate to search
        await page.goto(url, wait_until="domcontentloaded", timeout=60000)
        await asyncio.sleep(2)

        # Handle cookie/consent page if it appears
        await self._handle_consent(page)

        # Wait for results to render
        try:
            await page.wait_for_function(
                "() => document.querySelector('[role=\"feed\"]') "
                "|| document.querySelector('div.Nv2PK')",
                timeout=20000,
            )
        except Exception:
            pass

        # Scroll to load more results
        await self._scroll_results(page, pause_ms=scroll_pause_ms, max_attempts=max_scroll_attempts)

        # Extract result cards
        cards = await self._get_result_cards(page)
        if not cards:
            if progress_callback:
                await progress_callback(f"No results found for: {query}")
            return []

        total = min(len(cards), max_results)
        if progress_callback:
            await progress_callback(f"Found {total} results — extracting")

        # ── Phase 1: Extract card data (no clicking) ──
        leads = []
        for idx in range(total):
            try:
                lead = await self._extract_card_data(page, cards[idx], category, city)
                if lead and lead.business_name:
                    leads.append(lead)
                if progress_callback and idx % 5 == 0:
                    name = lead.business_name if lead else "?"
                    await progress_callback(f"  [{idx+1}/{total}] {name}")
            except Exception as e:
                if progress_callback:
                    await progress_callback(f"  [{idx+1}/{total}] Error: {e}")
                continue

        # ── Phase 2: Enrich with phone + website ──
        # Priority: Places API (reliable) → click-through (works for some layouts)
        has_api_key = bool(self.places_api_key)

        website_count = sum(1 for l in leads if l.has_website)
        missing = total - website_count
        if missing > 0 and progress_callback:
            method = "Places API" if has_api_key else "click-through (may be unreliable)"
            await progress_callback(
                f"Phase 2: enriching {missing} leads via {method}"
            )

        for idx, lead in enumerate(leads):
            if lead.has_website and lead.phone:
                continue

            # Try API first if available
            api_attempted = False
            if has_api_key:
                try:
                    api_attempted = await self._lookup_place_details(lead)
                except Exception:
                    api_attempted = True  # Prevent click-through if API was intended

            if api_attempted:
                # API handles both phone and website in one call
                if progress_callback and idx % 5 == 0:
                    parts = []
                    if lead.website: parts.append("site")
                    if lead.phone: parts.append("phone")
                    status = f"✓ {'+'.join(parts)}" if parts else "✗ no data"
                    await progress_callback(f"  [{idx+1}/{total}] {lead.business_name} → {status}")
                continue

            # Fallback: click-through (unreliable on current Google Maps layout)
            if not lead.has_website:
                try:
                    await self._extract_website_via_click(page, lead)
                    if progress_callback and idx % 3 == 0:
                        status = "✓ site" if lead.has_website else "✗ no site"
                        await progress_callback(f"  [{idx+1}/{total}] {lead.business_name} → {status}")
                except Exception as e:
                    if progress_callback:
                        await progress_callback(f"  [{idx+1}/{total}] {lead.business_name} → Error: {e}")
                    try:
                        if "maps" not in page.url.lower():
                            await page.goto(url, wait_until="domcontentloaded", timeout=30000)
                            await asyncio.sleep(1)
                            await self._handle_consent(page)
                    except Exception:
                        pass
                    continue

        return leads

    # ── Consent Handler ─────────────────────────────────────────────────────

    async def _handle_consent(self, page: Page):
        """Detect and dismiss Google's cookie/consent wall."""
        try:
            if "consent" not in page.url.lower():
                return

            # Wait for consent page to render
            await asyncio.sleep(1)

            # Try multiple selectors for the accept button
            selectors = [
                'button[aria-label*="Accept" i]',
                'button[aria-label*="Accetta" i]',
                'button:has-text("Accept all")',
                'button:has-text("Accetta tutto")',
                'button:has-text("Acceptez tout")',
                'button:has-text("Alle akzeptieren")',
                'button:has-text("Aceptar todo")',
                'button:has-text("I agree")',
                'form[action*="consent"] button',
                'div[role="dialog"] button:has-text("Accept")',
            ]

            for selector in selectors:
                try:
                    btn = await page.query_selector(selector)
                    if btn:
                        await btn.click()
                        await asyncio.sleep(2)
                        return
                except Exception:
                    continue

            # Fallback: JS click
            await page.evaluate("""
                () => {
                    const buttons = document.querySelectorAll('button, span, div[role="button"]');
                    for (const btn of buttons) {
                        const text = (btn.textContent || '').toLowerCase();
                        if (text.includes('accept all') || text.includes('accetta tutto')
                            || text.includes('i agree') || text.includes('accepter')) {
                            btn.click();
                            return;
                        }
                    }
                }
            """)
            await asyncio.sleep(2)

        except Exception:
            pass

    # ── Scrolling ───────────────────────────────────────────────────────────

    async def _scroll_results(
        self, page: Page, pause_ms: int = 1500, max_attempts: int = 30
    ):
        """Scroll the results sidebar to trigger infinite load."""
        scroll_script = """
        () => {
            const feed = document.querySelector('[role="feed"]');
            if (!feed) return false;
            const scrollable = feed.closest('div[style*="overflow"]')
                               || feed.parentElement;
            if (!scrollable) return false;
            const before = scrollable.scrollTop;
            scrollable.scrollTop = scrollable.scrollHeight;
            return scrollable.scrollTop !== before;
        }
        """
        for attempt in range(max_attempts):
            try:
                has_more = await page.evaluate(scroll_script)
                if not has_more:
                    break
                await asyncio.sleep(pause_ms / 1000)
            except Exception:
                await asyncio.sleep(1)
                break

    # ── Get Result Cards ────────────────────────────────────────────────────

    async def _get_result_cards(self, page: Page) -> list:
        """Get all business result card elements from the page."""
        try:
            # Primary: cards with role="article" and the Nv2PK class
            cards = await page.query_selector_all("div.Nv2PK")
            if cards and len(cards) > 0:
                return cards

            # Fallback: any div that contains a place link
            cards = await page.query_selector_all(
                'div[role="article"]'
            )
            if cards and len(cards) > 0:
                return cards

            return []
        except Exception:
            return []

    # ── Phase 1: Extract Card Data (no page navigation) ─────────────────────

    async def _extract_card_data(
        self, page: Page, card, category: str, city: str
    ) -> Optional[BusinessLead]:
        """Extract data visible in the search result card.

        Does NOT click or navigate — only reads from the card element.
        Returns a partial BusinessLead (without website).
        """
        lead = BusinessLead(category=category, city=city)

        # ── Business Name (from aria-label of the clickable link)
        name_link = None
        try:
            name_link = await card.query_selector("a.hfpxzc")
            if name_link:
                aria = await name_link.get_attribute("aria-label")
                if aria and aria.strip():
                    lead.business_name = aria.strip()
                href = await name_link.get_attribute("href") or ""
                coords = self._parse_coordinates_from_url(href)
                if coords:
                    lead.latitude, lead.longitude = coords
                pid = self._parse_place_id_from_url(href)
                if pid:
                    lead.place_id = pid

        except Exception:
            pass

        if not lead.business_name:
            try:
                name_el = await card.query_selector(".fontHeadlineSmall")
                if name_el:
                    lead.business_name = (await name_el.inner_text()).strip()
            except Exception:
                pass

        if not lead.business_name:
            return None

        # ── Card text for parsing ──
        card_text = ""
        try:
            card_text = await card.inner_text()
        except Exception:
            pass

        # ── Rating
        try:
            rating_el = await card.query_selector(".MW4etd")
            if rating_el:
                text = (await rating_el.inner_text()).strip().replace(",", ".")
                try:
                    lead.rating = float(text)
                except ValueError:
                    pass
        except Exception:
            pass

        # ── Reviews count
        try:
            rev_match = re.search(r"\(([\d.,]+)\s*\)", card_text)
            if rev_match:
                lead.reviews = int(rev_match.group(1).replace(",", "").replace(".", ""))
            if not lead.reviews:
                rating_el = await card.query_selector(
                    '[aria-label*="stelle" i], [aria-label*="stars" i], [aria-label*="recensioni" i]'
                )
                if rating_el:
                    aria = await rating_el.get_attribute("aria-label") or ""
                    for pat in [
                        r"\(([\d.,]+)\s*recensioni?\)",
                        r"\(([\d.,]+)\s*reviews?\)",
                        r"\(([\d.,]+)\s*\)",
                    ]:
                        m = re.search(pat, aria, re.IGNORECASE)
                        if m:
                            lead.reviews = int(
                                m.group(1).replace(",", "").replace(".", "")
                            )
                            break
        except Exception:
            pass

        # ── Phone (from card text)
        try:
            phone_match = re.search(r"(\+?\d[\d\s\-\(\)\.]{7,}\d)", card_text)
            if phone_match:
                lead.phone = phone_match.group(1).strip()
        except Exception:
            pass

        # ── Address (from card text)
        try:
            lines = [l.strip() for l in card_text.split("\n") if l.strip()]
            en_sfx = (
                r"St(?:reet)?|Ave(?:nue)?|Rd(?:oad)?|Blvd|Boulevard|Dr(?:ive)?|"
                r"Ln(?:ane)?|Ct(?:ourt)?|Way|Cir(?:cle)?|Hwy|Highway|Pkwy|Parkway|"
                r"Loop|Trail|Pl(?:ace)?|Ter(?:race)?|Sq(?:uare)?"
            )
            it_sfx = (
                r"Via|Viale|V\.le|Piazza|P\.zza|Corso|C\.so|Borgo|Largo|"
                r"Contrada|Strada|Frazione|Località|Traversa|Vicolo|Piazzale|"
                r"Rotonda|Calata|Molo"
            )
            fr_sfx = r"Rue|Boulevard|Avenue|Place|Chemin|Allée|Impasse"
            es_sfx = r"Calle|Avenida|Avda|Plaza|Paseo|Ronda|Carrera"
            de_sfx = r"Straße|Strasse|Allee|Platz|Weg|Gasse"
            all_sfx = f"{en_sfx}|{it_sfx}|{fr_sfx}|{es_sfx}|{de_sfx}"

            for line in lines:
                m = re.search(
                    rf"(?:{all_sfx})\s+.+?,\s*\d+\b", line, re.IGNORECASE
                )
                if m:
                    lead.address = re.split(
                        r'\s+(?:Aperto|Open|Closed|Chiuso|24 ore|Apre|Chiude)',
                        line[m.start() :],
                        flags=re.IGNORECASE,
                    )[0].strip()
                    lead.address = re.sub(r'[•·,]\s*$', "", lead.address)
                    break
            if not lead.address:
                for line in lines:
                    m = re.search(
                        rf"\b\d{{1,5}}\s+\w[\w\s]*?(?:{all_sfx})\b",
                        line,
                        re.IGNORECASE,
                    )
                    if m:
                        lead.address = re.split(
                            r'\s+(?:Aperto|Open|Closed|Chiuso)',
                            line[m.start() :],
                            flags=re.IGNORECASE,
                        )[0].strip()
                        lead.address = re.sub(r'[•·,]\s*$', "", lead.address)
                        break
            if not lead.address:
                for line in lines:
                    if re.search(r"\b\d{5}\b", line) or re.search(
                        r",\s*[A-Z]{2}\s*\d", line
                    ):
                        lead.address = re.split(
                            r'\s+(?:Aperto|Open|Closed|Chiuso)',
                            line,
                            flags=re.IGNORECASE,
                        )[0].strip()
                        break
        except Exception:
            pass

        return lead

    # ── Phase 2: Extract Website via Click-Through ─────────────────────────

    async def _extract_website_via_click(
        self, page: Page, lead: BusinessLead
    ):
        """Click the result card on the search results page to open the
        sidebar detail panel, then extract the website from it.

        Uses place_id to find the correct card programmatically (avoids
        ElementHandle staleness). Closes the panel after extraction.
        """
        if not lead.place_id or not lead.business_name:
            return

        # ── Close any previously-open detail panel ──
        try:
            await page.keyboard.press("Escape")
        except Exception:
            pass
        await asyncio.sleep(0.4)

        # ── Find the card index by place_id, then click it via Playwright ──
        # Re-query cards each time to avoid stale ElementHandles
        try:
            card_index = await page.evaluate("""
                (placeId) => {
                    const cards = document.querySelectorAll('div.Nv2PK');
                    for (let i = 0; i < cards.length; i++) {
                        const link = cards[i].querySelector('a.hfpxzc');
                        if (link) {
                            const href = link.getAttribute('href') || '';
                            if (href.includes(placeId)) return i;
                        }
                    }
                    return -1;
                }
            """, lead.place_id)
        except Exception:
            return

        if card_index < 0:
            return

        try:
            cards = await self._get_result_cards(page)
            if card_index >= len(cards):
                return
            card = cards[card_index]
            link = await card.query_selector("a.hfpxzc")
            if not link:
                return
            await link.scroll_into_view_if_needed()
            await asyncio.sleep(0.2)
            await link.click()
        except Exception:
            return

        # ── Wait for the detail panel to appear ──
        await asyncio.sleep(0.5)

        # Wait for a known detail-panel selector
        try:
            await page.wait_for_function(
                "() => {"
                "  const panel = document.querySelector('.m6QErb');"
                "  if (!panel) return false;"
                "  const text = panel.textContent || '';"
                "  return text.length > 100 && ("
                "    text.includes('Indicazioni') || text.includes('Directions')"
                "    || text.includes('Recensioni') || text.includes('Reviews')"
                "  );"
                "}",
                timeout=4000,
            )
        except Exception:
            pass
        await asyncio.sleep(0.3)

        # ── Extract website and phone from the sidebar detail panel ──
        try:
            details = await self._extract_details_from_panel(page)
        except Exception:
            details = {}

        website = details.get("website", "")
        phone = details.get("phone", "")

        if website:
            if not website.startswith("http"):
                website = "https://" + website
            lead.website = website
            lead.has_website = True
            lower = website.lower()
            lead.website_is_facebook = any(
                d in lower for d in ["facebook.com", "fb.com"]
            )
            lead.website_is_instagram = "instagram.com" in lower

        if phone:
            lead.phone = phone

    # ── Phase 2b: Places API Lookup (optional) ────────────────────────────

    async def _lookup_place_details(
        self, lead: BusinessLead
    ) -> bool:
        """Look up website and phone via Google Places API using place_id.

        Requires the GOOGLE_PLACES_API_KEY environment variable to be set.
        Returns True if the lookup was attempted (successful or not),
        False if no API key is available.
        """
        api_key = self.places_api_key
        if not api_key or not lead.place_id:
            return False

        fields = "website,formatted_phone_number,international_phone_number"
        url = (
            "https://maps.googleapis.com/maps/api/place/details/json"
            f"?place_id={lead.place_id}"
            f"&fields={fields}"
            f"&key={api_key}"
        )

        try:
            req = urllib.request.Request(
                url,
                headers={"User-Agent": "clientScraper/1.0"},
            )
            with urllib.request.urlopen(req, timeout=10) as resp:
                data = json.loads(resp.read().decode())

            if data.get("status") != "OK":
                return True

            result = data.get("result", {})

            # Website
            website = result.get("website", "")
            if website:
                lead.website = website
                lead.has_website = True
                lower = website.lower()
                lead.website_is_facebook = any(
                    d in lower for d in ["facebook.com", "fb.com"]
                )
                lead.website_is_instagram = "instagram.com" in lower

            # Phone (prefer international format)
            phone = result.get("international_phone_number", "") or result.get("formatted_phone_number", "")
            if phone:
                lead.phone = phone

        except Exception:
            pass

        return True

    # ── Extract Details from Sidebar Panel ────────────────────────────────

    async def _extract_details_from_panel(self, page: Page) -> dict:
        """Extract website and phone from the current page's sidebar panel.

        Returns a dict with keys 'website' and 'phone' (both str, may be empty).
        """
        result = await page.evaluate("""
            () => {
                const out = { website: '', phone: '' };

                // Helper: check if text looks like a domain
                function isDomain(t) {
                    return /^[\\w\\d\\.\\-]+\\.[\\w]{2,}(\\/[^\\s]*)?$/.test(t);
                }
                // Helper: check if text looks like a phone number
                function isPhone(t) {
                    // Italian: +39 011 123 4567, 011 123 4567, +39 333 123 4567
                    // International: +1 512 555 0142, (512) 555-0142
                    return /(\\+?\\d[\\d\\s\\-\\(\\)\\.]{7,}\\d)/.test(t);
                }

                // Get the detail panel content
                const panel = document.querySelector('.m6QErb');
                if (!panel) return out;
                const panelText = panel.textContent || '';

                // ── WEBSITE STRATEGIES ──

                // W1: <a> tag containing the link icon (\\ue80b) — most common in sidebar
                const anchors = panel.querySelectorAll('a');
                for (const a of anchors) {
                    if ((a.textContent || '').includes('\\ue80b')) {
                        let href = a.getAttribute('href') || '';
                        if (href && href.startsWith('http') && !href.includes('google')) {
                            out.website = href;
                            break;
                        }
                        // Maybe href is relative, extract domain from text
                        const m = (a.textContent || '').match(/[\\w\\d\\.\\-]+\\.[\\w]{2,}(\\/[^\\s]*)?/);
                        if (m) { out.website = m[0]; break; }
                    }
                }

                // W2: Find by link icon in span → URL in sibling/child div
                if (!out.website) {
                    const spans = panel.querySelectorAll('span');
                    for (const span of spans) {
                        if (span.textContent.includes('\\ue80b')) {
                            let parent = span.parentElement;
                            for (let d = 0; d < 5; d++) {
                                if (!parent) break;
                                const texts = parent.querySelectorAll('.Io6YTe, .fontBodyMedium, div');
                                for (const el of texts) {
                                    const t = (el.textContent || '').trim();
                                    if (t && t.length > 2 && !t.includes('\\ue80b')
                                        && !t.includes('Sito web') && !t.includes('Website')
                                        && isDomain(t)) {
                                        out.website = t;
                                        break;
                                    }
                                }
                                if (out.website) break;
                                parent = parent.parentElement;
                            }
                        }
                        if (out.website) break;
                    }
                }

                // W3: "Sito web" / "Website" label → adjacent text
                if (!out.website) {
                    const els = panel.querySelectorAll('div, span, a');
                    for (const el of els) {
                        const t = (el.textContent || '').trim().toLowerCase();
                        if (t === 'sito web' || t === 'website') {
                            let next = el.nextElementSibling;
                            if (next) {
                                const nt = (next.textContent || '').trim();
                                if (nt && isDomain(nt)) { out.website = nt; break; }
                            }
                            let p = el.parentElement;
                            if (p) {
                                const kids = p.querySelectorAll('div, span, a');
                                for (const kid of kids) {
                                    const kt = (kid.textContent || '').trim().toLowerCase();
                                    if (kt !== t && isDomain(kt)) { out.website = kt; break; }
                                }
                            }
                        }
                        if (out.website) break;
                    }
                }

                // W4: First non-Google http link in panel
                if (!out.website) {
                    for (const a of anchors) {
                        const href = a.getAttribute('href') || '';
                        if (href.startsWith('http') && !href.includes('google')
                            && !href.includes('gstatic') && !href.includes('googleapis')) {
                            out.website = href;
                            break;
                        }
                    }
                }

                // ── PHONE STRATEGIES ──

                // P1: <a href="tel:..."> — most reliable
                for (const a of anchors) {
                    const href = a.getAttribute('href') || '';
                    if (href.startsWith('tel:')) {
                        // Decode URL-encoded characters and strip tel: prefix
                        let num = decodeURIComponent(href.substring(4));
                        // Keep only digits, +, spaces, dashes, parens
                        num = num.replace(/[^\\d+\\s\\-\\(\\)]/g, '').trim();
                        if (num && isPhone(num)) { out.phone = num; break; }
                    }
                }

                // P2: Find by phone icon (\\ue0b0 = phone, \\ue61c = call)
                if (!out.phone) {
                    const phoneIcons = ['\\ue0b0', '\\ue61c', '\\ue325'];
                    for (const icon of phoneIcons) {
                        const spans = panel.querySelectorAll('span');
                        for (const span of spans) {
                            if (span.textContent.includes(icon)) {
                                let parent = span.parentElement;
                                for (let d = 0; d < 5; d++) {
                                    if (!parent) break;
                                    const texts = parent.querySelectorAll('.Io6YTe, .fontBodyMedium, div');
                                    for (const el of texts) {
                                        const t = (el.textContent || '').trim();
                                        if (t && t.length > 3 && !t.includes('\\ue')
                                            && !t.includes('Telefono') && !t.includes('Phone')
                                            && isPhone(t)) {
                                            out.phone = t;
                                            break;
                                        }
                                    }
                                    if (out.phone) break;
                                    parent = parent.parentElement;
                                }
                            }
                            if (out.phone) break;
                        }
                        if (out.phone) break;
                    }
                }

                // P3: Scan panel text for Italian phone patterns
                if (!out.phone) {
                    // Italian mobile: +39 3xx... or 3xx...
                    const itMobile = panelText.match(/(\\+39\\s*3\\d{2}\\s*\\d{6,7})/);
                    if (itMobile) { out.phone = itMobile[1].trim(); }
                    else {
                        // Italian landline: 011, 02, 06, etc. + 7-8 digits
                        const itLandline = panelText.match(/(\\+39\\s*0\\d{2,4}\\s*\\d{5,8})/);
                        if (itLandline) { out.phone = itLandline[1].trim(); }
                        else {
                            // Generic: any phone-like string in the panel
                            const generic = panelText.match(/(\\+?\\d[\\d\\s\\-\\(\\)\\.]{7,}\\d)/);
                            if (generic) { out.phone = generic[1].trim(); }
                        }
                    }
                }

                return out;
            }
        """)

        return result

    # ── URL Parsers ─────────────────────────────────────────────────────────

    def _parse_coordinates_from_url(self, url: str) -> Optional[tuple]:
        """Extract lat/lng from a Google Maps URL."""
        # Pattern: !3d30.3578911!4d-97.7482485
        match = re.search(r'!3d([-\d.]+)!4d([-\d.]+)', url)
        if match:
            return (float(match.group(1)), float(match.group(2)))

        # Pattern: @30.3578911,-97.7482485
        match = re.search(r'@([-\d.]+),([-\d.]+)', url)
        if match:
            return (float(match.group(1)), float(match.group(2)))

        return None

    def _parse_place_id_from_url(self, url: str) -> str:
        """Extract Google Place ID from URL if present.

        Google Maps URLs contain multiple ID formats:
        - !19sChIJ... — the real Place API ID (what we need)
        - !1s0x...:0x... — internal Maps ID (not useful for Places API)
        """
        # Priority 1: !19s prefix (real Place API ID)
        match = re.search(r'!19s([a-zA-Z0-9_-]+)', url)
        if match:
            return match.group(1)

        # Priority 2: /place/... URL path (second path component after /place/)
        match = re.search(r'/place/([^/]+)/', url)
        if match:
            return match.group(1)

        return ""


# ── Convenience runner ──────────────────────────────────────────────────────

async def run_search(
    category: str,
    city: str,
    max_results: int = 50,
    headless: bool = True,
    slow_mo_ms: int = 300,
    progress_callback: Optional[Callable] = None,
    places_api_key: str = "",
) -> list[BusinessLead]:
    """Run a single search and return leads."""
    async with GoogleMapsScraper(headless=headless, slow_mo_ms=slow_mo_ms, places_api_key=places_api_key) as scraper:
        return await scraper.search(
            category=category,
            city=city,
            max_results=max_results,
            progress_callback=progress_callback,
        )
