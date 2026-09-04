"""
Detects a corrupted or badly-composed IGDB image asset before it's ever
shown to a user.

Two distinct failure modes, confirmed live against real catalog rows —
neither is a broken link (HTTP status, content-type, and dimensions are
all fine on both):

1. Outright corruption — "Chaos Warrior"'s own igdb_artwork_url is a
   genuine, valid-JPEG, 200-OK image that is nonetheless entirely solid
   black. A real screenshot/cover/artwork's grayscale pixel standard
   deviation is typically 30-90+ even for a predominantly dark image
   (confirmed live: a legitimately mostly-black game cover still measured
   ~78) — a near-uniform corrupted asset measures at or extremely close
   to 0 (confirmed: exactly 0.0).
2. Real content, badly composed — "Hitherto: School of Swordcery and
   Shieldjuration"'s artwork crams its actual illustration into the left
   ~20% of a 1920x620 frame, leaving ~80% blank notebook-paper
   background. The image AS A WHOLE has real pixel variance (a genuine
   illustration exists), so check #1 alone doesn't catch it — splitting
   the frame into a grid and checking what fraction of cells are
   themselves near-uniform does. Confirmed live: Hitherto's own artwork
   measured 67% flat cells; a real, well-composed dark/atmospheric image
   ("Penguin Fury", genuine fire and smoke covering much of the frame)
   measured only 38% — comfortable margin on both sides of the threshold
   below.
"""
import io
import logging

import httpx
from PIL import Image, ImageStat

logger = logging.getLogger(__name__)

#: Set well below any real image's expected range, with headroom for JPEG
#: compression noise on an otherwise-solid frame.
BLANK_IMAGE_STDDEV_THRESHOLD = 3.0

#: A fixed (8, 3) grid was originally tuned for one assumed shape, IGDB's
#: 1920x620 landscape crop. Confirmed live this was wrong: real
#: igdb_artwork_url assets vary widely (1635x1080, 1920x1080, and 1920x620
#: all seen on real catalog rows) — IGDB's t_1080p transform preserves the
#: source's own aspect ratio, it doesn't normalize to one shape. A grid
#: sized for 3.1:1 sliced into badly distorted tiles on a 1.5:1 or 1.78:1
#: image. These targets reproduce the original (8, 3) grid exactly for a
#: 1920x620 image (1920/240=8, 620/207≈3) while scaling sensibly for any
#: other real aspect ratio — see _dead_space_grid_for below.
DEAD_SPACE_TARGET_TILE_WIDTH = 240
DEAD_SPACE_TARGET_TILE_HEIGHT = 207
DEAD_SPACE_MIN_GRID = (3, 2)  # floor so a small/odd image still gets a meaningful grid
DEAD_SPACE_TILE_STDDEV_THRESHOLD = 8.0
DEAD_SPACE_RATIO_THRESHOLD = 0.55


def _dead_space_grid_for(width: int, height: int) -> tuple[int, int]:
    """Tile grid sized to the image's own dimensions, not a fixed assumed
    shape — aims for roughly DEAD_SPACE_TARGET_TILE_WIDTH x
    DEAD_SPACE_TARGET_TILE_HEIGHT tiles regardless of the source's aspect
    ratio."""
    min_w, min_h = DEAD_SPACE_MIN_GRID
    grid_w = max(min_w, round(width / DEAD_SPACE_TARGET_TILE_WIDTH))
    grid_h = max(min_h, round(height / DEAD_SPACE_TARGET_TILE_HEIGHT))
    return grid_w, grid_h


IMAGE_VALIDATION_TIMEOUT_SECONDS = 10.0


def _is_mostly_dead_space(img: Image.Image) -> bool:
    """True when a large fraction of the frame is itself near-uniform,
    even though the image as a whole has real content somewhere in it."""
    w, h = img.size
    grid_w, grid_h = _dead_space_grid_for(w, h)
    tile_w, tile_h = max(1, w // grid_w), max(1, h // grid_h)

    flat_tiles = 0
    total_tiles = 0
    for i in range(grid_w):
        for j in range(grid_h):
            box = (i * tile_w, j * tile_h, (i + 1) * tile_w, (j + 1) * tile_h)
            tile = img.crop(box)
            if not tile.getbbox():
                continue
            total_tiles += 1
            if ImageStat.Stat(tile).stddev[0] < DEAD_SPACE_TILE_STDDEV_THRESHOLD:
                flat_tiles += 1

    return total_tiles > 0 and (flat_tiles / total_tiles) > DEAD_SPACE_RATIO_THRESHOLD


async def is_likely_unusable_artwork(url: str, *, timeout: float = IMAGE_VALIDATION_TIMEOUT_SECONDS) -> bool:
    """
    Fetch and pixel-analyze an image URL. True when the image is either
    clearly near-uniform in color (corrupted) or mostly dead space (real
    content, badly composed for a landscape thumbnail) — see the module
    docstring for both confirmed-live cases.

    Fails safe: any fetch/decode error returns False — never treat "we
    couldn't check" as "it's unusable," which would silently null out a
    perfectly good image on a transient network hiccup, the opposite of
    this function's purpose.
    """
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.get(url)
            resp.raise_for_status()
            img = Image.open(io.BytesIO(resp.content)).convert("L")
            stat = ImageStat.Stat(img)
            if stat.stddev[0] < BLANK_IMAGE_STDDEV_THRESHOLD:
                return True
            return _is_mostly_dead_space(img)
    except Exception:
        logger.warning("Could not validate image %r (treating as OK)", url, exc_info=True)
        return False
