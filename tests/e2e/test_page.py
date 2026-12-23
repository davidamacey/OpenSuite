"""What the page does, in a real browser, against the throw-away stack (see scripts/e2e.sh)."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from playwright.sync_api import Browser, Locator, Page, Route
from playwright.sync_api import expect as assert_that
from stack import DESKTOP, PHONE, STUB_URL, compose

pytestmark = pytest.mark.e2e


def card(page: Page, app_id: str) -> Locator:
    return page.locator(f'[data-app="{app_id}"]')


@pytest.fixture
def home(page: Page) -> Page:
    page.set_viewport_size(DESKTOP)
    page.goto(STUB_URL)
    assert_that(card(page, "alive")).to_have_attribute("data-status", "up", timeout=15_000)
    assert_that(card(page, "stopped")).to_have_attribute("data-status", "down", timeout=15_000)
    return page


def test_the_page_loads_with_groups_and_statuses(home: Page) -> None:
    assert_that(home).to_have_title("OpenSuite · Home")
    assert_that(home.locator("h2")).to_have_text(["Media and AI", "House", "Docs and tools"])
    assert_that(card(home, "alive").locator(".pill")).to_have_text("Up")
    assert_that(card(home, "stopped").locator(".pill")).to_have_text("Down")
    assert_that(card(home, "planned").locator(".pill")).to_have_text("Not installed")
    assert_that(card(home, "alive")).to_contain_text("checked")
    assert_that(card(home, "planned").get_by_role("link")).to_have_count(0)


def test_search_filters_as_you_type_and_slash_focuses_it(home: Page) -> None:
    search = home.get_by_role("searchbox", name="Search apps")
    assert_that(search).not_to_be_focused()
    home.keyboard.press("/")
    assert_that(search).to_be_focused()
    assert_that(search).to_have_value("")
    home.keyboard.type("stop")
    assert_that(home.locator("article")).to_have_count(1)
    assert_that(card(home, "stopped")).to_be_visible()
    search.fill("zebra")
    assert_that(home.get_by_role("status")).to_contain_text("No app matches")
    search.fill("")
    assert_that(home.locator("article")).to_have_count(3)


@pytest.mark.parametrize("host", ["127.0.0.1", "localhost"])
def test_the_open_link_uses_the_visitor_host_and_the_app_port(page: Page, host: str) -> None:
    page.goto(STUB_URL.replace("127.0.0.1", host))
    link = card(page, "alive").get_by_role("link", name="Open Alive App")
    assert_that(link).to_have_attribute("href", f"http://{host}:8001/")


def test_a_tap_anywhere_on_a_card_opens_the_app(browser: Browser) -> None:
    context = browser.new_context(viewport=PHONE, has_touch=True, is_mobile=True)

    def answer(route: Route) -> None:
        route.fulfill(body="the app", content_type="text/html")

    context.route("http://127.0.0.1:8001/**", answer)
    page = context.new_page()
    page.goto(STUB_URL)
    with context.expect_page() as opened:
        card(page, "alive").locator(".description").tap(force=True)
    assert_that(opened.value).to_have_url("http://127.0.0.1:8001/")
    context.close()


@pytest.fixture
def stub_restored() -> Iterator[None]:
    yield
    compose("start", "stub")


@pytest.mark.usefixtures("stub_restored")
def test_an_app_that_is_stopped_turns_down_without_a_reload(home: Page) -> None:
    compose("stop", "stub")
    assert_that(card(home, "alive")).to_have_attribute("data-status", "down", timeout=20_000)
    compose("start", "stub")
    assert_that(card(home, "alive")).to_have_attribute("data-status", "up", timeout=20_000)


def test_only_a_down_app_pulses_and_reduced_motion_stops_it(home: Page) -> None:
    def animation(app_id: str) -> str:
        dot = card(home, app_id).locator(".pill .dot")
        return str(dot.evaluate("e => getComputedStyle(e).animationName"))

    assert animation("stopped") != "none"
    assert animation("alive") == "none"
    assert animation("planned") == "none"
    home.emulate_media(reduced_motion="reduce")
    assert animation("stopped") == "none"


@pytest.mark.parametrize(
    ("clock", "period", "greeting"),
    [
        ("04:59", "night", "Good evening"),
        ("05:00", "morning", "Good morning"),
        ("11:00", "day", "Good morning"),
        ("17:00", "evening", "Good evening"),
        ("21:00", "night", "Good evening"),
    ],
)
def test_the_background_follows_the_visitor_clock(
    browser: Browser, clock: str, period: str, greeting: str
) -> None:
    context = browser.new_context(viewport=DESKTOP, timezone_id="UTC", locale="en-US")
    page = context.new_page()
    page.clock.set_fixed_time(f"2026-06-10T{clock}:00Z")
    page.goto(STUB_URL)
    sky = page.locator(".sky")
    assert_that(sky).to_have_attribute("data-period", period)
    assert_that(page.locator("h1")).to_have_text(greeting)
    assert f"/backgrounds/{period}.webp" in sky.evaluate("e => getComputedStyle(e).backgroundImage")
    context.close()


def test_a_phone_gets_the_phone_sized_painting(browser: Browser) -> None:
    context = browser.new_context(viewport=PHONE, timezone_id="UTC")
    page = context.new_page()
    page.clock.set_fixed_time("2026-06-10T19:00:00Z")
    with page.expect_response("**/backgrounds/evening-phone.webp") as image:
        page.goto(STUB_URL)
    assert image.value.ok
    context.close()


def test_the_background_cross_fades_when_the_period_changes(browser: Browser) -> None:
    context = browser.new_context(viewport=DESKTOP, timezone_id="UTC")
    page = context.new_page()
    page.clock.install(time="2026-06-10T16:59:50Z")
    page.goto(STUB_URL)
    assert_that(page.locator(".sky")).to_have_attribute("data-period", "day")
    page.clock.run_for(12_000)
    assert_that(page.locator('.sky[data-period="evening"]')).to_have_count(1)
    page.clock.run_for(3_000)
    assert_that(page.locator(".sky")).to_have_count(1)
    context.close()


def test_a_card_lifts_under_a_mouse_pointer(home: Page) -> None:
    card(home, "alive").hover()
    assert_that(card(home, "alive")).to_have_css("transform", "matrix(1, 0, 0, 1, 0, -3)")
    card(home, "planned").hover()
    assert_that(card(home, "planned")).to_have_css("transform", "none")
