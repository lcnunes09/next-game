"""
Tests for services.image_validation.is_likely_blank_image.

Confirmed live: IGDB's own artworks field can hold a genuine, valid-JPEG,
200-OK image ("Chaos Warrior") that is nonetheless entirely solid black —
no existing signal (HTTP status, content-type, width/height) catches this,
only a pixel-level check does.
"""
import io

import httpx
import respx
from PIL import Image

from services.image_validation import is_likely_blank_image

URL = "https://images.igdb.com/igdb/image/upload/t_1080p/blank.jpg"


def _jpeg_bytes(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.save(buf, format="JPEG")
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


class TestIsLikelyBlankImage:
    async def test_flags_a_solid_color_image_as_blank(self):
        with respx.mock:
            respx.get(URL).mock(return_value=httpx.Response(200, content=_solid_color_image()))
            assert await is_likely_blank_image(URL) is True

    async def test_does_not_flag_a_real_varied_image(self):
        with respx.mock:
            respx.get(URL).mock(return_value=httpx.Response(200, content=_real_looking_image()))
            assert await is_likely_blank_image(URL) is False

    async def test_fails_safe_on_http_error_status(self):
        """A 404/500 must never be treated as 'blank' — that's a broken
        link, not corrupted content, and this function's job is only the
        latter."""
        with respx.mock:
            respx.get(URL).mock(return_value=httpx.Response(404))
            assert await is_likely_blank_image(URL) is False

    async def test_fails_safe_on_connection_error(self):
        with respx.mock:
            respx.get(URL).mock(side_effect=httpx.ConnectError("down"))
            assert await is_likely_blank_image(URL) is False

    async def test_fails_safe_on_undecodable_content(self):
        """Not a valid image at all (e.g. an HTML error page served with a
        200) — must not raise, must not be treated as blank."""
        with respx.mock:
            respx.get(URL).mock(return_value=httpx.Response(200, content=b"not an image"))
            assert await is_likely_blank_image(URL) is False

    async def test_fails_safe_on_timeout(self):
        with respx.mock:
            respx.get(URL).mock(side_effect=httpx.TimeoutException("timed out"))
            assert await is_likely_blank_image(URL) is False
