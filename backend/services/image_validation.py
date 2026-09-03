"""
Detects a corrupted/blank IGDB image asset before it's ever shown to a
user.

Confirmed live: "Chaos Warrior"'s own igdb_artwork_url is a genuine,
valid-JPEG, 200-OK image (1920x620, image/jpeg) that is nonetheless
entirely solid black — not a broken link (HTTP status, content-type,
and dimensions are all fine), just corrupted source data on IGDB's
side. No existing signal available at ingest time can catch this; only
looking at the actual pixels can.

A real screenshot/cover/artwork's grayscale pixel standard deviation is
typically 30-90+ even for a predominantly dark image (confirmed live:
a legitimately mostly-black game cover still measured ~78) — a
near-uniform corrupted asset measures at or extremely close to 0
(confirmed: Chaos Warrior's blank artwork measured exactly 0.0).
"""
import io
import logging

import httpx
from PIL import Image, ImageStat

logger = logging.getLogger(__name__)

#: Set well below any real image's expected range, with headroom for JPEG
#: compression noise on an otherwise-solid frame.
BLANK_IMAGE_STDDEV_THRESHOLD = 3.0

IMAGE_VALIDATION_TIMEOUT_SECONDS = 10.0


async def is_likely_blank_image(url: str, *, timeout: float = IMAGE_VALIDATION_TIMEOUT_SECONDS) -> bool:
    """
    Fetch and pixel-analyze an image URL. True only when the image is
    clearly near-uniform in color.

    Fails safe: any fetch/decode error returns False — never treat "we
    couldn't check" as "it's blank," which would silently null out a
    perfectly good image on a transient network hiccup, the opposite of
    this function's purpose.
    """
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.get(url)
            resp.raise_for_status()
            img = Image.open(io.BytesIO(resp.content)).convert("L")
            stat = ImageStat.Stat(img)
            return stat.stddev[0] < BLANK_IMAGE_STDDEV_THRESHOLD
    except Exception:
        logger.warning("Could not validate image %r for blankness (treating as OK)", url, exc_info=True)
        return False
