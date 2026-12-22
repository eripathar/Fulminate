"""Navigation paths for GST portal pages after login.

Use menu-based navigation and role selectors where possible, and wait for
networkidle after each step. Some pages require multiple steps. Avoid direct
authenticated URLs; follow the portal navigation rules for login and recovery.
"""

# OWNERSHIP: Only navigation_registry.py defines page navigation paths.
# Do NOT add navigation selectors to main_browser_automation.py,
# navigateto.py, or return engine files.


from __future__ import annotations

from dataclasses import dataclass, field
import re
from typing import Dict, List, Optional, Literal, Tuple


@dataclass
class NavigationStep:
    """Single step in a navigation sequence"""
    
    action: Literal["click_dropdown", "click_link", "click_button", "verify_url", "wait"]
    """Action type to perform"""
    
    description: str
    """Human-readable description of this step"""
    
    # Selector options (use role-based when possible for robustness)
    role: Optional[str] = None
    """Playwright role (e.g., 'link', 'button') - preferred over CSS selectors"""
    
    role_name: Optional[str] = None
    """Name/text for role selector (e.g., 'Returns', 'Services')"""
    
    role_exact: bool = True
    """Whether role name match should be exact"""
    
    css_selectors: List[str] = field(default_factory=list)
    """Fallback CSS selectors if role selector fails"""
    
    text_match: Optional[str] = None
    """Text content to match (fallback if role and CSS fail)"""
    
    # Timing and validation
    wait_after_ms: int = 1000
    """Milliseconds to wait after action completes"""
    
    wait_for_networkidle: bool = True
    """Whether to wait for networkidle after action"""
    
    url_fragment: Optional[str] = None
    """Expected URL fragment after action (for verify_url action)"""
    
    timeout_ms: int = 10000
    """Timeout for finding element and performing action"""
    
    max_attempts: int = 12
    """Maximum retry attempts for robust clicking"""
    
    retry_interval_ms: int = 1000
    """Interval between retry attempts"""


@dataclass
class PageDefinition:
    """Definition of a navigable GST portal page"""
    
    page_id: str
    """Unique identifier for the page (e.g., 'returns_dashboard', 'ecl')"""
    
    display_name: str
    """User-facing name shown in UI and chatbot (e.g., 'Returns Dashboard')"""
    
    url_fragments: List[str]
    """URL substrings that indicate we're on this page (for skip-if-already-there)"""
    
    navigation_steps: List[NavigationStep]
    """Ordered sequence of steps to navigate from post-login dashboard to this page"""
    
    implemented: bool = True
    """Whether navigation is implemented and tested (False = stub for future MCP discovery)"""
    
    category: str = "general"
    """Category for grouping in UI (e.g., 'returns', 'ledgers', 'profile')"""
    
    keywords: List[str] = field(default_factory=list)
    """Additional keywords for chatbot fuzzy matching"""
    
    description: Optional[str] = None
    """Optional description for tooltip/help text"""


# ============================================================================
# Navigation Registry - Add new pages here after MCP discovery
# ============================================================================

NAVIGATION_REGISTRY: Dict[str, PageDefinition] = {
    
    # Returns Dashboard (fully implemented and tested)
    "returns_dashboard": PageDefinition(
        page_id="returns_dashboard",
        display_name="Returns Dashboard",
        url_fragments=["return.gst.gov.in", "dashboard"],
        category="returns",
        keywords=["returns", "dashboard", "filing", "gstr"],
        description="Main returns dashboard for filing GSTR1, GSTR3B, etc.",
        navigation_steps=[
            NavigationStep(
                action="click_dropdown",
                description="Click Services dropdown",
                role="button",
                role_name="Services",
                role_exact=True,
                css_selectors=['a.dropdown-toggle:has-text("Services")'],
                wait_after_ms=0,
                wait_for_networkidle=False,  # Dropdown menu doesn't trigger networkidle
                timeout_ms=2500,
                max_attempts=6,
                retry_interval_ms=250,
            ),
            NavigationStep(
                action="click_link",
                description="Click Returns in dropdown menu",
                role="link",
                role_name="Returns",
                role_exact=True,
                css_selectors=[
                    'ul.dropdown-menu a:has-text("Returns")',
                    'a[data-ng-href*="quicklinks/returns"]',
                    'a[href*="quicklinks/returns"]',
                    'a:has-text("Returns")',
                    '[href*="returns"]',
                ],
                wait_after_ms=0,
                wait_for_networkidle=False,  # Retry polling should pick up the quick-links page immediately
                timeout_ms=2500,
                max_attempts=6,
                retry_interval_ms=250,
            ),
            NavigationStep(
                action="click_link",
                description="Click Returns Dashboard link",
                role="link",
                role_name="Returns Dashboard",
                role_exact=True,
                css_selectors=[
                    'a:has-text("Returns Dashboard")',
                    'button:has-text("Return Dashboard")',
                    # Brittle nth-child tried last — text-based selectors are more robust
                    'body > div.content-wrapper > div.container > div > div.content-pane > div.content-pane > div > div > ul > li:nth-child(1) > a',
                ],
                wait_after_ms=0,
                wait_for_networkidle=False,
                timeout_ms=2500,
                max_attempts=6,
                retry_interval_ms=250,
            ),
            NavigationStep(
                action="verify_url",
                description="Verify on Returns Dashboard",
                url_fragment="return.gst.gov.in|services.gst.gov.in",
            ),
        ],
    ),
    
    # Electronic Cash Ledger (fully implemented and tested)
    "ecl": PageDefinition(
        page_id="ecl",
        display_name="Electronic Cash Ledger",
        url_fragments=["ecl", "cash", "ledger"],
        category="ledgers",
        keywords=["ecl", "cash", "ledger", "electronic cash", "balance"],
        description="Electronic Cash Ledger for viewing cash balance and transactions",
        navigation_steps=[
            NavigationStep(
                action="click_dropdown",
                description="Click Services dropdown",
                role="link",
                role_name="Services",
                role_exact=True,
                css_selectors=['a.dropdown-toggle:has-text("Services")'],
                wait_after_ms=1000,
                wait_for_networkidle=False,
                max_attempts=12,
            ),
            NavigationStep(
                action="click_link",
                description="Click Ledgers in dropdown menu",
                role="link",
                role_name="Ledgers",
                role_exact=True,
                css_selectors=['a:has-text("Ledgers")'],
                wait_after_ms=1000,
                wait_for_networkidle=True,  # Loads Ledgers Quick Links page
                max_attempts=12,
            ),
            NavigationStep(
                action="click_link",
                description="Click Electronic Cash Ledger link",
                role="link",
                role_name="Electronic Cash Ledger",
                role_exact=True,
                css_selectors=['a:has-text("Electronic Cash Ledger")'],
                wait_after_ms=1500,
                wait_for_networkidle=True,
                max_attempts=10,
            ),
            NavigationStep(
                action="verify_url",
                description="Verify on ECL page",
                url_fragment="ecl|cashledger",
            ),
        ],
    ),
    
    # View Notices and Orders (fully implemented)
    "notice_dashboard": PageDefinition(
        page_id="notice_dashboard",
        display_name="View Notices and Orders",
        url_fragments=["services.gst.gov.in", "notices"],
        category="user_services",
        keywords=["notice", "notices", "dashboard", "orders", "view"],
        description="View notices and orders issued by GST department",
        implemented=True,
        navigation_steps=[
            NavigationStep(
                action="click_dropdown",
                description="Click Services dropdown",
                role="link",
                role_name="Services",
                role_exact=True,
                css_selectors=['a.dropdown-toggle:has-text("Services")'],
                wait_after_ms=1000,
                wait_for_networkidle=False,
                max_attempts=12,
            ),
            NavigationStep(
                action="click_link",
                description="Click User Services in dropdown menu",
                role="link",
                role_name="User Services",
                role_exact=True,
                css_selectors=['a:has-text("User Services")'],
                wait_after_ms=1000,
                wait_for_networkidle=True,
                max_attempts=12,
            ),
            NavigationStep(
                action="click_link",
                description="Click View Notices and Orders link",
                role="link",
                role_name="View Notices and Orders",
                role_exact=True,
                css_selectors=['a:has-text("View Notices and Orders")'],
                wait_after_ms=1500,
                wait_for_networkidle=True,
                max_attempts=10,
            ),
            NavigationStep(
                action="verify_url",
                description="Verify on Notices page",
                url_fragment="notices",
            ),
        ],
    ),
    
    # Create Challan (Payment) - fully implemented
    "payment": PageDefinition(
        page_id="payment",
        display_name="Create Challan",
        url_fragments=["payment.gst.gov.in", "challan"],
        category="payments",
        keywords=["payment", "challan", "pay", "taxes", "create"],
        description="Create payment challan for tax payment",
        implemented=True,
        navigation_steps=[
            NavigationStep(
                action="click_dropdown",
                description="Click Services dropdown",
                role="link",
                role_name="Services",
                role_exact=True,
                css_selectors=['a.dropdown-toggle:has-text("Services")'],
                wait_after_ms=1000,
                wait_for_networkidle=False,
                max_attempts=12,
            ),
            NavigationStep(
                action="click_link",
                description="Click Payments in dropdown menu",
                role="link",
                role_name="Payments",
                role_exact=True,
                css_selectors=['a:has-text("Payments")'],
                wait_after_ms=1000,
                wait_for_networkidle=True,
                max_attempts=12,
            ),
            NavigationStep(
                action="click_link",
                description="Click Create Challan link",
                role="link",
                role_name="Create Challan",
                role_exact=True,
                css_selectors=['a:has-text("Create Challan")'],
                wait_after_ms=1500,
                wait_for_networkidle=True,
                max_attempts=10,
            ),
            NavigationStep(
                action="verify_url",
                description="Verify on Create Challan page",
                url_fragment="payment",
            ),
        ],
    ),
    
    # Ledgers (Electronic Credit Ledger)
    "credit_ledger": PageDefinition(
        page_id="credit_ledger",
        display_name="Electronic Credit Ledger",
        url_fragments=["credit", "ledger"],
        category="ledgers",
        keywords=["credit", "ledger", "itc", "input tax"],
        description="Electronic Credit Ledger for ITC balance",
        implemented=True,
        navigation_steps=[
            NavigationStep(
                action="click_dropdown",
                description="Click Services dropdown",
                role="link",
                role_name="Services",
                role_exact=True,
                css_selectors=['a.dropdown-toggle:has-text("Services")'],
                wait_after_ms=1000,
                wait_for_networkidle=False,
                max_attempts=12,
            ),
            NavigationStep(
                action="click_link",
                description="Click Ledgers in dropdown menu",
                role="link",
                role_name="Ledgers",
                role_exact=True,
                css_selectors=['a:has-text("Ledgers")'],
                wait_after_ms=1000,
                wait_for_networkidle=True,
                max_attempts=12,
            ),
            NavigationStep(
                action="click_link",
                description="Click Electronic Credit Ledger link",
                role="link",
                role_name="Electronic Credit Ledger",
                role_exact=True,
                css_selectors=['a:has-text("Electronic Credit Ledger")'],
                wait_after_ms=1500,
                wait_for_networkidle=True,
                max_attempts=10,
            ),
            NavigationStep(
                action="verify_url",
                description="Verify on Electronic Credit Ledger page",
                url_fragment="itcledger",
            ),
        ],
    ),
    
    # Profile / Registration (stub - no direct match discovered yet)
    "profile": PageDefinition(
        page_id="profile",
        display_name="My Profile",
        url_fragments=["profile", "registration"],
        category="profile",
        keywords=["profile", "registration", "gstin", "details"],
        description="View registration details and profile",
        implemented=False,
        navigation_steps=[],
    ),
    
    # ========================================================================
    # REGISTRATION CATEGORY 
    # ========================================================================
    
    "application_filing_clarifications": PageDefinition(
        page_id="application_filing_clarifications",
        display_name="Application for Filing Clarifications",
        url_fragments=["reg.gst.gov.in", "clarifications"],
        category="registration",
        keywords=["clarifications", "filing", "application", "registration"],
        description="File clarifications for registration",
        implemented=True,
        navigation_steps=[
            NavigationStep(
                action="click_dropdown",
                description="Click Services dropdown",
                role="link",
                role_name="Services",
                css_selectors=['a.dropdown-toggle:has-text("Services")'],
                wait_after_ms=1000,
                wait_for_networkidle=False,
                max_attempts=12,
            ),
            NavigationStep(
                action="click_link",
                description="Click Registration in dropdown menu",
                role="link",
                role_name="Registration",
                css_selectors=['a:has-text("Registration")'],
                wait_after_ms=1000,
                wait_for_networkidle=True,
                max_attempts=12,
            ),
            NavigationStep(
                action="click_link",
                description="Click Application for Filing Clarifications link",
                role="link",
                role_name="Application for Filing Clarifications",
                css_selectors=['a:has-text("Application for Filing Clarifications")'],
                wait_after_ms=1500,
                wait_for_networkidle=True,
                max_attempts=10,
            ),
        ],
    ),
    
    "track_application_status": PageDefinition(
        page_id="track_application_status",
        display_name="Track Application Status",
        url_fragments=["services.gst.gov.in", "appstatus"],
        category="registration",
        keywords=["track", "application", "status", "registration"],
        description="Track status of registration applications",
        implemented=True,
        navigation_steps=[
            NavigationStep(
                action="click_dropdown",
                description="Click Services dropdown",
                role="link",
                role_name="Services",
                css_selectors=['a.dropdown-toggle:has-text("Services")'],
                wait_after_ms=1000,
                wait_for_networkidle=False,
                max_attempts=12,
            ),
            NavigationStep(
                action="click_link",
                description="Click Registration in dropdown menu",
                role="link",
                role_name="Registration",
                css_selectors=['a:has-text("Registration")'],
                wait_after_ms=1000,
                wait_for_networkidle=True,
                max_attempts=12,
            ),
            NavigationStep(
                action="click_link",
                description="Click Track Application Status link",
                role="link",
                role_name="Track Application Status",
                css_selectors=['a:has-text("Track Application Status")'],
                wait_after_ms=1500,
                wait_for_networkidle=True,
                max_attempts=10,
            ),
        ],
    ),
    
    "opt_composition_levy": PageDefinition(
        page_id="opt_composition_levy",
        display_name="Opt for Composition Levy",
        url_fragments=["reg.gst.gov.in", "optcomp"],
        category="registration",
        keywords=["composition", "opt", "levy"],
        description="Application to opt for composition levy scheme",
        implemented=True,
        navigation_steps=[
            NavigationStep(
                action="click_dropdown",
                description="Click Services dropdown",
                role="link",
                role_name="Services",
                css_selectors=['a.dropdown-toggle:has-text("Services")'],
                wait_after_ms=1000,
                wait_for_networkidle=False,
                max_attempts=12,
            ),
            NavigationStep(
                action="click_link",
                description="Click Registration in dropdown menu",
                role="link",
                role_name="Registration",
                css_selectors=['a:has-text("Registration")'],
                wait_after_ms=1000,
                wait_for_networkidle=True,
                max_attempts=12,
            ),
            NavigationStep(
                action="click_link",
                description="Click Application to Opt for composition Levy link",
                css_selectors=['a:has-text("Application to Opt for composition Levy")'],
                wait_after_ms=1500,
                wait_for_networkidle=True,
                max_attempts=10,
            ),
        ],
    ),
    
    "withdrawal_composition_levy": PageDefinition(
        page_id="withdrawal_composition_levy",
        display_name="Withdrawal from Composition Levy",
        url_fragments=["reg.gst.gov.in", "wtdrwcomp"],
        category="registration",
        keywords=["composition", "withdrawal", "levy", "withdraw"],
        description="Application for withdrawal from composition levy",
        implemented=True,
        navigation_steps=[
            NavigationStep(
                action="click_dropdown",
                description="Click Services dropdown",
                role="link",
                role_name="Services",
                css_selectors=['a.dropdown-toggle:has-text("Services")'],
                wait_after_ms=1000,
                wait_for_networkidle=False,
                max_attempts=12,
            ),
            NavigationStep(
                action="click_link",
                description="Click Registration in dropdown menu",
                role="link",
                role_name="Registration",
                css_selectors=['a:has-text("Registration")'],
                wait_after_ms=1000,
                wait_for_networkidle=True,
                max_attempts=12,
            ),
            NavigationStep(
                action="click_link",
                description="Click Application for Withdrawal from Composition Levy link",
                css_selectors=['a:has-text("Application for Withdrawal from Composition Levy")'],
                wait_after_ms=1500,
                wait_for_networkidle=True,
                max_attempts=10,
            ),
        ],
    ),
    
    "amendment_noncore_fields": PageDefinition(
        page_id="amendment_noncore_fields",
        display_name="Amendment (Non-Core Fields)",
        url_fragments=["reg.gst.gov.in", "amend", "noncore"],
        category="registration",
        keywords=["amendment", "noncore", "non-core", "modify"],
        description="Amendment of registration non-core fields",
        implemented=True,
        navigation_steps=[
            NavigationStep(
                action="click_dropdown",
                description="Click Services dropdown",
                role="link",
                role_name="Services",
                css_selectors=['a.dropdown-toggle:has-text("Services")'],
                wait_after_ms=1000,
                wait_for_networkidle=False,
                max_attempts=12,
            ),
            NavigationStep(
                action="click_link",
                description="Click Registration in dropdown menu",
                role="link",
                role_name="Registration",
                css_selectors=['a:has-text("Registration")'],
                wait_after_ms=1000,
                wait_for_networkidle=True,
                max_attempts=12,
            ),
            NavigationStep(
                action="click_link",
                description="Click Amendment of Registration(Non-Core Fields) link",
                css_selectors=['a:has-text("Amendment of Registration(Non-Core Fields)")'],
                wait_after_ms=1500,
                wait_for_networkidle=True,
                max_attempts=10,
            ),
        ],
    ),
    
    "amendment_core_fields": PageDefinition(
        page_id="amendment_core_fields",
        display_name="Amendment (Core Fields)",
        url_fragments=["reg.gst.gov.in", "amend", "core"],
        category="registration",
        keywords=["amendment", "core", "modify"],
        description="Amendment of registration core fields",
        implemented=True,
        navigation_steps=[
            NavigationStep(
                action="click_dropdown",
                description="Click Services dropdown",
                role="link",
                role_name="Services",
                css_selectors=['a.dropdown-toggle:has-text("Services")'],
                wait_after_ms=1000,
                wait_for_networkidle=False,
                max_attempts=12,
            ),
            NavigationStep(
                action="click_link",
                description="Click Registration in dropdown menu",
                role="link",
                role_name="Registration",
                css_selectors=['a:has-text("Registration")'],
                wait_after_ms=1000,
                wait_for_networkidle=True,
                max_attempts=12,
            ),
            NavigationStep(
                action="click_link",
                description="Click Amendment of Registration Core Fields link",
                css_selectors=['a:has-text("Amendment of Registration Core Fields")'],
                wait_after_ms=1500,
                wait_for_networkidle=True,
                max_attempts=10,
            ),
        ],
    ),
    
    "cancellation_registration": PageDefinition(
        page_id="cancellation_registration",
        display_name="Cancellation of Registration",
        url_fragments=["reg.gst.gov.in", "cancellation"],
        category="registration",
        keywords=["cancellation", "cancel", "registration"],
        description="Application for cancellation of GST registration",
        implemented=True,
        navigation_steps=[
            NavigationStep(
                action="click_dropdown",
                description="Click Services dropdown",
                role="link",
                role_name="Services",
                css_selectors=['a.dropdown-toggle:has-text("Services")'],
                wait_after_ms=1000,
                wait_for_networkidle=False,
                max_attempts=12,
            ),
            NavigationStep(
                action="click_link",
                description="Click Registration in dropdown menu",
                role="link",
                role_name="Registration",
                css_selectors=['a:has-text("Registration")'],
                wait_after_ms=1000,
                wait_for_networkidle=True,
                max_attempts=12,
            ),
            NavigationStep(
                action="click_link",
                description="Click Application for Cancellation of Registration link",
                css_selectors=['a:has-text("Application for Cancellation of Registration")'],
                wait_after_ms=1500,
                wait_for_networkidle=True,
                max_attempts=10,
            ),
        ],
    ),
    
    "geocoding_addresses": PageDefinition(
        page_id="geocoding_addresses",
        display_name="Geocoding Business Addresses",
        url_fragments=["reg.gst.gov.in", "geocode"],
        category="registration",
        keywords=["geocoding", "geocode", "address", "location"],
        description="Geocode business addresses",
        implemented=True,
        navigation_steps=[
            NavigationStep(
                action="click_dropdown",
                description="Click Services dropdown",
                role="link",
                role_name="Services",
                css_selectors=['a.dropdown-toggle:has-text("Services")'],
                wait_after_ms=1000,
                wait_for_networkidle=False,
                max_attempts=12,
            ),
            NavigationStep(
                action="click_link",
                description="Click Registration in dropdown menu",
                role="link",
                role_name="Registration",
                css_selectors=['a:has-text("Registration")'],
                wait_after_ms=1000,
                wait_for_networkidle=True,
                max_attempts=12,
            ),
            NavigationStep(
                action="click_link",
                description="Click Geocoding Business Addresses link",
                css_selectors=['a:has-text("Geocoding Business Addresses")'],
                wait_after_ms=1500,
                wait_for_networkidle=True,
                max_attempts=10,
            ),
        ],
    ),
    
    "declaration_specified_premises": PageDefinition(
        page_id="declaration_specified_premises",
        display_name="Declaration for Specified Premises",
        url_fragments=["reg.gst.gov.in", "specifiedpremises"],
        category="registration",
        keywords=["declaration", "specified", "premises"],
        description="Declaration for specified premises",
        implemented=True,
        navigation_steps=[
            NavigationStep(
                action="click_dropdown",
                description="Click Services dropdown",
                role="link",
                role_name="Services",
                css_selectors=['a.dropdown-toggle:has-text("Services")'],
                wait_after_ms=1000,
                wait_for_networkidle=False,
                max_attempts=12,
            ),
            NavigationStep(
                action="click_link",
                description="Click Registration in dropdown menu",
                role="link",
                role_name="Registration",
                css_selectors=['a:has-text("Registration")'],
                wait_after_ms=1000,
                wait_for_networkidle=True,
                max_attempts=12,
            ),
            NavigationStep(
                action="click_link",
                description="Click Declaration for Specified Premises link",
                css_selectors=['a:has-text("Declaration for Specified Premises")'],
                wait_after_ms=1500,
                wait_for_networkidle=True,
                max_attempts=10,
            ),
        ],
    ),
    
    # ========================================================================
    # LEDGERS CATEGORY - Additional pages
    # ========================================================================
    
    "liability_register": PageDefinition(
        page_id="liability_register",
        display_name="Electronic Liability Register",
        url_fragments=["return.gst.gov.in", "ledger", "tax"],
        category="ledgers",
        keywords=["liability", "register", "tax", "ledger"],
        description="Electronic Liability Register for tax liability",
        implemented=True,
        navigation_steps=[
            NavigationStep(
                action="click_dropdown",
                description="Click Services dropdown",
                role="link",
                role_name="Services",
                css_selectors=['a.dropdown-toggle:has-text("Services")'],
                wait_after_ms=1000,
                wait_for_networkidle=False,
                max_attempts=12,
            ),
            NavigationStep(
                action="click_link",
                description="Click Ledgers in dropdown menu",
                role="link",
                role_name="Ledgers",
                css_selectors=['a:has-text("Ledgers")'],
                wait_after_ms=1000,
                wait_for_networkidle=True,
                max_attempts=12,
            ),
            NavigationStep(
                action="click_link",
                description="Click Electronic Liability Register link",
                role="link",
                role_name="Electronic Liability Register",
                css_selectors=['a:has-text("Electronic Liability Register")'],
                wait_after_ms=1500,
                wait_for_networkidle=True,
                max_attempts=10,
            ),
        ],
    ),
    
    "payment_demand": PageDefinition(
        page_id="payment_demand",
        display_name="Payment towards Demand",
        url_fragments=["payment.gst.gov.in", "demand"],
        category="ledgers",
        keywords=["payment", "demand", "liability"],
        description="Payment towards demand orders",
        implemented=True,
        navigation_steps=[
            NavigationStep(
                action="click_dropdown",
                description="Click Services dropdown",
                role="link",
                role_name="Services",
                css_selectors=['a.dropdown-toggle:has-text("Services")'],
                wait_after_ms=1000,
                wait_for_networkidle=False,
                max_attempts=12,
            ),
            NavigationStep(
                action="click_link",
                description="Click Ledgers in dropdown menu",
                role="link",
                role_name="Ledgers",
                css_selectors=['a:has-text("Ledgers")'],
                wait_after_ms=1000,
                wait_for_networkidle=True,
                max_attempts=12,
            ),
            NavigationStep(
                action="click_link",
                description="Click Payment towards Demand link",
                css_selectors=['a:has-text("Payment towards Demand")'],
                wait_after_ms=1500,
                wait_for_networkidle=True,
                max_attempts=10,
            ),
        ],
    ),
    
    "negative_liability_composition": PageDefinition(
        page_id="negative_liability_composition",
        display_name="Negative Liability Statement (Composition)",
        url_fragments=["statement.gst.gov.in", "negliab"],
        category="ledgers",
        keywords=["negative", "liability", "composition", "statement"],
        description="Negative Liability Statement for composition taxpayers",
        implemented=True,
        navigation_steps=[
            NavigationStep(
                action="click_dropdown",
                description="Click Services dropdown",
                role="link",
                role_name="Services",
                css_selectors=['a.dropdown-toggle:has-text("Services")'],
                wait_after_ms=1000,
                wait_for_networkidle=False,
                max_attempts=12,
            ),
            NavigationStep(
                action="click_link",
                description="Click Ledgers in dropdown menu",
                role="link",
                role_name="Ledgers",
                css_selectors=['a:has-text("Ledgers")'],
                wait_after_ms=1000,
                wait_for_networkidle=True,
                max_attempts=12,
            ),
            NavigationStep(
                action="click_link",
                description="Click Negative Liability Statement - Composition Taxpayers link",
                css_selectors=['a:has-text("Negative Liability Statement - Composition Taxpayers")'],
                wait_after_ms=1500,
                wait_for_networkidle=True,
                max_attempts=10,
            ),
        ],
    ),
    
    "credit_reversal_reclaim": PageDefinition(
        page_id="credit_reversal_reclaim",
        display_name="Credit Reversal and Re-claimed Statement",
        url_fragments=["return.gst.gov.in", "ledger", "reclaim"],
        category="ledgers",
        keywords=["credit", "reversal", "reclaim", "statement"],
        description="Electronic Credit Reversal and Re-claimed Statement",
        implemented=True,
        navigation_steps=[
            NavigationStep(
                action="click_dropdown",
                description="Click Services dropdown",
                role="link",
                role_name="Services",
                css_selectors=['a.dropdown-toggle:has-text("Services")'],
                wait_after_ms=1000,
                wait_for_networkidle=False,
                max_attempts=12,
            ),
            NavigationStep(
                action="click_link",
                description="Click Ledgers in dropdown menu",
                role="link",
                role_name="Ledgers",
                css_selectors=['a:has-text("Ledgers")'],
                wait_after_ms=1000,
                wait_for_networkidle=True,
                max_attempts=12,
            ),
            NavigationStep(
                action="click_link",
                description="Click Electronic Credit Reversal and Re-claimed Statement link",
                css_selectors=['a:has-text("Electronic Credit Reversal and Re-claimed Statement")'],
                wait_after_ms=1500,
                wait_for_networkidle=True,
                max_attempts=10,
            ),
        ],
    ),

    "tds_tcs_credit_received": PageDefinition(
        page_id="tds_tcs_credit_received",
        display_name="TDS and TCS credit received",
        url_fragments=["return.gst.gov.in", "returns2", "comptds"],
        category="returns",
        keywords=["tds", "tcs", "credit received", "tds tcs", "tax deducted at source"],
        description="TDS and TCS credit received statement",
        implemented=True,
        navigation_steps=[
            NavigationStep(
                action="click_dropdown",
                description="Click Services dropdown",
                role="link",
                role_name="Services",
                css_selectors=['a.dropdown-toggle:has-text("Services")'],
                wait_after_ms=1000,
                wait_for_networkidle=False,
                max_attempts=12,
            ),
            NavigationStep(
                action="click_link",
                description="Click Returns in dropdown menu",
                role="link",
                role_name="Returns",
                css_selectors=[
                    'a[href*="/services/auth/quicklinks/returns"]',
                    'a:has-text("Returns")',
                ],
                wait_after_ms=1000,
                wait_for_networkidle=True,
                max_attempts=12,
            ),
            NavigationStep(
                action="click_link",
                description="Click TDS and TCS credit received link",
                css_selectors=[
                    'a[href*="/returns2/auth/comptds"]',
                    'a:has-text("TDS and TCS credit received")',
                ],
                wait_after_ms=1500,
                wait_for_networkidle=True,
                max_attempts=10,
            ),
        ],
    ),
    
    "rcm_liability": PageDefinition(
        page_id="rcm_liability",
        display_name="RCM Liability/ITC Statement",
        url_fragments=["return.gst.gov.in", "ledger", "rcm"],
        category="ledgers",
        keywords=["rcm", "liability", "itc", "statement", "reverse charge"],
        description="RCM Liability and ITC Statement",
        implemented=True,
        navigation_steps=[
            NavigationStep(
                action="click_dropdown",
                description="Click Services dropdown",
                role="link",
                role_name="Services",
                css_selectors=['a.dropdown-toggle:has-text("Services")'],
                wait_after_ms=1000,
                wait_for_networkidle=False,
                max_attempts=12,
            ),
            NavigationStep(
                action="click_link",
                description="Click Ledgers in dropdown menu",
                role="link",
                role_name="Ledgers",
                css_selectors=['a:has-text("Ledgers")'],
                wait_after_ms=1000,
                wait_for_networkidle=True,
                max_attempts=12,
            ),
            NavigationStep(
                action="click_link",
                description="Click RCM Liability/ITC Statement link",
                css_selectors=['a:has-text("RCM Liability/ITC Statement")'],
                wait_after_ms=1500,
                wait_for_networkidle=True,
                max_attempts=10,
            ),
        ],
    ),
    
    # ========================================================================
    # RETURNS CATEGORY - Additional pages
    # ========================================================================
    
    "view_filed_returns": PageDefinition(
        page_id="view_filed_returns",
        display_name="View Filed Returns",
        url_fragments=["return.gst.gov.in", "efiled"],
        category="returns",
        keywords=["view", "filed", "returns", "history"],
        description="View previously filed GST returns",
        implemented=True,
        navigation_steps=[
            NavigationStep(
                action="click_dropdown",
                description="Click Services dropdown",
                role="link",
                role_name="Services",
                css_selectors=['a.dropdown-toggle:has-text("Services")'],
                wait_after_ms=1000,
                wait_for_networkidle=False,
                max_attempts=12,
            ),
            NavigationStep(
                action="click_link",
                description="Click Returns in dropdown menu",
                role="link",
                role_name="Returns",
                css_selectors=['a:has-text("Returns")'],
                wait_after_ms=1000,
                wait_for_networkidle=True,
                max_attempts=12,
            ),
            NavigationStep(
                action="click_link",
                description="Click View Filed Returns link",
                role="link",
                role_name="View Filed Returns",
                css_selectors=['a:has-text("View Filed Returns")'],
                wait_after_ms=1500,
                wait_for_networkidle=True,
                max_attempts=10,
            ),
        ],
    ),
    
    "itc_forms": PageDefinition(
        page_id="itc_forms",
        display_name="ITC Forms",
        url_fragments=["return.gst.gov.in", "itcform"],
        category="returns",
        keywords=["itc", "forms", "input tax credit"],
        description="ITC (Input Tax Credit) forms and filing",
        implemented=True,
        navigation_steps=[
            NavigationStep(
                action="click_dropdown",
                description="Click Services dropdown",
                role="link",
                role_name="Services",
                css_selectors=['a.dropdown-toggle:has-text("Services")'],
                wait_after_ms=1000,
                wait_for_networkidle=False,
                max_attempts=12,
            ),
            NavigationStep(
                action="click_link",
                description="Click Returns in dropdown menu",
                role="link",
                role_name="Returns",
                css_selectors=['a:has-text("Returns")'],
                wait_after_ms=1000,
                wait_for_networkidle=True,
                max_attempts=12,
            ),
            NavigationStep(
                action="click_link",
                description="Click ITC Forms link",
                role="link",
                role_name="ITC Forms",
                css_selectors=['a:has-text("ITC Forms")'],
                wait_after_ms=1500,
                wait_for_networkidle=True,
                max_attempts=10,
            ),
        ],
    ),
    
    "transition_forms": PageDefinition(
        page_id="transition_forms",
        display_name="Transition Forms",
        url_fragments=["return.gst.gov.in", "transition"],
        category="returns",
        keywords=["transition", "forms", "tran"],
        description="GST transition forms (TRAN-1, TRAN-2, etc.)",
        implemented=True,
        navigation_steps=[
            NavigationStep(
                action="click_dropdown",
                description="Click Services dropdown",
                role="link",
                role_name="Services",
                css_selectors=['a.dropdown-toggle:has-text("Services")'],
                wait_after_ms=1000,
                wait_for_networkidle=False,
                max_attempts=12,
            ),
            NavigationStep(
                action="click_link",
                description="Click Returns in dropdown menu",
                role="link",
                role_name="Returns",
                css_selectors=['a:has-text("Returns")'],
                wait_after_ms=1000,
                wait_for_networkidle=True,
                max_attempts=12,
            ),
            NavigationStep(
                action="click_link",
                description="Click Transition Forms link",
                role="link",
                role_name="Transition Forms",
                css_selectors=['a:has-text("Transition Forms")'],
                wait_after_ms=1500,
                wait_for_networkidle=True,
                max_attempts=10,
            ),
        ],
    ),
    
    "quarterly_return_optin": PageDefinition(
        page_id="quarterly_return_optin",
        display_name="Opt-in for Quarterly Return",
        url_fragments=["return.gst.gov.in", "managertnprofile"],
        category="returns",
        keywords=["quarterly", "optin", "return", "qrmp"],
        description="Opt-in for Quarterly Return (QRMP) scheme",
        implemented=True,
        navigation_steps=[
            NavigationStep(
                action="click_dropdown",
                description="Click Services dropdown",
                role="link",
                role_name="Services",
                css_selectors=['a.dropdown-toggle:has-text("Services")'],
                wait_after_ms=1000,
                wait_for_networkidle=False,
                max_attempts=12,
            ),
            NavigationStep(
                action="click_link",
                description="Click Returns in dropdown menu",
                role="link",
                role_name="Returns",
                css_selectors=['a:has-text("Returns")'],
                wait_after_ms=1000,
                wait_for_networkidle=True,
                max_attempts=12,
            ),
            NavigationStep(
                action="click_link",
                description="Click Opt-in for Quarterly Return link",
                css_selectors=['a:has-text("Opt-in for Quarterly Return")'],
                wait_after_ms=1500,
                wait_for_networkidle=True,
                max_attempts=10,
            ),
        ],
    ),
    
    "increase_credit_limit": PageDefinition(
        page_id="increase_credit_limit",
        display_name="Application for Increasing Credit Limit",
        url_fragments=["return.gst.gov.in", "creditlimit"],
        category="returns",
        keywords=["credit", "limit", "increase", "application"],
        description="Application for increasing credit limit",
        implemented=True,
        navigation_steps=[
            NavigationStep(
                action="click_dropdown",
                description="Click Services dropdown",
                role="link",
                role_name="Services",
                css_selectors=['a.dropdown-toggle:has-text("Services")'],
                wait_after_ms=1000,
                wait_for_networkidle=False,
                max_attempts=12,
            ),
            NavigationStep(
                action="click_link",
                description="Click Returns in dropdown menu",
                role="link",
                role_name="Returns",
                css_selectors=['a:has-text("Returns")'],
                wait_after_ms=1000,
                wait_for_networkidle=True,
                max_attempts=12,
            ),
            NavigationStep(
                action="click_link",
                description="Click Application for increasing credit limit link",
                css_selectors=['a:has-text("Application for increasing credit limit")'],
                wait_after_ms=1500,
                wait_for_networkidle=True,
                max_attempts=10,
            ),
        ],
    ),
    
    "ims_dashboard": PageDefinition(
        page_id="ims_dashboard",
        display_name="IMS Dashboard",
        url_fragments=["return.gst.gov.in", "ims"],
        category="returns",
        keywords=["ims", "invoice", "management", "system", "dashboard"],
        description="Invoice Management System (IMS) Dashboard",
        implemented=True,
        navigation_steps=[
            NavigationStep(
                action="click_dropdown",
                description="Click Services dropdown",
                role="link",
                role_name="Services",
                css_selectors=['a.dropdown-toggle:has-text("Services")'],
                wait_after_ms=1000,
                wait_for_networkidle=False,
                max_attempts=12,
            ),
            NavigationStep(
                action="click_link",
                description="Click Returns in dropdown menu",
                role="link",
                role_name="Returns",
                css_selectors=['a:has-text("Returns")'],
                wait_after_ms=1000,
                wait_for_networkidle=True,
                max_attempts=12,
            ),
            NavigationStep(
                action="click_link",
                description="Click Invoice Management System (IMS) Dashboard link",
                css_selectors=['a:has-text("Invoice Management System")'],
                wait_after_ms=1500,
                wait_for_networkidle=True,
                max_attempts=10,
            ),
        ],
    ),
    
    # ========================================================================
    # PAYMENTS CATEGORY - Additional pages
    # ========================================================================
    
    "saved_challan": PageDefinition(
        page_id="saved_challan",
        display_name="Saved Challan",
        url_fragments=["payment.gst.gov.in", "savedchallan"],
        category="payments",
        keywords=["saved", "challan", "draft"],
        description="View and edit saved payment challans",
        implemented=True,
        navigation_steps=[
            NavigationStep(
                action="click_dropdown",
                description="Click Services dropdown",
                role="link",
                role_name="Services",
                css_selectors=['a.dropdown-toggle:has-text("Services")'],
                wait_after_ms=1000,
                wait_for_networkidle=False,
                max_attempts=12,
            ),
            NavigationStep(
                action="click_link",
                description="Click Payments in dropdown menu",
                role="link",
                role_name="Payments",
                css_selectors=['a:has-text("Payments")'],
                wait_after_ms=1000,
                wait_for_networkidle=True,
                max_attempts=12,
            ),
            NavigationStep(
                action="click_link",
                description="Click Saved Challan link",
                role="link",
                role_name="Saved Challan",
                css_selectors=['a:has-text("Saved Challan")'],
                wait_after_ms=1500,
                wait_for_networkidle=True,
                max_attempts=10,
            ),
        ],
    ),
    
    "challan_history": PageDefinition(
        page_id="challan_history",
        display_name="Challan History",
        url_fragments=["payment.gst.gov.in", "challanhistory"],
        category="payments",
        keywords=["challan", "history", "payment", "past"],
        description="View challan payment history",
        implemented=True,
        navigation_steps=[
            NavigationStep(
                action="click_dropdown",
                description="Click Services dropdown",
                role="link",
                role_name="Services",
                css_selectors=['a.dropdown-toggle:has-text("Services")'],
                wait_after_ms=1000,
                wait_for_networkidle=False,
                max_attempts=12,
            ),
            NavigationStep(
                action="click_link",
                description="Click Payments in dropdown menu",
                role="link",
                role_name="Payments",
                css_selectors=['a:has-text("Payments")'],
                wait_after_ms=1000,
                wait_for_networkidle=True,
                max_attempts=12,
            ),
            NavigationStep(
                action="click_link",
                description="Click Challan History link",
                role="link",
                role_name="Challan History",
                css_selectors=['a:has-text("Challan History")'],
                wait_after_ms=1500,
                wait_for_networkidle=True,
                max_attempts=10,
            ),
        ],
    ),
    
    "payment_grievance": PageDefinition(
        page_id="payment_grievance",
        display_name="Grievance against Payment",
        url_fragments=["services.gst.gov.in", "grievance"],
        category="payments",
        keywords=["grievance", "payment", "complaint", "pmt-07"],
        description="File grievance against payment (GST PMT-07)",
        implemented=True,
        navigation_steps=[
            NavigationStep(
                action="click_dropdown",
                description="Click Services dropdown",
                role="link",
                role_name="Services",
                css_selectors=['a.dropdown-toggle:has-text("Services")'],
                wait_after_ms=1000,
                wait_for_networkidle=False,
                max_attempts=12,
            ),
            NavigationStep(
                action="click_link",
                description="Click Payments in dropdown menu",
                role="link",
                role_name="Payments",
                css_selectors=['a:has-text("Payments")'],
                wait_after_ms=1000,
                wait_for_networkidle=True,
                max_attempts=12,
            ),
            NavigationStep(
                action="click_link",
                description="Click Grievance against Payment link",
                css_selectors=['a:has-text("Grievance against Payment")'],
                wait_after_ms=1500,
                wait_for_networkidle=True,
                max_attempts=10,
            ),
        ],
    ),
    
    # ========================================================================
    # USER SERVICES CATEGORY - Additional pages
    # ========================================================================
    
    "saved_applications": PageDefinition(
        page_id="saved_applications",
        display_name="My Saved Applications",
        url_fragments=["services.gst.gov.in", "savedapp"],
        category="user_services",
        keywords=["saved", "applications", "draft"],
        description="View and edit saved/draft applications",
        implemented=True,
        navigation_steps=[
            NavigationStep(
                action="click_dropdown",
                description="Click Services dropdown",
                role="link",
                role_name="Services",
                css_selectors=['a.dropdown-toggle:has-text("Services")'],
                wait_after_ms=1000,
                wait_for_networkidle=False,
                max_attempts=12,
            ),
            NavigationStep(
                action="click_link",
                description="Click User Services in dropdown menu",
                role="link",
                role_name="User Services",
                css_selectors=['a:has-text("User Services")'],
                wait_after_ms=1000,
                wait_for_networkidle=True,
                max_attempts=12,
            ),
            NavigationStep(
                action="click_link",
                description="Click My Saved Applications link",
                role="link",
                role_name="My Saved Applications",
                css_selectors=['a:has-text("My Saved Applications")'],
                wait_after_ms=1500,
                wait_for_networkidle=True,
                max_attempts=10,
            ),
        ],
    ),
    
    "my_applications": PageDefinition(
        page_id="my_applications",
        display_name="My Applications",
        url_fragments=["services.gst.gov.in", "litserv", "case"],
        category="user_services",
        keywords=["applications", "case", "search"],
        description="View my filed applications",
        implemented=True,
        navigation_steps=[
            NavigationStep(
                action="click_dropdown",
                description="Click Services dropdown",
                role="link",
                role_name="Services",
                css_selectors=['a.dropdown-toggle:has-text("Services")'],
                wait_after_ms=1000,
                wait_for_networkidle=False,
                max_attempts=12,
            ),
            NavigationStep(
                action="click_link",
                description="Click User Services in dropdown menu",
                role="link",
                role_name="User Services",
                css_selectors=['a:has-text("User Services")'],
                wait_after_ms=1000,
                wait_for_networkidle=True,
                max_attempts=12,
            ),
            NavigationStep(
                action="click_link",
                description="Click My Applications link",
                role="link",
                role_name="My Applications",
                css_selectors=['a:has-text("My Applications")'],
                wait_after_ms=1500,
                wait_for_networkidle=True,
                max_attempts=10,
            ),
        ],
    ),
    
    "my_submissions": PageDefinition(
        page_id="my_submissions",
        display_name="View My Submissions",
        url_fragments=["services.gst.gov.in", "submissions"],
        category="user_services",
        keywords=["submissions", "view", "filed"],
        description="View my submitted documents and forms",
        implemented=True,
        navigation_steps=[
            NavigationStep(
                action="click_dropdown",
                description="Click Services dropdown",
                role="link",
                role_name="Services",
                css_selectors=['a.dropdown-toggle:has-text("Services")'],
                wait_after_ms=1000,
                wait_for_networkidle=False,
                max_attempts=12,
            ),
            NavigationStep(
                action="click_link",
                description="Click User Services in dropdown menu",
                role="link",
                role_name="User Services",
                css_selectors=['a:has-text("User Services")'],
                wait_after_ms=1000,
                wait_for_networkidle=True,
                max_attempts=12,
            ),
            NavigationStep(
                action="click_link",
                description="Click View My Submissions link",
                role="link",
                role_name="View My Submissions",
                css_selectors=['a:has-text("View My Submissions")'],
                wait_after_ms=1500,
                wait_for_networkidle=True,
                max_attempts=10,
            ),
        ],
    ),
    
    "notices_intimations": PageDefinition(
        page_id="notices_intimations",
        display_name="Notices / Intimations Issued",
        url_fragments=["services.gst.gov.in", "getlistofnotices"],
        category="user_services",
        keywords=["notices", "intimations", "list"],
        description="View list of notices and intimations issued",
        implemented=True,
        navigation_steps=[
            NavigationStep(
                action="click_dropdown",
                description="Click Services dropdown",
                role="link",
                role_name="Services",
                css_selectors=['a.dropdown-toggle:has-text("Services")'],
                wait_after_ms=1000,
                wait_for_networkidle=False,
                max_attempts=12,
            ),
            NavigationStep(
                action="click_link",
                description="Click User Services in dropdown menu",
                role="link",
                role_name="User Services",
                css_selectors=['a:has-text("User Services")'],
                wait_after_ms=1000,
                wait_for_networkidle=True,
                max_attempts=12,
            ),
            NavigationStep(
                action="click_link",
                description="Click Notices / Intimations Issued link",
                css_selectors=['a:has-text("Notices / Intimations Issued")'],
                wait_after_ms=1500,
                wait_for_networkidle=True,
                max_attempts=10,
            ),
        ],
    ),
    
    "certificates": PageDefinition(
        page_id="certificates",
        display_name="View/Download Certificates",
        url_fragments=["services.gst.gov.in", "certs"],
        category="user_services",
        keywords=["certificates", "view", "download", "registration"],
        description="View and download GST registration certificates",
        implemented=True,
        navigation_steps=[
            NavigationStep(
                action="click_dropdown",
                description="Click Services dropdown",
                role="link",
                role_name="Services",
                css_selectors=['a.dropdown-toggle:has-text("Services")'],
                wait_after_ms=1000,
                wait_for_networkidle=False,
                max_attempts=12,
            ),
            NavigationStep(
                action="click_link",
                description="Click User Services in dropdown menu",
                role="link",
                role_name="User Services",
                css_selectors=['a:has-text("User Services")'],
                wait_after_ms=1000,
                wait_for_networkidle=True,
                max_attempts=12,
            ),
            NavigationStep(
                action="click_link",
                description="Click View/Download Certificates link",
                css_selectors=['a:has-text("View/Download Certificates")'],
                wait_after_ms=1500,
                wait_for_networkidle=True,
                max_attempts=10,
            ),
        ],
    ),
    
    "search_hsn": PageDefinition(
        page_id="search_hsn",
        display_name="Search HSN Code",
        url_fragments=["services.gst.gov.in", "hsn"],
        category="user_services",
        keywords=["hsn", "search", "code", "sac"],
        description="Search HSN/SAC codes",
        implemented=True,
        navigation_steps=[
            NavigationStep(
                action="click_dropdown",
                description="Click Services dropdown",
                role="link",
                role_name="Services",
                css_selectors=['a.dropdown-toggle:has-text("Services")'],
                wait_after_ms=1000,
                wait_for_networkidle=False,
                max_attempts=12,
            ),
            NavigationStep(
                action="click_link",
                description="Click User Services in dropdown menu",
                role="link",
                role_name="User Services",
                css_selectors=['a:has-text("User Services")'],
                wait_after_ms=1000,
                wait_for_networkidle=True,
                max_attempts=12,
            ),
            NavigationStep(
                action="click_link",
                description="Click Search HSN Code link",
                css_selectors=['a:has-text("Search HSN Code")'],
                wait_after_ms=1500,
                wait_for_networkidle=True,
                max_attempts=10,
            ),
        ],
    ),
    
    "composition_taxpayer_search": PageDefinition(
        page_id="composition_taxpayer_search",
        display_name="Search Composition Taxpayers",
        url_fragments=["services.gst.gov.in", "listoftaxpayer"],
        category="user_services",
        keywords=["composition", "taxpayer", "search", "opted"],
        description="Search taxpayers opted in/out of composition scheme",
        implemented=True,
        navigation_steps=[
            NavigationStep(
                action="click_dropdown",
                description="Click Services dropdown",
                role="link",
                role_name="Services",
                css_selectors=['a.dropdown-toggle:has-text("Services")'],
                wait_after_ms=1000,
                wait_for_networkidle=False,
                max_attempts=12,
            ),
            NavigationStep(
                action="click_link",
                description="Click User Services in dropdown menu",
                role="link",
                role_name="User Services",
                css_selectors=['a:has-text("User Services")'],
                wait_after_ms=1000,
                wait_for_networkidle=True,
                max_attempts=12,
            ),
            NavigationStep(
                action="click_link",
                description="Click Search Taxpayer Opted In / Out of Composition link",
                css_selectors=['a:has-text("Search Taxpayer Opted In / Out of Composition")'],
                wait_after_ms=1500,
                wait_for_networkidle=True,
                max_attempts=10,
            ),
        ],
    ),
    
    "holiday_list": PageDefinition(
        page_id="holiday_list",
        display_name="Holiday List",
        url_fragments=["services.gst.gov.in", "holiday"],
        category="user_services",
        keywords=["holiday", "list", "calendar"],
        description="View GST portal holiday list",
        implemented=True,
        navigation_steps=[
            NavigationStep(
                action="click_dropdown",
                description="Click Services dropdown",
                role="link",
                role_name="Services",
                css_selectors=['a.dropdown-toggle:has-text("Services")'],
                wait_after_ms=1000,
                wait_for_networkidle=False,
                max_attempts=12,
            ),
            NavigationStep(
                action="click_link",
                description="Click User Services in dropdown menu",
                role="link",
                role_name="User Services",
                css_selectors=['a:has-text("User Services")'],
                wait_after_ms=1000,
                wait_for_networkidle=True,
                max_attempts=12,
            ),
            NavigationStep(
                action="click_link",
                description="Click Holiday List link",
                role="link",
                role_name="Holiday List",
                css_selectors=['a:has-text("Holiday List")'],
                wait_after_ms=1500,
                wait_for_networkidle=True,
                max_attempts=10,
            ),
        ],
    ),
    
    "feedback": PageDefinition(
        page_id="feedback",
        display_name="Feedback",
        url_fragments=["services.gst.gov.in", "feedback"],
        category="user_services",
        keywords=["feedback", "comment", "suggestion"],
        description="Submit feedback about GST portal",
        implemented=True,
        navigation_steps=[
            NavigationStep(
                action="click_dropdown",
                description="Click Services dropdown",
                role="link",
                role_name="Services",
                css_selectors=['a.dropdown-toggle:has-text("Services")'],
                wait_after_ms=1000,
                wait_for_networkidle=False,
                max_attempts=12,
            ),
            NavigationStep(
                action="click_link",
                description="Click User Services in dropdown menu",
                role="link",
                role_name="User Services",
                css_selectors=['a:has-text("User Services")'],
                wait_after_ms=1000,
                wait_for_networkidle=True,
                max_attempts=12,
            ),
            NavigationStep(
                action="click_link",
                description="Click Feedback link",
                role="link",
                role_name="Feedback",
                css_selectors=['a:has-text("Feedback")'],
                wait_after_ms=1500,
                wait_for_networkidle=True,
                max_attempts=10,
            ),
        ],
    ),
    
    "locate_gstp": PageDefinition(
        page_id="locate_gstp",
        display_name="Locate GST Practitioner",
        url_fragments=["services.gst.gov.in", "gstp"],
        category="user_services",
        keywords=["gstp", "practitioner", "locate", "search"],
        description="Locate GST Practitioner (GSTP)",
        implemented=True,
        navigation_steps=[
            NavigationStep(
                action="click_dropdown",
                description="Click Services dropdown",
                role="link",
                role_name="Services",
                css_selectors=['a.dropdown-toggle:has-text("Services")'],
                wait_after_ms=1000,
                wait_for_networkidle=False,
                max_attempts=12,
            ),
            NavigationStep(
                action="click_link",
                description="Click User Services in dropdown menu",
                role="link",
                role_name="User Services",
                css_selectors=['a:has-text("User Services")'],
                wait_after_ms=1000,
                wait_for_networkidle=True,
                max_attempts=12,
            ),
            NavigationStep(
                action="click_link",
                description="Click Locate GST Practitioner (GSTP) link",
                css_selectors=['a:has-text("Locate GST Practitioner")'],
                wait_after_ms=1500,
                wait_for_networkidle=True,
                max_attempts=10,
            ),
        ],
    ),
    
    "engage_gstp": PageDefinition(
        page_id="engage_gstp",
        display_name="Engage / Disengage GST Practitioner",
        url_fragments=["services.gst.gov.in", "engdisenggstp"],
        category="user_services",
        keywords=["engage", "disengage", "gstp", "practitioner"],
        description="Engage or disengage GST Practitioner (GSTP)",
        implemented=True,
        navigation_steps=[
            NavigationStep(
                action="click_dropdown",
                description="Click Services dropdown",
                role="link",
                role_name="Services",
                css_selectors=['a.dropdown-toggle:has-text("Services")'],
                wait_after_ms=1000,
                wait_for_networkidle=False,
                max_attempts=12,
            ),
            NavigationStep(
                action="click_link",
                description="Click User Services in dropdown menu",
                role="link",
                role_name="User Services",
                css_selectors=['a:has-text("User Services")'],
                wait_after_ms=1000,
                wait_for_networkidle=True,
                max_attempts=12,
            ),
            NavigationStep(
                action="click_link",
                description="Click Engage / Disengage GST Practitioner (GSTP) link",
                css_selectors=['a:has-text("Engage / Disengage GST Practitioner")'],
                wait_after_ms=1500,
                wait_for_networkidle=True,
                max_attempts=10,
            ),
        ],
    ),
    
    "taxpayer_communication": PageDefinition(
        page_id="taxpayer_communication",
        display_name="Communication Between Taxpayers",
        url_fragments=["prodcc.gst.gov.in", "cchannel"],
        category="user_services",
        keywords=["communication", "taxpayer", "message"],
        description="Communication between taxpayers",
        implemented=True,
        navigation_steps=[
            NavigationStep(
                action="click_dropdown",
                description="Click Services dropdown",
                role="link",
                role_name="Services",
                css_selectors=['a.dropdown-toggle:has-text("Services")'],
                wait_after_ms=1000,
                wait_for_networkidle=False,
                max_attempts=12,
            ),
            NavigationStep(
                action="click_link",
                description="Click User Services in dropdown menu",
                role="link",
                role_name="User Services",
                css_selectors=['a:has-text("User Services")'],
                wait_after_ms=1000,
                wait_for_networkidle=True,
                max_attempts=12,
            ),
            NavigationStep(
                action="click_link",
                description="Click Communication Between Taxpayers link",
                css_selectors=['a:has-text("Communication Between Taxpayers")'],
                wait_after_ms=1500,
                wait_for_networkidle=True,
                max_attempts=10,
            ),
        ],
    ),
    
    "verify_rfn": PageDefinition(
        page_id="verify_rfn",
        display_name="Verify RFN",
        url_fragments=["services.gst.gov.in", "rfn"],
        category="user_services",
        keywords=["verify", "rfn", "reference", "number"],
        description="Verify RFN (Reference Filing Number)",
        implemented=True,
        navigation_steps=[
            NavigationStep(
                action="click_dropdown",
                description="Click Services dropdown",
                role="link",
                role_name="Services",
                css_selectors=['a.dropdown-toggle:has-text("Services")'],
                wait_after_ms=1000,
                wait_for_networkidle=False,
                max_attempts=12,
            ),
            NavigationStep(
                action="click_link",
                description="Click User Services in dropdown menu",
                role="link",
                role_name="User Services",
                css_selectors=['a:has-text("User Services")'],
                wait_after_ms=1000,
                wait_for_networkidle=True,
                max_attempts=12,
            ),
            NavigationStep(
                action="click_link",
                description="Click Verify RFN link",
                role="link",
                role_name="Verify RFN",
                css_selectors=['a:has-text("Verify RFN")'],
                wait_after_ms=1500,
                wait_for_networkidle=True,
                max_attempts=10,
            ),
        ],
    ),
    
    # ========================================================================
    # REFUNDS CATEGORY - All pages
    # ========================================================================
    
    "refund_dashboard": PageDefinition(
        page_id="refund_dashboard",
        display_name="Application for Refund",
        url_fragments=["refund.gst.gov.in", "dashboard"],
        category="refunds",
        keywords=["refund", "application", "dashboard"],
        description="Refund application dashboard",
        implemented=True,
        navigation_steps=[
            NavigationStep(
                action="click_dropdown",
                description="Click Services dropdown",
                role="link",
                role_name="Services",
                css_selectors=['a.dropdown-toggle:has-text("Services")'],
                wait_after_ms=1000,
                wait_for_networkidle=False,
                max_attempts=12,
            ),
            NavigationStep(
                action="click_link",
                description="Click Refunds in dropdown menu",
                role="link",
                role_name="Refunds",
                css_selectors=['a:has-text("Refunds")'],
                wait_after_ms=1000,
                wait_for_networkidle=True,
                max_attempts=12,
            ),
            NavigationStep(
                action="click_link",
                description="Click Application for Refund link",
                role="link",
                role_name="Application for Refund",
                css_selectors=['a:has-text("Application for Refund")'],
                wait_after_ms=1500,
                wait_for_networkidle=True,
                max_attempts=10,
            ),
        ],
    ),
    
    "refund_saved_applications": PageDefinition(
        page_id="refund_saved_applications",
        display_name="My Saved/Filed Refund Applications",
        url_fragments=["refund.gst.gov.in", "savedapplication"],
        category="refunds",
        keywords=["refund", "saved", "filed", "applications"],
        description="View saved and filed refund applications",
        implemented=True,
        navigation_steps=[
            NavigationStep(
                action="click_dropdown",
                description="Click Services dropdown",
                role="link",
                role_name="Services",
                css_selectors=['a.dropdown-toggle:has-text("Services")'],
                wait_after_ms=1000,
                wait_for_networkidle=False,
                max_attempts=12,
            ),
            NavigationStep(
                action="click_link",
                description="Click Refunds in dropdown menu",
                role="link",
                role_name="Refunds",
                css_selectors=['a:has-text("Refunds")'],
                wait_after_ms=1000,
                wait_for_networkidle=True,
                max_attempts=12,
            ),
            NavigationStep(
                action="click_link",
                description="Click My Saved/Filed Applications link",
                css_selectors=['a:has-text("My Saved/Filed Applications")'],
                wait_after_ms=1500,
                wait_for_networkidle=True,
                max_attempts=10,
            ),
        ],
    ),
    
    "track_application_status_refund": PageDefinition(
        page_id="track_application_status_refund",
        display_name="Track Refund Application Status",
        url_fragments=["services.gst.gov.in", "trackstatus"],
        category="refunds",
        keywords=["track", "refund", "application", "status"],
        description="Track status of refund applications",
        implemented=True,
        navigation_steps=[
            NavigationStep(
                action="click_dropdown",
                description="Click Services dropdown",
                role="link",
                role_name="Services",
                css_selectors=['a.dropdown-toggle:has-text("Services")'],
                wait_after_ms=1000,
                wait_for_networkidle=False,
                max_attempts=12,
            ),
            NavigationStep(
                action="click_link",
                description="Click Refunds in dropdown menu",
                role="link",
                role_name="Refunds",
                css_selectors=['a:has-text("Refunds")'],
                wait_after_ms=1000,
                wait_for_networkidle=True,
                max_attempts=12,
            ),
            NavigationStep(
                action="click_link",
                description="Click Track Application Status link",
                role="link",
                role_name="Track Application Status",
                css_selectors=['a:has-text("Track Application Status")'],
                wait_after_ms=1500,
                wait_for_networkidle=True,
                max_attempts=10,
            ),
        ],
    ),
    
    "refund_not_received": PageDefinition(
        page_id="refund_not_received",
        display_name="Intimation - Refund Not Received",
        url_fragments=["refund.gst.gov.in", "intmtRfdNotReceived"],
        category="refunds",
        keywords=["refund", "intimation", "not received"],
        description="Intimation on account of refund not received",
        implemented=True,
        navigation_steps=[
            NavigationStep(
                action="click_dropdown",
                description="Click Services dropdown",
                role="link",
                role_name="Services",
                css_selectors=['a.dropdown-toggle:has-text("Services")'],
                wait_after_ms=1000,
                wait_for_networkidle=False,
                max_attempts=12,
            ),
            NavigationStep(
                action="click_link",
                description="Click Refunds in dropdown menu",
                role="link",
                role_name="Refunds",
                css_selectors=['a:has-text("Refunds")'],
                wait_after_ms=1000,
                wait_for_networkidle=True,
                max_attempts=12,
            ),
            NavigationStep(
                action="click_link",
                description="Click Intimation on account of Refund not received link",
                css_selectors=['a:has-text("Intimation on account of Refund not received")'],
                wait_after_ms=1500,
                wait_for_networkidle=True,
                max_attempts=10,
            ),
        ],
    ),

    
    # Track Return Status - fully implemented
    "track_return_status": PageDefinition(
        page_id="track_return_status",
        display_name="Track Return Status",
        url_fragments=["return.gst.gov.in", "track", "status"],
        category="returns",
        keywords=["track", "status", "return status", "filing status"],
        description="Track status of filed returns",
        implemented=True,
        navigation_steps=[
            NavigationStep(
                action="click_dropdown",
                description="Click Services dropdown",
                role="link",
                role_name="Services",
                role_exact=True,
                css_selectors=['a.dropdown-toggle:has-text("Services")'],
                wait_after_ms=1000,
                wait_for_networkidle=False,
                max_attempts=12,
            ),
            NavigationStep(
                action="click_link",
                description="Click Returns in dropdown menu",
                role="link",
                role_name="Returns",
                role_exact=True,
                css_selectors=['a:has-text("Returns")'],
                wait_after_ms=1000,
                wait_for_networkidle=True,
                max_attempts=12,
            ),
            NavigationStep(
                action="click_link",
                description="Click Track Return Status link",
                role="link",
                role_name="Track Return Status",
                role_exact=True,
                css_selectors=['a:has-text("Track Return Status")'],
                wait_after_ms=1500,
                wait_for_networkidle=True,
                max_attempts=10,
            ),
            NavigationStep(
                action="verify_url",
                description="Verify on Track Return Status page",
                url_fragment="trackreturnstatus",
            ),
        ],
    ),
}


# ============================================================================
# Helper Functions
# ============================================================================

def get_page_definition(page_id: str) -> Optional[PageDefinition]:
    """Get page definition by ID"""
    return NAVIGATION_REGISTRY.get(page_id)


def get_all_pages() -> List[PageDefinition]:
    """Get all registered pages"""
    return list(NAVIGATION_REGISTRY.values())


def get_implemented_pages() -> List[PageDefinition]:
    """Get only implemented pages"""
    return [p for p in NAVIGATION_REGISTRY.values() if p.implemented]


# Curated quick-navigation list for high-signal pages used frequently in UI.
# Keep top priorities first, then other important pages only.
QUICK_NAV_TOP_PAGE_IDS: List[str] = [
    "notice_dashboard",   # View Notices and Orders
    "payment",            # Create Challan
]

QUICK_NAV_IMPORTANT_PAGE_IDS: List[str] = [
    "returns_dashboard",
    "ecl",
    "credit_ledger",
    "tds_tcs_credit_received",
    "track_return_status",
    "view_filed_returns",
    "ims_dashboard",
    "saved_challan",
    "challan_history",
    "notices_intimations",
    "certificates",
    "refund_dashboard",
    "track_application_status_refund",
]


def get_quick_nav_pages() -> List[PageDefinition]:
    """Get curated, ordered quick-navigation pages for the UI dropdown."""
    implemented_by_id = {
        p.page_id: p for p in NAVIGATION_REGISTRY.values() if p.implemented
    }

    ordered_ids: List[str] = []
    for page_id in QUICK_NAV_TOP_PAGE_IDS + QUICK_NAV_IMPORTANT_PAGE_IDS:
        if page_id not in ordered_ids:
            ordered_ids.append(page_id)

    quick_pages: List[PageDefinition] = []
    for page_id in ordered_ids:
        page = implemented_by_id.get(page_id)
        if page:
            quick_pages.append(page)

    return quick_pages


def get_pages_by_category(category: str) -> List[PageDefinition]:
    """Get pages in a specific category"""
    return [p for p in NAVIGATION_REGISTRY.values() if p.category == category]


NAVIGATION_QUERY_STOPWORDS = {
    "go", "to", "open", "navigate", "show", "me", "take", "page", "screen", "link"
}

NAVIGATION_ALIAS_EXPANSIONS = {
    "ecl": "electronic cash ledger",
    "ecrl": "electronic credit reversal and re-claimed statement",
    "ims": "invoice management system",
    "itc": "input tax credit",
    "rcm": "reverse charge",
    "rfn": "reference filing number",
    "gstp": "gst practitioner",
    "pmt": "payment",
}


def _normalize_navigation_query(text: str) -> str:
    """Normalize free-text input for reliable page matching."""
    t = (text or "").lower().strip()
    t = re.sub(r"[^a-z0-9\s/_-]", " ", t)
    t = t.replace("/", " ").replace("_", " ").replace("-", " ")
    t = re.sub(r"\s+", " ", t).strip()
    return t


def _expand_navigation_aliases(tokens: List[str]) -> List[str]:
    expanded: List[str] = []
    for token in tokens:
        expanded.extend(NAVIGATION_ALIAS_EXPANSIONS.get(token, token).split())
    return expanded


def _query_tokens(query: str) -> List[str]:
    t = _normalize_navigation_query(query)
    tokens = [x for x in t.split() if x and x not in NAVIGATION_QUERY_STOPWORDS]
    return _expand_navigation_aliases(tokens)


def _page_search_text(page: PageDefinition) -> str:
    """Build searchable text corpus for one page definition."""
    chunks: List[str] = [
        page.page_id.replace("_", " "),
        page.display_name,
        page.category,
        " ".join(page.keywords),
        " ".join(page.url_fragments),
    ]
    return _normalize_navigation_query(" ".join(chunks))


def _build_flexible_phrase_regex(tokens: List[str]) -> Optional[re.Pattern[str]]:
    if not tokens:
        return None
    # Allow punctuation/whitespace between words: "track return status" ~= "track-return/status"
    phrase = r"\b" + r"[\s_/-]*".join(re.escape(t) for t in tokens) + r"\b"
    return re.compile(phrase, flags=re.IGNORECASE)


def _score_page_match(query: str, query_tokens: List[str], page: PageDefinition) -> float:
    """Compute weighted score for a page given query text."""
    if not query_tokens:
        return 0.0

    q_norm = _normalize_navigation_query(query)
    pid_norm = _normalize_navigation_query(page.page_id.replace("_", " "))
    name_norm = _normalize_navigation_query(page.display_name)
    text = _page_search_text(page)

    score = 0.0

    # Strong exact matches
    if q_norm == pid_norm:
        score += 140.0
    if q_norm == name_norm:
        score += 130.0

    # Phrase-level match
    phrase_rx = _build_flexible_phrase_regex(query_tokens)
    if phrase_rx and phrase_rx.search(name_norm):
        score += 95.0
    elif phrase_rx and phrase_rx.search(text):
        score += 80.0

    # Token coverage with bonuses for key fields
    token_hits = 0
    for tok in query_tokens:
        tok_rx = re.compile(rf"\\b{re.escape(tok)}\\b", flags=re.IGNORECASE)
        if tok_rx.search(text):
            token_hits += 1
            score += 12.0
            if tok_rx.search(name_norm):
                score += 8.0
            if tok_rx.search(pid_norm):
                score += 5.0

    coverage = token_hits / max(len(query_tokens), 1)
    score += coverage * 25.0

    # Prioritize implemented pages when score tie is close.
    if page.implemented:
        score += 3.0

    return score


def match_pages_by_query(
    query: str,
    *,
    include_unimplemented: bool = True,
    limit: int = 5,
) -> List[Tuple[PageDefinition, float]]:
    """Return top page matches with scores for a navigation query."""
    tokens = _query_tokens(query)
    if not tokens:
        return []

    scored: List[Tuple[PageDefinition, float]] = []
    for page in NAVIGATION_REGISTRY.values():
        if not include_unimplemented and not page.implemented:
            continue
        s = _score_page_match(query, tokens, page)
        if s > 0:
            scored.append((page, s))

    scored.sort(key=lambda item: item[1], reverse=True)
    return scored[: max(1, limit)]


def get_page_name_suggestions(query: str, limit: int = 5) -> List[str]:
    """Get user-facing page name suggestions for ambiguous/unknown queries."""
    matches = match_pages_by_query(query, include_unimplemented=True, limit=limit)
    return [m[0].display_name for m in matches]


def find_page_by_name(query: str) -> Optional[PageDefinition]:
    """
    Find page definition by weighted regex-aware matching on:
    page id, display name, keywords, category, and URL fragments.

    Matching behavior:
    1) exact page_id / exact display_name
    2) flexible phrase regex (supports spaces/slashes/hyphens)
    3) token-based weighted scoring

    Returns None if no confident match found.
    """
    q = _normalize_navigation_query(query)
    if not q:
        return None

    # Fast exact checks first.
    for page in NAVIGATION_REGISTRY.values():
        if _normalize_navigation_query(page.display_name) == q:
            return page

    if q in NAVIGATION_REGISTRY:
        return NAVIGATION_REGISTRY[q]

    q_pid = q.replace(" ", "_")
    if q_pid in NAVIGATION_REGISTRY:
        return NAVIGATION_REGISTRY[q_pid]

    matches = match_pages_by_query(query, include_unimplemented=True, limit=3)
    if not matches:
        return None

    top_page, top_score = matches[0]
    second_score = matches[1][1] if len(matches) > 1 else -1.0

    # Confidence threshold with ambiguity gap check.
    if top_score >= 55.0 and (top_score - second_score >= 8.0):
        return top_page

    # When ambiguous but close scores, prefer pages with "dashboard" or "view" keywords
    # (these are typically more general landing pages)
    if top_score >= 70.0 and second_score > 0 and (top_score - second_score < 8.0):
        # Prefer dashboard/view/main pages, then create pages, then others
        priority_keywords = [
            {"dashboard", "view", "main", "home"},  # Landing pages
            {"create", "new"},  # Action pages
        ]
        
        for keywords_set in priority_keywords:
            top_has_keyword = bool(keywords_set & set(top_page.keywords))
            
            if top_has_keyword:
                return top_page
            
            # Check subsequent matches
            for i in range(1, min(3, len(matches))):
                candidate_page = matches[i][0]
                candidate_has_keyword = bool(keywords_set & set(candidate_page.keywords))
                
                if candidate_has_keyword and not top_has_keyword:
                    return candidate_page

    return None
