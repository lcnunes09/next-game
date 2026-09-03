"""
Tests for services.image_validation.is_likely_unusable_artwork.

Two distinct failure modes, both confirmed live against real catalog rows:
1. Corrupted — IGDB's own artworks field can hold a genuine, valid-JPEG,
   200-OK image ("Chaos Warrior") that is nonetheless entirely solid
   black. No existing signal (HTTP status, content-type, width/height)
   catches this, only a pixel-level check does.
2. Badly composed — real content crammed into a small corner of an
   otherwise-blank 1920x620 frame ("Hitherto: School of Swordcery and
   Shieldjuration"). The image as a whole has real variance, so the
   corruption check alone misses it; a per-tile check catches it.
"""
import io

import httpx
import respx
from PIL import Image

from services.image_validation import is_likely_unusable_artwork, DEAD_SPACE_TILE_GRID

URL = "https://images.igdb.com/igdb/image/upload/t_1080p/artwork.jpg"

# Matches the real igdb_artwork_url dimensions this function is always
# actually called against.
WIDTH, HEIGHT = 1920, 620


def _jpeg_bytes(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=95)
    return buf.getvalue()


def _solid_color_image() -> bytes:
    return _jpeg_bytes(Image.new("RGB", (400, 300), color=(0, 0, 0)))


def _real_looking_image() -> bytes:
    """A checkerboard has real pixel variance, unlike a corrupted/blank
    asset — stands in for a genuine screenshot/cover without needing a
    real downloaded fixture."""
    img = Image.new("RGB", (400, 300))
    pixels = img.load()
    for x in range(400):
        for y in range(300):
            pixels[x, y] = (255, 255, 255) if (x // 20 + y // 20) % 2 == 0 else (0, 0, 0)
    return _jpeg_bytes(img)


def _checkerboard(img: Image.Image, box: tuple[int, int, int, int]) -> None:
    x0, y0, x1, y1 = box
    pixels = img.load()
    for x in range(x0, x1):
        for y in range(y0, y1):
            pixels[x, y] = (255, 255, 255) if (x // 15 + y // 15) % 2 == 0 else (0, 0, 0)


def _dead_space_image() -> bytes:
    """Mirrors the confirmed-live Hitherto case: real content (a
    checkerboard, standing in for a real illustration) confined to a
    small corner of the frame, the rest a flat, near-uniform background —
    22 of 24 grid cells flat (~92%), well past the threshold."""
    img = Image.new("RGB", (WIDTH, HEIGHT), color=(230, 225, 220))
    grid_w, grid_h = DEAD_SPACE_TILE_GRID
    tile_w, tile_h = WIDTH // grid_w, HEIGHT // grid_h
    _checkerboard(img, (0, 0, tile_w, HEIGHT))  # leftmost column only
    return _jpeg_bytes(img)


def _atmospheric_image() -> bytes:
    """Mirrors the confirmed-live Penguin Fury case: a real, well-composed
    image where roughly half the frame is legitimately textured (a subject
    and background detail) and half is a flatter background — 12 of 24
    grid cells flat (50%), under the threshold."""
    img = Image.new("RGB", (WIDTH, HEIGHT), color=(20, 10, 10))
    _checkerboard(img, (0, 0, WIDTH // 2, HEIGHT))  # left half textured
    return _jpeg_bytes(img)


class TestIsLikelyUnusableArtwork:
    async def test_flags_a_solid_color_image(self):
        with respx.mock:
            respx.get(URL).mock(return_value=httpx.Response(200, content=_solid_color_image()))
            assert await is_likely_unusable_artwork(URL) is True

    async def test_does_not_flag_a_real_varied_image(self):
        with respx.mock:
            respx.get(URL).mock(return_value=httpx.Response(200, content=_real_looking_image()))
            assert await is_likely_unusable_artwork(URL) is False

    async def test_flags_real_content_crammed_into_a_corner_of_an_otherwise_blank_frame(self):
        with respx.mock:
            respx.get(URL).mock(return_value=httpx.Response(200, content=_dead_space_image()))
            assert await is_likely_unusable_artwork(URL) is True

    async def test_does_not_flag_a_legitimately_atmospheric_image(self):
        """A real image can have large dark/flat regions (fire, smoke,
        night sky) without being badly composed — only a LARGE majority of
        the frame being dead space should trigger this."""
        with respx.mock:
            respx.get(URL).mock(return_value=httpx.Response(200, content=_atmospheric_image()))
            assert await is_likely_unusable_artwork(URL) is False

    async def test_fails_safe_on_http_error_status(self):
        """A 404/500 must never be treated as 'unusable' — that's a broken
        link, not corrupted/badly-composed content, and this function's
        job is only the latter."""
        with respx.mock:
            respx.get(URL).mock(return_value=httpx.Response(404))
            assert await is_likely_unusable_artwork(URL) is False

    async def test_fails_safe_on_connection_error(self):
        with respx.mock:
            respx.get(URL).mock(side_effect=httpx.ConnectError("down"))
            assert await is_likely_unusable_artwork(URL) is False

    async def test_fails_safe_on_undecodable_content(self):
        """Not a valid image at all (e.g. an HTML error page served with a
        200) — must not raise, must not be treated as unusable."""
        with respx.mock:
            respx.get(URL).mock(return_value=httpx.Response(200, content=b"not an image"))
            assert await is_likely_unusable_artwork(URL) is False

    async def test_fails_safe_on_timeout(self):
        with respx.mock:
            respx.get(URL).mock(side_effect=httpx.TimeoutException("timed out"))
            assert await is_likely_unusable_artwork(URL) is False
