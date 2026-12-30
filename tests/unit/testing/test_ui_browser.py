"""Unit tests for PolarionUiBrowser. Playwright and the Playwright container are replaced by mocks."""

from __future__ import annotations

import io
import re
import tarfile
import unittest
from pathlib import Path
from typing import IO
from unittest.mock import MagicMock, call, patch

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

from python_sbb_polarion.testing.ui_browser import (
    MISSING_HEIGHT_SCRIPT,
    PASSWORD_FIELD,
    USERNAME_FIELD,
    VIEWPORT_HEIGHT,
    VIEWPORT_WIDTH,
    PolarionUiBrowser,
    _fonts_archive,
    _playwright_driver_version,
)


MODULE: str = "python_sbb_polarion.testing.ui_browser"


class TestPlaywrightDriverVersion(unittest.TestCase):
    """Test reading the version of the driver bundled with Playwright."""

    def test_reads_the_bundled_driver(self) -> None:
        """Test that the installed Playwright package still holds the driver at the expected path."""
        driver_version: str = _playwright_driver_version()

        self.assertRegex(driver_version, re.compile(r"^\d+\.\d+\.\d+$"))


class TestFontsArchive(unittest.TestCase):
    """Test the archive of the fonts for the browser container."""

    def test_holds_the_fonts_the_license_and_the_rule(self) -> None:
        """Test that the archive puts the fonts and their license in one folder and the rule where fontconfig reads it."""
        with tarfile.open(fileobj=io.BytesIO(_fonts_archive())) as archive:
            names: list[str] = archive.getnames()
            rule_file: IO[bytes] | None = archive.extractfile("etc/fonts/conf.d/99-polarion-fonts.conf")
            assert rule_file is not None
            rule: bytes = rule_file.read()

        self.assertEqual(
            [
                "usr/share/fonts/truetype/polarion",
                "etc/fonts/conf.d/99-polarion-fonts.conf",
                "usr/share/fonts/truetype/polarion/LICENSE.txt",
                "usr/share/fonts/truetype/polarion/selawk.ttf",
                "usr/share/fonts/truetype/polarion/selawkb.ttf",
                "usr/share/fonts/truetype/polarion/selawkl.ttf",
                "usr/share/fonts/truetype/polarion/selawksb.ttf",
                "usr/share/fonts/truetype/polarion/selawksl.ttf",
            ],
            names,
        )
        self.assertIn(b"<string>Segoe UI</string>", rule)


def _fluent_container() -> MagicMock:
    container: MagicMock = MagicMock()
    for method in ("with_exposed_ports", "with_kwargs", "with_command"):
        getattr(container, method).return_value = container
    container.get_container_host_ip.return_value = "localhost"
    container.get_exposed_port.return_value = 49153
    container.get_wrapped_container.return_value.put_archive.return_value = True
    container.exec.return_value.exit_code = 0
    return container


class TestStartAndClose(unittest.TestCase):
    """Test start, open_page and close."""

    def setUp(self) -> None:
        self.container: MagicMock = _fluent_container()
        self.playwright: MagicMock = MagicMock()
        self.browser: MagicMock = self.playwright.chromium.connect.return_value
        self.context: MagicMock = self.browser.new_context.return_value
        self.page: MagicMock = self.context.new_page.return_value
        self.driver_version: MagicMock = self.enterContext(patch(f"{MODULE}._playwright_driver_version", return_value="1.64.1"))
        self.enterContext(patch(f"{MODULE}.wait_for_logs"))
        self.enterContext(patch(f"{MODULE}.secrets.token_urlsafe", return_value="random-token"))
        self.docker_container: MagicMock = self.enterContext(patch(f"{MODULE}.DockerContainer", return_value=self.container))
        sync_playwright: MagicMock = self.enterContext(patch(f"{MODULE}.sync_playwright"))
        sync_playwright.return_value.start.return_value = self.playwright

    def test_start_runs_the_pinned_image_and_logs_in(self) -> None:
        """Test that start uses the Playwright version for the image and fills the login form."""
        browser: PolarionUiBrowser = PolarionUiBrowser("http://localhost/", "user", "secret")

        browser.start()

        self.docker_container.assert_called_once_with(image="mcr.microsoft.com/playwright:v1.64.1-noble")
        self.container.with_command.assert_called_once_with("npx -y playwright@1.64.1 run-server --port 3000 --host 0.0.0.0 --path /random-token --unsafe")
        self.playwright.chromium.connect.assert_called_once_with(
            "ws://localhost:49153/random-token",
            expose_network="*",
            headers={"x-playwright-launch-options": '{"args": ["--disable-lcd-text"]}'},
        )
        self.browser.new_context.assert_called_once_with(viewport={"width": VIEWPORT_WIDTH, "height": VIEWPORT_HEIGHT}, device_scale_factor=2)
        self.page.goto.assert_called_once_with("http://localhost/polarion/")
        self.page.fill.assert_has_calls([call(USERNAME_FIELD, "user"), call(PASSWORD_FIELD, "secret")])
        self.page.close.assert_called_once_with()

    def test_start_strips_the_prerelease_suffix_only_from_the_image(self) -> None:
        """Test that a prerelease driver uses the release image tag but keeps the exact version for npx."""
        self.driver_version.return_value = "1.65.0-beta.2"
        browser: PolarionUiBrowser = PolarionUiBrowser("http://localhost", "user", "secret")

        browser.start()

        self.docker_container.assert_called_once_with(image="mcr.microsoft.com/playwright:v1.65.0-noble")
        self.container.with_command.assert_called_once_with("npx -y playwright@1.65.0-beta.2 run-server --port 3000 --host 0.0.0.0 --path /random-token --unsafe")

    def test_start_installs_the_fonts_before_the_browser_starts(self) -> None:
        """Test that the fonts are in the container and in the fontconfig cache before the client connects."""
        order: MagicMock = MagicMock()
        order.attach_mock(self.container.get_wrapped_container.return_value.put_archive, "put_archive")
        order.attach_mock(self.container.exec, "exec")
        order.attach_mock(self.playwright.chromium.connect, "connect")
        browser: PolarionUiBrowser = PolarionUiBrowser("http://localhost", "user", "secret")

        browser.start()

        self.assertEqual(["put_archive", "exec", "connect"], [name for name, _, _ in order.mock_calls][:3])
        self.container.get_wrapped_container.return_value.put_archive.assert_called_once_with("/", _fonts_archive())
        self.container.exec.assert_called_once_with(["fc-cache", "--force"])

    def test_fonts_which_cannot_be_copied_stop_the_start(self) -> None:
        """Test that a refused copy raises instead of taking screenshots with other fonts."""
        self.container.get_wrapped_container.return_value.put_archive.return_value = False
        browser: PolarionUiBrowser = PolarionUiBrowser("http://localhost", "user", "secret")

        with self.assertRaisesRegex(RuntimeError, "Could not copy the fonts"):
            browser.start()
        self.playwright.chromium.connect.assert_not_called()

    def test_failed_font_cache_stops_the_start(self) -> None:
        """Test that a failed fc-cache raises with its output."""
        self.container.exec.return_value.exit_code = 1
        self.container.exec.return_value.output = b"no fonts"
        browser: PolarionUiBrowser = PolarionUiBrowser("http://localhost", "user", "secret")

        with self.assertRaisesRegex(RuntimeError, "fc-cache failed in the browser container: no fonts"):
            browser.start()
        self.playwright.chromium.connect.assert_not_called()

    def test_rejected_login_raises(self) -> None:
        """Test that a login page which does not go away is reported."""
        self.page.wait_for_url.side_effect = PlaywrightTimeoutError("timeout")
        browser: PolarionUiBrowser = PolarionUiBrowser("http://localhost", "user", "wrong")

        with self.assertRaises(RuntimeError):
            browser.start()
        self.page.close.assert_called_once_with()

    def test_open_page_uses_the_url(self) -> None:
        """Test that open_page opens the path on the Polarion URL."""
        browser: PolarionUiBrowser = PolarionUiBrowser("http://localhost", "user", "secret")
        browser.start()

        browser.open_page("/polarion/#/project/elibrary")

        self.page.goto.assert_called_with("http://localhost/polarion/#/project/elibrary")

    def test_close_stops_everything(self) -> None:
        """Test that close stops the browser, Playwright and the container."""
        browser: PolarionUiBrowser = PolarionUiBrowser("http://localhost", "user", "secret")
        browser.start()

        browser.close()

        self.browser.close.assert_called_once_with()
        self.playwright.stop.assert_called_once_with()
        self.container.stop.assert_called_once_with()

    def test_close_stops_the_container_after_a_failure(self) -> None:
        """Test that a failing browser close still stops Playwright and the container."""
        self.browser.close.side_effect = PlaywrightError("connection closed")
        browser: PolarionUiBrowser = PolarionUiBrowser("http://localhost", "user", "secret")
        browser.start()

        with self.assertRaises(PlaywrightError):
            browser.close()

        self.playwright.stop.assert_called_once_with()
        self.container.stop.assert_called_once_with()

    def test_close_before_start_does_nothing(self) -> None:
        """Test that close works without start."""
        PolarionUiBrowser("http://localhost", "user", "secret").close()

        self.container.stop.assert_not_called()

    def test_open_page_before_start_raises(self) -> None:
        """Test that open_page needs a started browser."""
        with self.assertRaises(RuntimeError):
            PolarionUiBrowser("http://localhost", "user", "secret").open_page("/polarion/")


def _frame(url: str, matches: bool | Exception) -> MagicMock:
    frame: MagicMock = MagicMock()
    frame.url = url
    if isinstance(matches, Exception):
        frame.evaluate.side_effect = matches
    else:
        frame.evaluate.return_value = matches
    return frame


class TestFindFrame(unittest.TestCase):
    """Test find_frame."""

    def test_returns_the_first_matching_frame(self) -> None:
        """Test that a frame which matches is returned."""
        wrong: MagicMock = _frame("http://localhost/polarion/", matches=False)
        right: MagicMock = _frame("http://localhost/polarion/wiki/bin/view/page", matches=True)
        page: MagicMock = MagicMock(frames=[wrong, right])

        self.assertIs(right, PolarionUiBrowser.find_frame(page, selector="#viewcontent", text="Result"))
        right.evaluate.assert_called_once()
        self.assertEqual(["#viewcontent", "Result"], right.evaluate.call_args.args[1])

    def test_url_pattern_skips_other_frames(self) -> None:
        """Test that a frame with another URL is not evaluated."""
        other: MagicMock = _frame("about:blank", matches=True)
        wiki: MagicMock = _frame("http://localhost/polarion/wiki/bin/view/page", matches=True)
        page: MagicMock = MagicMock(frames=[other, wiki])

        self.assertIs(wiki, PolarionUiBrowser.find_frame(page, url_pattern=r"/wiki/bin/view/"))
        other.evaluate.assert_not_called()

    def test_skips_a_frame_which_disappears(self) -> None:
        """Test that a frame which fails to evaluate is skipped."""
        gone: MagicMock = _frame("http://localhost/polarion/", matches=PlaywrightError("detached"))
        right: MagicMock = _frame("http://localhost/polarion/", matches=True)
        page: MagicMock = MagicMock(frames=[gone, right])

        self.assertIs(right, PolarionUiBrowser.find_frame(page, text="Result"))

    def test_invalid_pattern_fails_at_once(self) -> None:
        """Test that a selector or pattern the browser cannot parse fails without waiting."""
        broken: MagicMock = _frame("http://localhost/polarion/", matches=PlaywrightError("SyntaxError: Invalid regular expression"))
        page: MagicMock = MagicMock(frames=[broken])

        with self.assertRaises(ValueError):
            PolarionUiBrowser.find_frame(page, text="(?i)status")
        page.wait_for_timeout.assert_not_called()

    def test_polls_until_a_frame_matches(self) -> None:
        """Test that find_frame waits and searches again."""
        frame: MagicMock = MagicMock(url="http://localhost/polarion/")
        frame.evaluate.side_effect = [False, True]
        page: MagicMock = MagicMock(frames=[frame])

        self.assertIs(frame, PolarionUiBrowser.find_frame(page, text="Result"))
        page.wait_for_timeout.assert_called_once()

    def test_times_out(self) -> None:
        """Test that no matching frame ends with TimeoutError."""
        page: MagicMock = MagicMock(frames=[])

        with self.assertRaises(TimeoutError):
            PolarionUiBrowser.find_frame(page, text="Result", timeout_seconds=0)

    def test_needs_a_condition(self) -> None:
        """Test that find_frame without a condition raises."""
        with self.assertRaises(ValueError):
            PolarionUiBrowser.find_frame(MagicMock())


class TestCaptureElement(unittest.TestCase):
    """Test capture_element."""

    def test_grows_the_viewport_and_passes_the_options(self) -> None:
        """Test that the viewport grows by the missing height and the screenshot gets masks and style."""
        page: MagicMock = MagicMock()
        frame: MagicMock = MagicMock()
        frame.evaluate.side_effect = [300, 0, None]
        mask: MagicMock = MagicMock()
        frame.locator.side_effect = lambda selector: mask if selector == "b" else MagicMock()

        with patch.object(Path, "mkdir"):
            PolarionUiBrowser.capture_element(page, frame, "#viewcontent", Path("out/page.png"), {r"\d+": "<n>"}, ["b"], "body { color: red; }")

        page.set_viewport_size.assert_has_calls(
            [
                call({"width": VIEWPORT_WIDTH, "height": VIEWPORT_HEIGHT}),
                call({"width": VIEWPORT_WIDTH, "height": VIEWPORT_HEIGHT + 300}),
            ]
        )
        self.assertEqual(MISSING_HEIGHT_SCRIPT, frame.evaluate.call_args_list[0].args[0])
        self.assertEqual(["#viewcontent", [(r"\d+", "<n>")]], frame.evaluate.call_args_list[2].args[1])

    def test_takes_the_screenshot_of_the_element(self) -> None:
        """Test that the screenshot is taken of the first element with masks and style."""
        page: MagicMock = MagicMock()
        frame: MagicMock = MagicMock()
        frame.evaluate.return_value = 0
        element: MagicMock = MagicMock()
        mask: MagicMock = MagicMock()
        frame.locator.side_effect = lambda selector: element if selector == "#viewcontent" else mask

        with patch.object(Path, "mkdir"):
            PolarionUiBrowser.capture_element(page, frame, "#viewcontent", Path("out/page.png"), mask_selectors=["b"], style="body {}")

        element.first.screenshot.assert_called_once_with(path=Path("out/page.png"), animations="disabled", caret="hide", mask=[mask], style="body {}")

    def test_without_options(self) -> None:
        """Test that no replacement runs and no mask is passed without options."""
        page: MagicMock = MagicMock()
        frame: MagicMock = MagicMock()
        frame.evaluate.return_value = 0

        with patch.object(Path, "mkdir"):
            PolarionUiBrowser.capture_element(page, frame, "body", Path("out/page.png"))

        frame.evaluate.assert_called_once()
        frame.locator.return_value.first.screenshot.assert_called_once_with(path=Path("out/page.png"), animations="disabled", caret="hide", mask=[], style=None)
