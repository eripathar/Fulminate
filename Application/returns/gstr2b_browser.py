from Application.returns._dashboard_restore import restore_returns_dashboard_state


async def click_download_within_gstr2b_card(
    session, format_type: str = "excel"
):
    from Application.returns.gstr2b_card import (
        click_download_within_gstr2b_card as _impl,
    )

    return await _impl(session, format_type=format_type)


async def download_gstr2b(
    session,
    format_type: str = "excel",
    io_context=None,
):
    from Application.returns.gstr2b_download_page import download_gstr2b as _impl

    return await _impl(session, format_type=format_type, io_context=io_context)
