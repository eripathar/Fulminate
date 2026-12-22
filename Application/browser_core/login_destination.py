"""Credential destination checks shared by normal and adopted GST login."""
from urllib.parse import urlsplit


_GST_PORTAL_HOSTS = frozenset({
    "gst.gov.in", "www.gst.gov.in", "services.gst.gov.in", "return.gst.gov.in",
    "gstr2b.gst.gov.in", "payment.gst.gov.in", "reg.gst.gov.in", "refund.gst.gov.in",
    "statement.gst.gov.in", "prodcc.gst.gov.in",
})


def is_trusted_https_origin(url: str, hosts: frozenset[str]) -> bool:
    try:
        target = urlsplit(url)
        return (target.scheme == "https" and target.hostname in hosts
                and target.port in (None, 443) and not target.username and not target.password)
    except (ValueError, TypeError, AttributeError):
        return False


def is_gst_portal_url(url: str) -> bool:
    return is_trusted_https_origin(url, _GST_PORTAL_HOSTS)


def select_gst_page(current, context, *, allow_blank: bool = False, allow_rebind: bool = True):
    """Keep the current GST tab or rebind within the same owned context."""
    def eligible(page, *, blank: bool = False) -> bool:
        try:
            if page is None or page.is_closed():
                return False
            if blank and page.url == "about:blank":
                return True
            return is_gst_portal_url(page.url)
        except (ValueError, AttributeError):
            return False

    if eligible(current, blank=allow_blank):
        return current
    if not allow_rebind or context is None:
        return None
    try:
        pages = context.pages
    except Exception:
        return None
    return next((page for page in reversed(pages) if eligible(page)), None)


def is_gst_home_url(url: str) -> bool:
    """Match only the public HTTPS GST Home destination."""
    try:
        target = urlsplit(str(url))
        return (target.scheme == "https" and target.hostname in {"gst.gov.in", "www.gst.gov.in"}
                and target.port in (None, 443) and not target.username and not target.password
                and target.path in ("", "/"))
    except (ValueError, AttributeError):
        return False


def trusted_login_destination(page, frame=None) -> bool:
    try:
        target = urlsplit(str(page.url))
        if (target.scheme != "https" or target.hostname != "services.gst.gov.in"
                or target.port not in (None, 443) or target.username or target.password
                or target.path.rstrip("/") != "/services/login"):
            return False
        if frame is not None:
            source = urlsplit(str(frame.url))
            return (source.scheme == "https" and source.hostname == "services.gst.gov.in"
                    and source.port in (None, 443) and not source.username and not source.password)
        return True
    except (ValueError, AttributeError):
        return False


def require_login_destination(page, frame=None) -> None:
    if not trusted_login_destination(page, frame):
        raise RuntimeError("GST login is not on the trusted portal. Start login again.")
