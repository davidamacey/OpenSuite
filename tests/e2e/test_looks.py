"""Contrast of the text on every background, and the screenshots in docs/screenshots."""

from __future__ import annotations

import io
from datetime import UTC, datetime
from typing import cast

import pytest
from PIL import Image
from playwright.sync_api import Browser, Page, Route, ViewportSize
from playwright.sync_api import expect as assert_that
from stack import DESKTOP, PHONE, REAL_URL, SCREENSHOTS, STUB_URL

pytestmark = pytest.mark.e2e

PERIOD_HOURS = {"morning": 8, "day": 13, "evening": 19, "night": 23}

# Every piece of text on screen with its colour: where it is and how large it is set.
TEXT_RUNS = """() => {
  const runs = [];
  const add = (id, rects, style, text) => {
    for (const [n, r] of [...rects].entries()) {
      if (r.width < 2 || r.height < 2 || r.top < 0 || r.bottom > innerHeight) continue;
      const size = parseFloat(style.fontSize);
      const large = size >= 24 || (size >= 18.66 && Number(style.fontWeight) >= 700);
      runs.push({ id: `${id}.${n}`, x: r.x, y: r.y, w: r.width, h: r.height,
                  color: style.color, large, text });
    }
  };
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  let id = 0;
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    const parent = node.parentElement;
    if (!node.textContent.trim() || parent.closest('.visually-hidden, script, style')) continue;
    if (getComputedStyle(parent).display === 'none') continue;
    // Screen-reader-only text sits in a 1x1 clipped box (SvelteKit's route announcer reads each new
    // page title there: svelte.dev/docs/kit/accessibility); its range still reports the full width.
    const holder = parent.getBoundingClientRect();
    if (holder.width <= 1 || holder.height <= 1) continue;
    const range = document.createRange();
    range.selectNodeContents(node);
    add(id++, range.getClientRects(), getComputedStyle(parent), node.textContent.trim());
  }
  const input = document.querySelector('input');
  const box = input.getBoundingClientRect();
  add('input', [new DOMRect(box.x, box.y, 110, box.height)],
      getComputedStyle(input, '::placeholder'), 'placeholder');
  return runs;
}"""

HIDE_TEXT = """
*, *::before, *::after { color: transparent !important; text-shadow: none !important; }
input::placeholder { color: transparent !important; }
svg, .dot, kbd { visibility: hidden !important; }
"""


def luminance(rgb: tuple[float, ...]) -> float:
    def channel(value: float) -> float:
        value /= 255
        return value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4

    r, g, b = (channel(v) for v in rgb[:3])
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a: float, b: float) -> float:
    return (max(a, b) + 0.05) / (min(a, b) + 0.05)


def parse_color(css: str) -> tuple[float, ...]:
    assert css.startswith("rgb("), f"expected an opaque rgb colour, got {css}"
    return tuple(float(v) for v in css[4:-1].split(","))


def weak_text(page: Page) -> list[str]:
    """Text whose contrast against the pixels behind it is under WCAG AA.

    The page is read one screen at a time, scrolling as a visitor does, because the painting
    stays still while the cards move over it.
    """
    assert page.viewport_size
    screen = page.viewport_size["height"]
    total = page.evaluate("document.documentElement.scrollHeight")
    measured: set[str] = set()
    weak: dict[str, float] = {}
    for top in range(0, total, screen // 2):
        page.evaluate(f"window.scrollTo(0, {top})")
        runs = page.evaluate(TEXT_RUNS)
        style = page.add_style_tag(content=HIDE_TEXT)
        shot = Image.open(io.BytesIO(page.screenshot())).convert("RGB")
        style.evaluate("e => e.remove()")
        for run in runs:
            box = (
                int(run["x"]),
                int(run["y"]),
                int(run["x"] + run["w"]),
                int(run["y"] + run["h"]),
            )
            colours = shot.crop(box).getcolors(maxcolors=1 << 20)
            assert colours, f"no pixels behind {run['text']!r}"
            text = luminance(parse_color(run["color"]))
            behind = [cast("tuple[int, int, int]", rgb) for _, rgb in colours]
            worst = min(contrast(text, luminance(rgb)) for rgb in behind)
            measured.add(run["id"])
            if worst < (3.0 if run["large"] else 4.5):
                weak[run["text"]] = min(worst, weak.get(run["text"], worst))
    page.evaluate("window.scrollTo(0, 0)")
    assert len(measured) > 10, "the page has no text to measure"
    return [f"{text!r}: {ratio:.2f}" for text, ratio in weak.items()]


def open_at(
    browser: Browser, url: str, size: ViewportSize, period: str, *, photo: bool = True
) -> Page:
    """A settled page whose local time is in ``period``.

    Only the time zone moves, so the "checked ... ago" lines stay true.
    """
    offset = (PERIOD_HOURS[period] - datetime.now(UTC).hour + 12) % 24 - 12
    context = browser.new_context(
        viewport=size,
        is_mobile=size == PHONE,
        has_touch=size == PHONE,
        timezone_id=f"Etc/GMT{-offset:+d}" if offset else "UTC",
        locale="en-US",
        reduced_motion="reduce",
    )

    def drop(route: Route) -> None:
        route.abort()

    if not photo:
        context.route("**/backgrounds/**", drop)
    page = context.new_page()
    page.goto(url)
    assert_that(page.locator(f'.sky[data-period="{period}"]')).to_be_attached()
    assert_that(page.locator('[data-status="unknown"]')).to_have_count(0, timeout=20_000)
    page.wait_for_load_state("networkidle")
    page.evaluate("document.fonts.ready")
    return page


@pytest.mark.parametrize("size", [DESKTOP, PHONE], ids=["1440", "430"])
@pytest.mark.parametrize("photo", [True, False], ids=["painting", "fallback"])
@pytest.mark.parametrize("period", PERIOD_HOURS)
def test_text_meets_aa_on_every_background(
    browser: Browser, period: str, photo: bool, size: ViewportSize
) -> None:
    page = open_at(browser, STUB_URL, size, period, photo=photo)
    assert weak_text(page) == []
    page.context.close()


@pytest.mark.parametrize(
    ("name", "size", "period"),
    [
        ("home-1440", DESKTOP, "evening"),
        ("home-430", PHONE, "evening"),
        ("home-1440-day", DESKTOP, "day"),
        ("home-1440-night", DESKTOP, "night"),
        ("home-1440-morning", DESKTOP, "morning"),
    ],
)
def test_screenshots_of_the_real_page(
    browser: Browser, name: str, size: ViewportSize, period: str
) -> None:
    page = open_at(browser, REAL_URL, size, period)
    assert page.evaluate("document.documentElement.scrollWidth") <= size["width"]
    SCREENSHOTS.mkdir(parents=True, exist_ok=True)
    page.screenshot(path=SCREENSHOTS / f"{name}.png")
    if size == PHONE:
        page.locator("#group-house").evaluate("e => e.scrollIntoView()")
        page.screenshot(path=SCREENSHOTS / f"{name}-scrolled.png")
    assert weak_text(page) == []
    page.context.close()
