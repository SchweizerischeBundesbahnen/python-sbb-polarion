"""Container test of PolarionUiBrowser: the fonts Chromium uses and the screenshot scale. Needs Docker, but no Polarion.

Run with ``uv run tox -e container``, which sets ``PSP_CONTAINER_TESTS=1``. CI runs it in the ``container-tests`` job.
"""

from __future__ import annotations

import os
import struct
import tempfile
import unittest
import urllib.parse
from pathlib import Path
from typing import TYPE_CHECKING
from unittest.mock import patch

from python_sbb_polarion.testing.ui_browser import PolarionUiBrowser


if TYPE_CHECKING:
    from playwright.sync_api import CDPSession, Page

    from python_sbb_polarion.types import JsonDict


FAMILIES: tuple[str, ...] = ("Segoe UI", "Tahoma", "Verdana")
POLARION_STACK: str = '"Segoe UI", "Open Sans", "Helvetica Neue", Verdana, Arial, sans-serif'
BOX_WIDTH: int = 300
BOX_HEIGHT: int = 40


def _page_html() -> str:
    paragraphs: list[str] = [f"<p id='{family.replace(' ', '-')}' style='font-family:\"{family}\"'>Export to PDF</p>" for family in FAMILIES]
    bold: list[str] = [f"<b id='{family.replace(' ', '-')}-bold' style='font-family:\"{family}\"'>Default</b>" for family in FAMILIES]
    stack: str = f"<p id='polarion' style='font-family:{POLARION_STACK}'>Select one of style packages</p>"
    box: str = f"<div id='box' style='width:{BOX_WIDTH}px;height:{BOX_HEIGHT}px;background:#eee'></div>"
    return "".join([*paragraphs, *bold, stack, box])


def _platform_fonts(page: Page, selector: str) -> list[str]:
    cdp: CDPSession = page.context.new_cdp_session(page)
    cdp.send("DOM.enable")
    cdp.send("CSS.enable")
    root: JsonDict = cdp.send("DOM.getDocument")["root"]
    node: int = cdp.send("DOM.querySelector", {"nodeId": root["nodeId"], "selector": selector})["nodeId"]
    fonts: list[JsonDict] = cdp.send("CSS.getPlatformFontsForNode", {"nodeId": node})["fonts"]
    return [str(font["postScriptName"]) for font in fonts]


def _png_size(path: Path) -> tuple[int, int]:
    # The IHDR chunk follows the 8-byte signature and its own 8-byte header.
    width: int
    height: int
    width, height = struct.unpack(">II", path.read_bytes()[16:24])
    return width, height


@unittest.skipUnless(os.environ.get("PSP_CONTAINER_TESTS"), "needs Docker: run tox -e container")
class TestUiBrowserFonts(unittest.TestCase):
    """Start the real browser container and render a static page, with the Polarion login skipped."""

    browser: PolarionUiBrowser
    page: Page

    @classmethod
    def setUpClass(cls) -> None:
        cls.enterClassContext(patch.object(PolarionUiBrowser, "_PolarionUiBrowser__log_in"))
        cls.browser = PolarionUiBrowser("", "user", "password")
        cls.addClassCleanup(cls.browser.close)
        cls.browser.start()
        cls.page = cls.browser.open_page("data:text/html," + urllib.parse.quote(_page_html()))

    def test_polarion_families_render_in_selawik(self) -> None:
        """Test that the families Polarion asks for, which the image lacks, render in Selawik."""
        for family in FAMILIES:
            with self.subTest(family=family):
                self.assertEqual(["Selawik-Regular"], _platform_fonts(self.page, f"#{family.replace(' ', '-')}"))
                self.assertEqual(["Selawik-Bold"], _platform_fonts(self.page, f"#{family.replace(' ', '-')}-bold"))

    def test_polarion_font_stack_renders_in_selawik(self) -> None:
        """Test that the font stack of Polarion stops at Selawik, not at Liberation Sans."""
        self.assertEqual(["Selawik-Regular"], _platform_fonts(self.page, "#polarion"))

    def test_screenshots_have_twice_the_css_pixels(self) -> None:
        """Test that an element screenshot is twice as wide and as high as the element."""
        with tempfile.TemporaryDirectory() as folder:
            path: Path = Path(folder) / "box.png"
            self.page.locator("#box").screenshot(path=path)

            self.assertEqual((2 * BOX_WIDTH, 2 * BOX_HEIGHT), _png_size(path))
