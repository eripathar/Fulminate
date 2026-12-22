from __future__ import annotations

import asyncio
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Awaitable, Callable, Dict, List, Optional, Set, Tuple

from loguru import logger
from playwright.async_api import Page, TimeoutError as PlaywrightTimeoutError

from Application.browser_core.client_profile_store import (
    ProfileCaptureModal,
    ensure_profile_layout,
    filter_periods_before_registration,
    get_store_profile_on_first_login_setting,
    load_profile_snapshot,
    registration_date_from_snapshot,
    save_profile_snapshot,
)
from Application.browser_core.client_profile_photos import save_verified_contact_photos
from Application.browser_core.popup import dismiss_portal_popups
from Application.path_layout import client_photo_path, client_profile_path, profile_dir
from Application.processing.download_io import save_playwright_download


def _trace_md(message: str) -> None:
    try:
        from Application.mdlog import log_md

        log_md("info", message)
    except Exception:
        pass


def _safe_filename_token(value: str) -> str:
    token = re.sub(r"[^A-Za-z0-9._-]+", "_", str(value or "").strip())
    token = token.strip("._-")
    return token or "registration_certificate"


def _next_profile_pdf_path(target_dir: Path, suggested_filename: str) -> Path:
    base_name = _safe_filename_token(Path(suggested_filename or "registration_certificate").stem)
    stamp = datetime.now().strftime("%Y%m%d")
    suffix = Path(suggested_filename or "").suffix or ".pdf"
    if str(suffix).lower() != ".pdf":
        suffix = ".pdf"
    counter = 1
    while True:
        candidate = target_dir / f"{base_name}_{stamp}_{counter:03d}{suffix}"
        if not candidate.exists():
            return candidate
        counter += 1


def _extract_profile_photo_from_pdf(pdf_path: Path, output_path: Path) -> bool:
    try:
        import io

        import pdfplumber
        from PIL import Image
    except Exception:
        return False

    people_section_keywords = {
        "details",
        "proprietor",
        "partner",
        "director",
        "karta",
        "authorized",
        "signatory",
        "person",
        "promoter",
    }
    best_bytes: Optional[bytes] = None
    fallback_bytes: Optional[bytes] = None

    def _find_people_section_anchor_bottom(page: Any) -> Optional[float]:
        try:
            words = page.extract_words() or []
        except Exception:
            return None
        matches = []
        for word in words:
            text = str(word.get("text") or "").strip().lower()
            if any(keyword in text for keyword in people_section_keywords):
                matches.append(word)
        if not matches:
            return None
        details_matches = [word for word in matches if "details" in str(word.get("text") or "").strip().lower()]
        proprietor_matches = [word for word in matches if "proprietor" in str(word.get("text") or "").strip().lower()]
        seed = details_matches + proprietor_matches if (details_matches or proprietor_matches) else matches[:2]
        row_top = min(float(word.get("top") or 0.0) for word in seed)
        row_words = [word for word in words if abs(float(word.get("top") or 0.0) - row_top) <= 3.5]
        if row_words:
            return max(float(word.get("bottom") or 0.0) for word in row_words)
        return max(float(word.get("bottom") or 0.0) for word in seed)

    try:
        with pdfplumber.open(str(pdf_path)) as pdf:
            for page in pdf.pages[:3]:
                anchor_bottom = _find_people_section_anchor_bottom(page)
                for image in page.images:
                    srcsize = image.get("srcsize") or ()
                    if len(srcsize) != 2:
                        continue
                    width, height = int(srcsize[0]), int(srcsize[1])
                    if min(width, height) < 80:
                        continue
                    stream = image.get("stream")
                    if stream is None:
                        continue
                    raw = stream.get_data()
                    try:
                        candidate = Image.open(io.BytesIO(raw))
                    except Exception:
                        continue
                    if (candidate.format or "").upper() != "JPEG":
                        continue
                    top = float(image.get("top") or 0.0)
                    if top < 120:
                        continue
                    ratio = width / max(height, 1)
                    if ratio > 1.2:
                        continue
                    if fallback_bytes is None:
                        fallback_bytes = raw
                    if anchor_bottom is not None and top > anchor_bottom:
                        best_bytes = raw
                        break
                if best_bytes:
                    break
    except Exception:
        return False

    if not best_bytes:
        best_bytes = fallback_bytes

    if not best_bytes:
        return False

    try:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_bytes(best_bytes)
        return output_path.exists() and output_path.stat().st_size > 0
    except Exception:
        return False


async def _wait_portal_settle(page: Optional[Page], *, networkidle_timeout_ms: int = 5000) -> None:
    if not page:
        return
    try:
        await page.wait_for_load_state("networkidle", timeout=networkidle_timeout_ms)
    except Exception as net_err:
        logger.debug(f"Profile page networkidle fallback: {net_err}")
        try:
            await page.wait_for_load_state("domcontentloaded", timeout=4000)
        except Exception as dom_err:
            logger.debug(f"Profile page domcontentloaded fallback: {dom_err}")
    await asyncio.sleep(0.6)


class ProfileCapture:
    def __init__(
        self,
        *,
        page: Optional[Page],
        download_dir: Path,
        gstin: Optional[str],
        gstin_folder: Optional[str],
        business_name: str,
        profile_capture_notify_callback: Optional[Callable[[str], None]],
        profile_capture_attempted_gstins: Set[str],
        profile_capture_lock: Optional[asyncio.Lock] = None,
        settings_path: Path,
        extract_cookies_fn: Callable[[], Awaitable[dict]],
        navigate_to_gst_portal_fn: Callable[[], Awaitable[None]],
        last_profile_capture_error: str = "",
    ) -> None:
        self.page = page
        self.download_dir = Path(download_dir)
        self.gstin = gstin
        self.gstin_folder = gstin_folder
        self.business_name = business_name
        self.profile_capture_notify_callback = profile_capture_notify_callback
        self.profile_capture_attempted_gstins = profile_capture_attempted_gstins
        # Use the provided shared lock, or fall back to a local one (non-shared but still safe)
        self._profile_capture_lock: asyncio.Lock = profile_capture_lock or asyncio.Lock()
        self.settings_path = settings_path
        self.extract_cookies_fn = extract_cookies_fn
        self.navigate_to_gst_portal_fn = navigate_to_gst_portal_fn
        self._last_profile_capture_error = last_profile_capture_error
        self._automation_active_count: int = 0

    def _client_folder_path(self) -> Optional[Path]:
        folder = self.gstin_folder or self.gstin
        if not folder:
            return None
        target = self.download_dir / str(folder)
        target.mkdir(parents=True, exist_ok=True)
        ensure_profile_layout(target)
        return target

    async def download_registration_certificate(self, modal: Optional[ProfileCaptureModal] = None) -> Path:
        if not self.page:
            raise RuntimeError("Registration certificate download requires an active page")

        target_dir = self._client_folder_path()
        if not target_dir:
            raise RuntimeError("Could not resolve client folder path")
        profile_root = profile_dir(self.download_dir, str(self.gstin_folder or self.gstin or "").strip())
        profile_root.mkdir(parents=True, exist_ok=True)

        opened = await self._navigate_to_my_profile()
        if not opened:
            hint = (self._last_profile_capture_error or "").strip()
            if hint:
                raise RuntimeError(f"Could not open My Profile page for certificate download [{hint}]")
            raise RuntimeError("Could not open My Profile page for certificate download")

        if modal:
            modal.status("Downloading registration certificate...")

        link = self.page.get_by_role(
            "link",
            name=re.compile(r"my\s*registration\s*certificate", re.IGNORECASE),
        ).first
        if await link.count() <= 0:
            link = self.page.locator("a:has-text('My Registration Certificate')").first
        if await link.count() <= 0:
            raise RuntimeError("My Registration Certificate link was not found on My Profile page")

        self._automation_active_count += 1
        try:
            async with self.page.expect_download(timeout=60_000) as download_info:
                await link.click(timeout=10_000)
            download = await download_info.value
        finally:
            self._automation_active_count = max(0, self._automation_active_count - 1)

        suggested = str(getattr(download, "suggested_filename", "") or "").strip()
        save_path = _next_profile_pdf_path(profile_root, suggested or "registration_certificate.pdf")
        await save_playwright_download(download, save_path, page=self.page)
        photo_path = client_photo_path(self.download_dir, str(self.gstin_folder or self.gstin or "").strip())
        profile = load_profile_snapshot(self._client_folder_path() or Path())
        contacts = profile.get("contacts", {}).get("promoters_partners", []) if isinstance(profile, dict) else []
        if isinstance(contacts, list):
            save_verified_contact_photos(save_path, self.download_dir, str(self.gstin_folder or self.gstin or "").strip(), contacts)
        if not _extract_profile_photo_from_pdf(save_path, photo_path):
            logger.warning(f"Registration certificate saved but photo extraction failed from {save_path.name} — continuing")
        if modal:
            modal.detail(f"Registration certificate saved: {save_path.name}")
        _trace_md(f"Profile sync: registration certificate saved to {save_path}")
        return save_path

    async def _click_first(self, selectors: List[str], *, timeout: int = 3000) -> bool:
        if not self.page:
            return False
        await dismiss_portal_popups(self.page)
        for selector in selectors:
            try:
                loc = self.page.locator(selector).first
                if await loc.count() > 0 and await loc.is_visible(timeout=500):
                    await loc.click(timeout=timeout)
                    await _wait_portal_settle(self.page)
                    return True
            except Exception:
                continue
        return False

    async def _wait_for_tab_content(self, keywords: List[str], timeout: int = 1800) -> bool:
        if not self.page:
            return False
        end = asyncio.get_event_loop().time() + (timeout / 1000.0)
        try:
            while asyncio.get_event_loop().time() < end:
                try:
                    tcount = await self.page.locator("table:visible").count()
                    if tcount > 0:
                        return True
                except Exception:
                    pass
                try:
                    body = await self.page.locator("body").inner_text()
                except Exception:
                    body = ""
                text = (body or "").lower()
                if any(k.lower() in text for k in keywords):
                    return True
                if "no record found" in text or "no records" in text or "no record" in text:
                    return True
                await asyncio.sleep(0.35)
        except Exception:
            return False
        return False

    async def _navigate_to_my_profile(self) -> bool:
        if not self.page:
            return False
        self._last_profile_capture_error = ""
        await dismiss_portal_popups(self.page)
        _trace_md("Profile sync: opening My Profile page")

        def _is_profile_url(url: str) -> bool:
            u = (url or "").lower()
            return "myprofile" in u or "/registration/userprofile" in u

        if _is_profile_url(self.page.url or ""):
            return True

        await self._click_first(
            [
                "a.dropdown-toggle:has-text('')",
                "a:has-text(''):has-text('')",
                "a:has-text('')",
                "li.dropdown a.dropdown-toggle",
                "a.dropdown-toggle",
                "text=",
            ],
            timeout=2000,
        )

        profile_locators = [
            self.page.get_by_role("link", name=re.compile(r"^my\s*profile$", re.IGNORECASE)).first,
            self.page.locator("a:has-text('My Profile')").first,
            self.page.locator("a[href*='myprofile']").first,
        ]
        for link in profile_locators:
            try:
                if await link.count() <= 0:
                    continue
                popup = None
                try:
                    async with self.page.expect_popup(timeout=1800) as popup_info:
                        await link.click(force=True, timeout=5000)
                    popup = await popup_info.value
                except PlaywrightTimeoutError:
                    pass

                if popup:
                    self.page = popup
                await _wait_portal_settle(self.page)
                if _is_profile_url(self.page.url or ""):
                    return True
            except Exception:
                continue

        try:
            scripted = await self.page.evaluate(
                """
                () => {
                  const links = Array.from(document.querySelectorAll('a[href*="myprofile"], a'));
                  const target = links.find((a) => {
                    const txt = (a.textContent || '').toLowerCase();
                    const href = (a.getAttribute('href') || '').toLowerCase();
                    return txt.includes('my profile') || href.includes('myprofile');
                  });
                  if (!target) return false;
                  target.dispatchEvent(new MouseEvent('click', {bubbles:true, cancelable:true, view:window}));
                  return true;
                }
                """
            )
            if scripted:
                await _wait_portal_settle(self.page)
                if _is_profile_url(self.page.url or ""):
                    return True
        except Exception:
            pass

        for sel in [
            "li.dropdown:has(a[href*='myprofile']) > a",
            "li.dropdown:has(a[href*='myprofile']) a.dropdown-toggle",
        ]:
            try:
                toggle = self.page.locator(sel).first
                if await toggle.count() > 0:
                    await toggle.click(timeout=2000)
                    await self.page.wait_for_timeout(400)
                    break
            except Exception:
                continue

        ok = await self._click_first(["a:has-text('My Profile')", "text=My Profile", "a[href*='myprofile']"], timeout=5000)
        if ok:
            await _wait_portal_settle(self.page)
        final_ok = _is_profile_url(self.page.url or "")
        if not final_ok:
            try:
                link_count = await self.page.locator("a[href*='myprofile'], a:has-text('My Profile')").count()
            except Exception:
                link_count = -1
            safe_url = str(self.page.url or "").split("?")[0]
            self._last_profile_capture_error = f"myprofile_open_failed(url={safe_url}, links={link_count})"
            _trace_md(f"Profile sync: My Profile open failed ({self._last_profile_capture_error})")
        else:
            _trace_md("Profile sync: My Profile page opened")
        return final_ok

    async def _extract_profile_labels(self, labels: List[str]) -> dict:
        if not self.page:
            return {}
        try:
            return await self.page.evaluate(
                r"""
                (labels) => {
                    const out = {};
                    const clean = (s) => (s || '').replace(/\s+/g, ' ').trim();
                    const norm = (s) => clean(s).toLowerCase().replace(/[\s/:?#\-]+/g, ' ').trim();

                    const aliases = {
                        'gstin uin temporary id': [
                            'gstin uin temporary id',
                            'gstin uin',
                            'gstin'
                        ],
                        'legal name of business': ['legal name of business', 'legal name'],
                        'trade name': ['trade name'],
                        'centre jurisdiction': ['centre jurisdiction', 'center jurisdiction'],
                        'state jurisdiction': ['state jurisdiction'],
                        'date of registration': [
                            'date of registration',
                            'registration date',
                            'effective date of registration'
                        ],
                        'constitution of business': ['constitution of business'],
                        'taxpayer type': ['taxpayer type'],
                        'gstin uin temporary id status': [
                            'gstin uin temporary id status',
                            'gstin uin status',
                            'gstin status',
                            'status'
                        ],
                        'compliance rating': ['compliance rating'],
                        'field visit conducted': ['field visit conducted', 'field visit conducted ?']
                    };

                    const canonicalKey = (raw) => {
                        const n = norm(raw);
                        for (const [canonical, keys] of Object.entries(aliases)) {
                            if (keys.some((k) => n === k)) return canonical;
                        }
                        return null;
                    };

                    const noisyHints = [
                        'gstin uin temporary id',
                        'legal name of business',
                        'trade name',
                        'centre jurisdiction',
                        'state jurisdiction',
                        'date of registration',
                        'constitution of business',
                        'taxpayer type',
                        'compliance rating',
                        'field visit conducted'
                    ];

                    const sanitizeValue = (k, raw) => {
                        let vv = clean(raw);
                        if (!vv) return null;
                        const nvv = norm(vv);
                        const hintCount = noisyHints.filter((h) => nvv.includes(h)).length;
                        if (hintCount >= 2 && k !== 'centre jurisdiction' && k !== 'state jurisdiction') {
                            return null;
                        }

                        if (k === 'gstin uin temporary id') {
                            const m = vv.match(/\b[0-9A-Z]{15}\b/);
                            return m ? m[0] : null;
                        }
                        if (k === 'date of registration') {
                            const m = vv.match(/\b\d{2}\/\d{2}\/\d{4}\b/);
                            return m ? m[0] : null;
                        }
                        if (k === 'taxpayer type') {
                            const m = vv.match(/\b(Regular|Composition|Casual|SEZ|ISD|TDS|TCS|UIN)\b/i);
                            return m ? m[1] : (vv.length <= 80 ? vv : null);
                        }
                        if (k === 'constitution of business') {
                            vv = vv.split(/taxpayer\s*type/i)[0].trim();
                            return vv && vv.length <= 120 ? vv : null;
                        }
                        if (k === 'gstin uin temporary id status') {
                            const m = vv.match(/\b(Active|Inactive|Cancelled|Suspended|Provisional)\b/i);
                            return m ? m[1] : (vv.length <= 80 ? vv : null);
                        }
                        if (k === 'compliance rating') {
                            const m = vv.match(/\b(NA|N\/A|Not Available|\d+(?:\.\d+)?)\b/i);
                            return m ? m[1] : (vv.length <= 60 ? vv : null);
                        }
                        if (k === 'field visit conducted') {
                            const m = vv.match(/\b(Yes|No)\b/i);
                            return m ? m[1] : null;
                        }
                        if ((k === 'legal name of business' || k === 'trade name') && vv.length > 140) {
                            return null;
                        }
                        return vv;
                    };

                    const valueByCanonical = {};
                    const setIfBetter = (k, v) => {
                        if (!k || !v) return;
                        const sv = sanitizeValue(k, v);
                        if (!sv) return;
                        const prev = valueByCanonical[k];
                        if (!prev) valueByCanonical[k] = sv;
                    };

                    const roots = Array.from(document.querySelectorAll('[role="tabpanel"], .tab-pane, .panel-body, .panel')).slice(0, 12);
                    roots.push(document.body);

                    for (const root of roots) {
                        const pairBlocks = Array.from(root.querySelectorAll('div, li, tr'));
                        for (const block of pairBlocks) {
                            const children = Array.from(block.children || []);
                            if (children.length < 2) continue;
                            const first = clean(children[0].textContent || '');
                            const second = clean(children[1].textContent || '');
                            if (!first || !second) continue;
                            if (first === second) continue;
                            const ck = canonicalKey(first);
                            setIfBetter(ck, second);
                        }

                        const rows = Array.from(root.querySelectorAll('tr'));
                        for (const tr of rows) {
                            const cells = Array.from(tr.querySelectorAll('th,td')).map((el) => clean(el.textContent || '')).filter(Boolean);
                            if (cells.length < 2) continue;
                            const ck = canonicalKey(cells[0]);
                            setIfBetter(ck, cells[cells.length - 1]);
                        }
                    }

                    const all = Array.from(document.querySelectorAll('div,span,td,th,label,p,strong'));
                    const pickNear = (node, keyNorm) => {
                        let candidate = '';
                        if (node && node.nextElementSibling) candidate = clean(node.nextElementSibling.textContent || '');
                        if (!candidate && node && node.parentElement) {
                            const sibs = Array.from(node.parentElement.children).map((el) => clean(el.textContent || '')).filter(Boolean);
                            const nsibs = sibs.map((t) => norm(t));
                            const idx = nsibs.findIndex((v) => v === keyNorm || v.includes(keyNorm));
                            if (idx >= 0 && idx + 1 < sibs.length) candidate = sibs[idx + 1];
                        }
                        return candidate || '';
                    };

                    for (const [canonical, keys] of Object.entries(aliases)) {
                        if (valueByCanonical[canonical]) continue;
                        const node = all.find((el) => {
                            const t = norm(el.textContent || '');
                            return keys.some((k) => t === k);
                        });
                        if (!node) continue;
                        const v = pickNear(node, keys[0]);
                        setIfBetter(canonical, v);
                    }

                    for (const label of labels) {
                        const canonical = canonicalKey(label);
                        let value = canonical ? (valueByCanonical[canonical] || null) : null;
                        if (!value && /date of registration|registration date/i.test(label)) {
                            const bodyText = clean(document.body?.innerText || '');
                            const m = bodyText.match(/(?:date\s*of\s*registration|effective\s*date\s*of\s*registration|registration\s*date)\s*[:\-]?\s*(\d{2}\/\d{2}\/\d{4})/i);
                            if (m) value = m[1];
                        }
                        out[label] = value;
                    }
                    return out;
                }
                """,
                labels,
            )
        except Exception:
            return {}

    async def _extract_registration_date_from_body(self) -> Optional[str]:
        if not self.page:
            return None
        try:
            body = await self.page.locator("body").inner_text()
        except Exception:
            return None
        text = str(body or "")
        m = re.search(r"(?i)date\s*of\s*registration\s*[:\-]?\s*(\d{2}/\d{2}/\d{4})", text)
        if m:
            return m.group(1)
        m2 = re.search(r"(?i)registration\s*date\s*[:\-]?\s*(\d{2}/\d{2}/\d{4})", text)
        if m2:
            return m2.group(1)
        return None

    async def _extract_visible_tables(self) -> List[dict]:
        if not self.page:
            return []
        try:
            return await self.page.evaluate(
                r"""
                () => {
                  const clean = (s) => (s || '').replace(/\s+/g, ' ').split(/to view field wise address/i)[0].trim();
                  const tables = [];
                  document.querySelectorAll('table').forEach((tbl) => {
                    if (!(tbl.offsetWidth || tbl.offsetHeight || tbl.getClientRects().length)) return;
                    const headers = Array.from(tbl.querySelectorAll('th')).map(th => clean(th.textContent)).filter(Boolean);
                    const rows = Array.from(tbl.querySelectorAll('tbody tr')).map((tr) =>
                      Array.from(tr.querySelectorAll('td')).map(td => clean(td.textContent))
                    ).filter(r => r.length > 0);
                    if (headers.length || rows.length) {
                      tables.push({headers, rows});
                    }
                  });
                  return tables;
                }
                """
            )
        except Exception:
            return []

    async def _capture_profile_payload_via_page(self, modal: Optional[ProfileCaptureModal] = None) -> Dict[str, Any]:
        if not self.page:
            raise RuntimeError("Profile capture requires an active page")

        if modal:
            modal.status("Opening profile page...")
        opened = await self._navigate_to_my_profile()
        if not opened:
            hint = (self._last_profile_capture_error or "").strip()
            if hint:
                raise RuntimeError(f"Could not open My Profile page from user menu [{hint}]")
            raise RuntimeError("Could not open My Profile page from user menu")

        await self._click_first(["[role='tab']:has-text('Profile')", "text=Profile"], timeout=1800)
        try:
            await self.page.wait_for_selector("text=Date of Registration", timeout=1800)
        except Exception:
            pass

        if modal:
            modal.status("Reading profile details...")

        labels = [
            "GSTIN/UIN/Temporary ID",
            "Legal Name of Business",
            "Trade Name",
            "Centre Jurisdiction",
            "State Jurisdiction",
            "Date of Registration",
            "Constitution of Business",
            "Taxpayer Type",
            "GSTIN/UIN/Temporary ID Status",
            "Compliance Rating",
            "Field Visit Conducted?",
        ]
        values = await self._extract_profile_labels(labels)

        payload: Dict[str, Any] = {
            "identity": {
                "gstin": values.get("GSTIN/UIN/Temporary ID") or self.gstin,
                "legal_name": values.get("Legal Name of Business"),
                "trade_name": values.get("Trade Name") or self.business_name,
                "taxpayer_type": values.get("Taxpayer Type"),
                "constitution_of_business": values.get("Constitution of Business"),
                "registration_date": values.get("Date of Registration"),
                "status": values.get("GSTIN/UIN/Temporary ID Status"),
            },
            "jurisdiction": {
                "centre": values.get("Centre Jurisdiction"),
                "state": values.get("State Jurisdiction"),
            },
            "compliance": {
                "compliance_rating": values.get("Compliance Rating"),
                "field_visit_conducted": values.get("Field Visit Conducted?"),
            },
            "activities": {
                "nature_of_business": [],
                "core_business_activity": None,
            },
            "contacts": {
                "promoters_partners": [],
                "authorized_signatories": [],
                "gst_practitioner": None,
            },
            "places_of_business": {
                "declared": [],
                "geocoded": [],
            },
            "other_business": {
                "within_state": [],
                "outside_state": [],
            },
        }

        if modal:
            modal.status("Reading business locations...")
        await self._click_first(["[role='tab']:has-text('Place of Business')", "text=Place of Business"], timeout=1800)
        await self._wait_for_tab_content(["Type", "Nature of Business", "Place of Business"])
        for table in await self._extract_visible_tables():
            headers = [h.lower() for h in table.get("headers", [])]
            rows = table.get("rows", [])
            if {"type", "nature of business", "address"}.issubset(set(headers)):
                for row in rows:
                    if len(row) >= 3:
                        payload["places_of_business"]["declared"].append(
                            {
                                "type": row[0],
                                "nature": row[1],
                                "address": row[2],
                                "specified_premises": row[3] if len(row) > 3 else None,
                            }
                        )

        await self._click_first(["[role='tab']:has-text('Geocoded Places of Business')", "text=Geocoded Places of Business"], timeout=1800)
        await self._wait_for_tab_content(["Geocoded Places of Business", "Type", "Nature of Business"])
        for table in await self._extract_visible_tables():
            headers = [h.lower() for h in table.get("headers", [])]
            rows = table.get("rows", [])
            if {"type", "nature of business", "address"}.issubset(set(headers)):
                for row in rows:
                    if len(row) >= 3:
                        payload["places_of_business"]["geocoded"].append(
                            {
                                "type": row[0],
                                "nature": row[1],
                                "address": row[2],
                            }
                        )

        if modal:
            modal.status("Reading contacts and signatories...")
        await self._click_first(["[role='tab']:has-text('Address and Contacts')", "text=Address and Contacts"], timeout=1800)
        await self._wait_for_tab_content(["Promoter/Partners", "Authorized Signatory", "GST Practitioner", "Name"])
        for section, target in (
            ("Promoter/Partners", "promoters_partners"),
            ("Authorized Signatory", "authorized_signatories"),
            ("GST Practitioner", "gst_practitioner"),
        ):
            link = self.page.get_by_role("link", name=section, exact=True)
            panel_id = await link.get_attribute("href")
            if not panel_id or not panel_id.startswith("#"):
                raise RuntimeError(f"Could not identify the {section} panel; profile was not saved.")
            panel = self.page.locator(panel_id)
            if not await panel.is_visible():
                await link.click()
            await self.page.wait_for_function("id => { const e = document.querySelector(id); return e && e.getClientRects().length && !e.classList.contains('collapsing') && (e.querySelector('tbody tr') || /no records? found/i.test(e.innerText)); }", arg=panel_id, timeout=10000)
            tables = await panel.locator("table").evaluate_all("tables => tables.map(t => ({headers: [...t.querySelectorAll('th')].map(e => e.textContent.trim()), rows: [...t.querySelectorAll('tbody tr')].map(r => [...r.querySelectorAll('td')].map(e => e.textContent.replace(/\\s+/g, ' ').trim())).filter(r => r.length)}))")
            for table in tables:
                headers = [h.lower() for h in table.get("headers", [])]
                rows = table.get("rows", [])
                if target == "promoters_partners" and headers[:4] == ["name", "mobile number", "email address", "address details"]:
                    for row in rows:
                        if len(row) >= 4:
                            payload["contacts"][target].append(
                                {"name": row[0], "mobile": row[1], "email": row[2], "address": row[3]}
                            )
                elif target != "promoters_partners" and headers[:3] == ["name", "mobile number", "email address"]:
                    for row in rows:
                        if len(row) >= 3:
                            candidate = {"name": row[0], "mobile": row[1], "email": row[2]}
                            if len(row) >= 4 and row[3]:
                                candidate["address"] = row[3]
                            if target == "gst_practitioner":
                                payload["contacts"][target] = candidate
                            else:
                                payload["contacts"][target].append(candidate)

        if modal:
            modal.status("Reading other business sections...")
        await self._click_first(["[role='tab']:has-text('Other Business')", "text=Other Business"], timeout=1800)
        await self._wait_for_tab_content(["Within the State", "Outside the State", "Other Business"])
        for section, key in (("Within the State", "within_state"), ("Outside the State", "outside_state")):
            await self._click_first([f"a:has-text('{section}')", f"text={section}"], timeout=1200)
            await self._wait_for_tab_content([section, "No Record Found"])
            try:
                body = await self.page.locator("body").inner_text()
                if section in body and "No Record Found" not in body:
                    payload["other_business"][key].append({"note": "Data available"})
            except Exception:
                pass

        if not payload.get("identity", {}).get("registration_date"):
            reg = await self._extract_registration_date_from_body()
            if reg:
                payload["identity"]["registration_date"] = reg

        if not payload.get("identity", {}).get("registration_date"):
            raise RuntimeError("Registration date not found on My Profile page")

        return payload

    async def _capture_profile_payload_via_api(self, modal: Optional[ProfileCaptureModal] = None) -> Optional[Dict[str, Any]]:
        try:
            import httpx

            cookies = await self.extract_cookies_fn()
            headers = {"Referer": "https://return.gst.gov.in"}
            if modal:
                modal.status("Reading profile via portal API...")

            async with httpx.AsyncClient(cookies=cookies, headers=headers, timeout=12.0, follow_redirects=True) as client:
                data = {}
                try:
                    response = await client.get("https://return.gst.gov.in/services/api/ustatus")
                    response.raise_for_status()
                    body = response.json()
                    if isinstance(body, dict):
                        data = body
                except Exception:
                    data = {}

            gstin = str(data.get("gstin") or self.gstin or "").strip()
            legal_or_trade = str(data.get("lgnm") or data.get("bname") or self.business_name or "").strip()
            reg_date = str(data.get("rgdt") or data.get("regDate") or data.get("registrationDate") or "").strip() or None
            status = str(data.get("sts") or data.get("status") or "").strip() or None

            if not gstin and not legal_or_trade:
                return None

            return {
                "identity": {
                    "gstin": gstin,
                    "legal_name": legal_or_trade,
                    "trade_name": legal_or_trade,
                    "taxpayer_type": str(data.get("tpType") or data.get("taxpayerType") or "").strip() or None,
                    "constitution_of_business": str(data.get("ctb") or data.get("cob") or "").strip() or None,
                    "registration_date": reg_date,
                    "status": status,
                },
                "jurisdiction": {"centre": None, "state": None},
                "compliance": {"compliance_rating": None, "field_visit_conducted": None},
                "activities": {"nature_of_business": [], "core_business_activity": None},
                "contacts": {"promoters_partners": [], "authorized_signatories": [], "gst_practitioner": None},
                "places_of_business": {"declared": [], "geocoded": []},
                "other_business": {"within_state": [], "outside_state": []},
                "raw_capture": {"ustatus": data},
            }
        except Exception:
            return None

    def _build_minimal_profile_payload(self) -> Dict[str, Any]:
        gstin = str(self.gstin or "").strip()
        trade = str(self.business_name or "").strip()
        return {
            "identity": {
                "gstin": gstin,
                "legal_name": trade or None,
                "trade_name": trade or None,
                "taxpayer_type": None,
                "constitution_of_business": None,
                "registration_date": None,
                "status": None,
            },
            "jurisdiction": {"centre": None, "state": None},
            "compliance": {"compliance_rating": None, "field_visit_conducted": None},
            "activities": {"nature_of_business": [], "core_business_activity": None},
            "contacts": {"promoters_partners": [], "authorized_signatories": [], "gst_practitioner": None},
            "places_of_business": {"declared": [], "geocoded": []},
            "other_business": {"within_state": [], "outside_state": []},
        }

    async def maybe_store_after_login(self) -> None:
        gstin_key = self.gstin or ""
        folder = self.gstin_folder or self.gstin
        if not folder:
            logger.info("Skipping profile capture: client folder is not available")
            _trace_md("Profile sync skipped: client folder unavailable")
            return

        existing_snapshot = load_profile_snapshot(self.download_dir / str(folder))
        existing_reg_date = registration_date_from_snapshot(existing_snapshot)

        async with self._profile_capture_lock:
            if gstin_key and gstin_key in self.profile_capture_attempted_gstins:
                if existing_reg_date:
                    _trace_md("Profile sync skipped: already captured for this session")
                    return
                self.profile_capture_attempted_gstins.discard(gstin_key)

        try:
            enabled = get_store_profile_on_first_login_setting(self.settings_path)
        except Exception:
            enabled = True
        if not enabled:
            if gstin_key:
                async with self._profile_capture_lock:
                    self.profile_capture_attempted_gstins.add(gstin_key)
            logger.info("Client profile capture disabled by settings")
            _trace_md("Profile sync skipped: disabled by settings")
            return

        profile_fp = client_profile_path(self.download_dir, folder)
        if profile_fp.exists():
            if not existing_reg_date:
                logger.warning("Existing client profile is incomplete (missing registration date); recapturing")
                _trace_md("Profile sync: existing snapshot incomplete, recapturing")
            else:
                if gstin_key:
                    async with self._profile_capture_lock:
                        self.profile_capture_attempted_gstins.add(gstin_key)
                logger.info("Client profile already exists; skipping first-login save")
                _trace_md("Profile sync skipped: profile already exists")
                return

        modal = ProfileCaptureModal(title="First Login: Syncing Client Profile")
        try:
            _trace_md("Profile sync started")
            cb = self.profile_capture_notify_callback
            if callable(cb):
                try:
                    cb("First login detected. Syncing client profile and registration details...")
                except Exception:
                    pass
            modal.start("Collecting registration date and profile details...")
            payload = None
            last_exc: Optional[Exception] = None
            for attempt in range(1, 3):
                try:
                    _trace_md(f"Profile sync attempt {attempt}/2")
                    modal.status(f"Opening profile page (attempt {attempt}/2)...")
                    payload = await self._capture_profile_payload_via_page(modal=modal)
                    break
                except Exception as exc:
                    last_exc = exc
                    detail = f"Attempt {attempt} failed: {type(exc).__name__}: {str(exc)[:180]}"
                    modal.detail(detail)
                    logger.warning(detail)
                    _trace_md(f"Profile sync {detail}")
                    if attempt < 2:
                        try:
                            await self.navigate_to_gst_portal_fn()
                        except Exception:
                            pass
                        continue
            if not payload:
                raise RuntimeError(str(last_exc or "Profile payload is empty"))

            api_payload = await self._capture_profile_payload_via_api(modal=modal)
            if api_payload and isinstance(api_payload, dict):
                try:
                    for section in ("identity", "jurisdiction", "compliance"):
                        src = api_payload.get(section, {}) if isinstance(api_payload.get(section), dict) else {}
                        dst = payload.get(section, {}) if isinstance(payload.get(section), dict) else {}
                        for key, value in src.items():
                            if section == "identity" and key == "registration_date":
                                continue
                            if (dst.get(key) is None or str(dst.get(key) or "").strip() == "") and value is not None:
                                dst[key] = value
                        payload[section] = dst
                except Exception:
                    pass

            target = self._client_folder_path()
            if not target:
                raise RuntimeError("Could not resolve client folder path")

            result = save_profile_snapshot(
                target,
                payload,
                source={
                    "system": "gst_portal_playwright",
                    "page": "myprofile",
                    "collector_version": "1.1.0",
                },
            )
            if gstin_key:
                async with self._profile_capture_lock:
                    self.profile_capture_attempted_gstins.add(gstin_key)
            try:
                await self.download_registration_certificate(modal=modal)
            except Exception as cert_exc:
                cert_detail = f"Registration certificate download warning: {type(cert_exc).__name__}: {str(cert_exc)[:180]}"
                logger.warning(cert_detail)
                modal.detail(cert_detail)
                _trace_md(f"Profile sync {cert_detail}")
            modal.success("Profile saved for future period checks")
            logger.info(f"First-login profile snapshot saved: {result.get('latest_path')}")
            _trace_md("Profile sync completed successfully")
        except Exception as exc:
            short_error = f"{type(exc).__name__}: {exc}"
            logger.exception(f"First-login profile capture failed: {short_error}")
            # Fallback: save a minimal name-only profile when no profile exists yet.
            # This mirrors v0.0.64 behaviour — at minimum persist the business name
            # so that exports display a name and future logins don't keep retrying.
            if not profile_fp.exists():
                try:
                    target = self._client_folder_path()
                    if target:
                        minimal = self._build_minimal_profile_payload()
                        save_profile_snapshot(
                            target,
                            minimal,
                            source={
                                "system": "gst_portal_playwright",
                                "page": "myprofile_fallback",
                                "collector_version": "1.0.0",
                            },
                        )
                        logger.info("Saved minimal (name-only) profile as fallback after capture failure")
                        _trace_md("Profile sync: minimal name-only profile saved as fallback")
                except Exception as fallback_exc:
                    logger.debug(f"Minimal profile fallback save also failed: {fallback_exc}")
            # Mark as attempted so this session doesn't keep retrying My Profile navigation.
            if gstin_key:
                async with self._profile_capture_lock:
                    self.profile_capture_attempted_gstins.add(gstin_key)
            modal.detail(short_error[:260])
            modal.error("Profile sync skipped")
            _trace_md(f"Profile sync failed: {short_error[:220]}")

    def filter_periods_by_registration(self, periods: List[str]) -> Tuple[List[str], List[Dict[str, str]]]:
        folder = self.gstin_folder or self.gstin
        if not folder:
            return list(periods), []
        snapshot = load_profile_snapshot(self.download_dir / str(folder))
        reg_date = registration_date_from_snapshot(snapshot)
        return filter_periods_before_registration(list(periods), reg_date)
