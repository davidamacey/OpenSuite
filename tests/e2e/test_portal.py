"""The portal's pages in a real browser, against the stack with fake producers and a fake model.

``scripts/e2e.sh`` exports ``OPENSUITE_E2E_PORTAL_URL``, ``OPENSUITE_E2E_PASSPHRASE`` and
``OPENSUITE_E2E_LLM_CONTROL_URL`` (POST ``/_llm/down`` and ``/_llm/up`` switch the fake model).
``OPENSUITE_E2E_QUERY`` may name another word the fake producers' content answers.
"""

from __future__ import annotations

import os
import re
from collections.abc import Iterator
from pathlib import Path
from urllib.parse import quote, urlsplit

import pytest
from playwright.sync_api import Browser, ConsoleMessage, Locator, Page, ViewportSize
from playwright.sync_api import expect as assert_that
from stack import DESKTOP, PHONE, SCREENSHOTS
from test_looks import weak_text

pytestmark = pytest.mark.e2e

PORTAL_URL = os.environ.get("OPENSUITE_E2E_PORTAL_URL", "").rstrip("/")
QUERY = os.environ.get("OPENSUITE_E2E_QUERY", "meeting")
FIRST_SYNC_MS = 120_000
SIZES = {"1440": DESKTOP, "430": PHONE}


def sign_in(page: Page) -> None:
    assert PORTAL_URL, "OPENSUITE_E2E_PORTAL_URL is not set: run scripts/e2e.sh"
    field = page.get_by_label("Household passphrase")
    field.fill(os.environ["OPENSUITE_E2E_PASSPHRASE"])
    page.get_by_role("button", name="Sign in").click()
    assert_that(field).to_have_count(0)


def moments(page: Page) -> Locator:
    return page.locator("article[data-moment]")


def search(page: Page, extra: str = "") -> None:
    """Show results, waiting for the first synchronisation if the index is still empty."""
    url = f"{PORTAL_URL}/search?q={quote(QUERY)}{extra}"

    def filled() -> bool:
        page.goto(url)
        return moments(page).count() > 0

    for _ in range(FIRST_SYNC_MS // 2000):
        if filled():
            break
        page.wait_for_timeout(2000)
    assert_that(moments(page).first).to_be_visible()


def open_link_of(page: Page, app_id: str) -> tuple[str | None, int | None]:
    """The host and port Home's card gives the app: what every Open link must use too."""
    apps = page.request.get(f"{PORTAL_URL}/v1/apps").json()
    url = next(a["url"] for g in apps["groups"] for a in g["apps"] if a["id"] == app_id)
    parts = urlsplit(url)
    return parts.hostname, parts.port


@pytest.fixture(params=SIZES, ids=list(SIZES))
def size(request: pytest.FixtureRequest) -> ViewportSize:
    return SIZES[str(request.param)]


@pytest.fixture(scope="session")
def signed_in(browser: Browser, tmp_path_factory: pytest.TempPathFactory) -> Path:
    """One sign-in for the whole run, saved and reused (Playwright: "Authentication", reuse the
    signed-in state). Signing in per test would trip the portal's limit of 5 attempts a minute."""
    state = tmp_path_factory.mktemp("portal") / "state.json"
    context = browser.new_context()
    page = context.new_page()
    page.goto(f"{PORTAL_URL}/signin")
    sign_in(page)
    context.storage_state(path=state)
    context.close()
    return state


@pytest.fixture
def visitor(browser: Browser, size: ViewportSize, signed_in: Path) -> Iterator[Page]:
    """A signed-in page that fails the test if the content security policy refused anything."""
    context = browser.new_context(
        viewport=size,
        has_touch=size == PHONE,
        reduced_motion="reduce",
        storage_state=signed_in,
    )
    page = context.new_page()
    refused: list[str] = []

    def note(message: ConsoleMessage) -> None:
        if "Content Security Policy" in message.text:
            refused.append(message.text)

    page.on("console", note)
    yield page
    context.close()
    assert refused == []


def fits(page: Page) -> bool:
    assert page.viewport_size
    width = int(page.evaluate("document.documentElement.scrollWidth"))
    return width <= page.viewport_size["width"]


def keep(page: Page, name: str) -> None:
    assert page.viewport_size
    SCREENSHOTS.mkdir(parents=True, exist_ok=True)
    page.screenshot(path=SCREENSHOTS / f"portal-{name}-{page.viewport_size['width']}.png")


def test_a_portal_page_asks_for_the_passphrase_and_returns_there(page: Page) -> None:
    page.goto(f"{PORTAL_URL}/status")
    assert_that(page).to_have_url(f"{PORTAL_URL}/signin?next=%2Fstatus")
    assert page.request.get(f"{PORTAL_URL}/v1/search?q=x").status == 401
    page.get_by_label("Household passphrase").fill("not the passphrase")
    page.get_by_role("button", name="Sign in").click()
    assert_that(page.get_by_role("alert")).to_contain_text("not right")
    sign_in(page)
    assert_that(page).to_have_url(f"{PORTAL_URL}/status")
    cookie = next(c for c in page.context.cookies() if c["name"] == "opensuite_session")
    assert cookie["httpOnly"]
    assert cookie["sameSite"] == "Strict"
    page.get_by_role("button", name="Sign out").click()
    assert_that(page).to_have_url(f"{PORTAL_URL}/")
    page.goto(f"{PORTAL_URL}/status")
    assert_that(page.get_by_label("Household passphrase")).to_be_visible()


def test_enter_on_home_searches_everything(visitor: Page) -> None:
    visitor.goto(PORTAL_URL)
    box = visitor.get_by_role("searchbox", name="Search apps")
    box.fill(QUERY)
    box.press("Enter")
    assert_that(visitor).to_have_url(f"{PORTAL_URL}/search?q={quote(QUERY)}")


def test_a_facet_narrows_the_results(visitor: Page) -> None:
    search(visitor)
    chip = visitor.get_by_role("group", name="App").get_by_role("link").first
    chip.click()
    assert_that(visitor).to_have_url(re.compile(r"[?&]app="))
    assert_that(chip).to_have_attribute("aria-current", "true")
    assert_that(moments(visitor).first).to_be_visible()
    assert fits(visitor)
    keep(visitor, "results")
    assert weak_text(visitor) == []


def test_a_preview_opens_at_the_second_and_links_into_the_app(visitor: Page) -> None:
    search(visitor, "&app=opentranscribe&kind=said")
    # A moment at the very start of its file names no place (placeIn), so take one past it.
    card = moments(visitor).filter(has_text=re.compile(r"\bat \d")).first
    at = card.get_by_text(re.compile(r"^at \d")).inner_text()
    card.locator("a.preview").click()
    dialog = visitor.get_by_role("dialog")
    assert_that(dialog).to_contain_text(at)
    assert_that(dialog.locator("li[aria-current]").first).to_be_visible()
    link = urlsplit(dialog.get_by_role("link", name="Open in").get_attribute("href") or "")
    assert (link.hostname, link.port) == open_link_of(visitor, "opentranscribe")
    keep(visitor, "preview")
    # The preview has its own address, which must also work when loaded from the server.
    address = visitor.url
    visitor.go_back()
    assert_that(dialog).to_have_count(0)
    visitor.goto(address)
    assert_that(visitor.locator("li[aria-current]").first).to_be_visible()
    assert fits(visitor)


def test_an_answer_streams_and_its_numbers_open_moments(visitor: Page) -> None:
    search(visitor)
    visitor.goto(f"{PORTAL_URL}/ask?q={quote(QUERY)}")
    cite = visitor.locator(".answer .cite").first
    assert_that(cite).to_be_visible(timeout=60_000)
    assert_that(visitor.locator(".answer")).to_have_attribute("aria-busy", "false", timeout=60_000)
    keep(visitor, "ask")
    assert weak_text(visitor) == []
    number = cite.inner_text()
    card = visitor.locator(f"#source-{number}")
    cite.click()
    assert_that(card.locator("a.preview")).to_be_focused()
    card.locator("a.preview").click()
    assert_that(visitor.get_by_role("dialog").get_by_role("heading")).to_be_visible()
    assert fits(visitor)


def test_the_status_page_lists_the_sources(visitor: Page) -> None:
    # Signing out is checked in the passphrase test: here it would end the run's shared session.
    visitor.goto(f"{PORTAL_URL}/status")
    assert_that(visitor.locator("article[data-source]").first).to_be_visible()
    assert fits(visitor)
    keep(visitor, "status")


@pytest.fixture
def model_down(page: Page) -> Iterator[None]:
    control = os.environ["OPENSUITE_E2E_LLM_CONTROL_URL"].rstrip("/")
    assert page.request.post(f"{control}/_llm/down").ok
    yield
    assert page.request.post(f"{control}/_llm/up").ok


# Last: the portal remembers for a few seconds that the model was away.
@pytest.mark.usefixtures("model_down")
def test_a_resting_model_still_shows_what_matched(visitor: Page) -> None:
    search(visitor)
    visitor.goto(f"{PORTAL_URL}/ask?q={quote(QUERY)}")
    assert_that(visitor.get_by_text("The answering model is not available")).to_be_visible(
        timeout=60_000
    )
    assert_that(moments(visitor).first).to_be_visible()
    assert fits(visitor)
    keep(visitor, "ask-resting")
