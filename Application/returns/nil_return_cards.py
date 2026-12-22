from __future__ import annotations

import asyncio
import re


async def find_settled_return_card(page, selectors: tuple[str, ...], *, markers: tuple[str, ...]):
    """Prefer the owning return selector, never a richer dashboard ancestor."""
    for _ in range(16):
        best = None
        for selector in selectors:
            candidates = []
            matches = page.locator(selector)
            try:
                count = await matches.count()
            except Exception:
                continue
            for index in range(count):
                candidate = matches.nth(index)
                try:
                    if not await candidate.is_visible():
                        continue
                    text = re.sub(r"\s+", " ", str(await candidate.inner_text() or "")).strip().upper()
                    candidates.append((len(text), candidate, any(marker in text for marker in markers)))
                except Exception:
                    continue
            if candidates:
                # Selectors are ordered from return-specific to fallback. Within
                # one selector, the smallest container avoids sibling returns.
                _, best, settled = min(candidates, key=lambda item: item[0])
                if settled:
                    return best
                break
        await asyncio.sleep(0.5)
    return best
