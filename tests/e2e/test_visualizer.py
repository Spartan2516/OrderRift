"""Drives the built visualizer in a real browser against the real server.

Requires `pip install -e .[e2e]`, a built visualizer and a browser. Set ORDERRIFT_E2E_CHANNEL
to use an installed browser such as "chrome" or "msedge" instead of Playwright's Chromium.
"""

from __future__ import annotations

import json
import os
import threading
from collections.abc import Iterator
from pathlib import Path

import pytest

from orderrift import builtin_registry, load_workflow
from orderrift.examples import example_source
from orderrift.server import assets_available, create_server

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

pytestmark = [
    pytest.mark.e2e,
    pytest.mark.skipif(not assets_available(), reason="the visualizer has not been built"),
]


@pytest.fixture(scope="module")
def url() -> Iterator[str]:
    server = create_server(builtin_registry())
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}/"
    server.shutdown()
    server.server_close()


@pytest.fixture(scope="module")
def browser() -> Iterator[object]:
    with sync_api.sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel=os.environ.get("ORDERRIFT_E2E_CHANNEL"))
        yield browser
        browser.close()


@pytest.fixture
def page(browser, url: str) -> Iterator[object]:
    page = browser.new_page(viewport={"width": 1280, "height": 900})
    errors: list[str] = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
    page.goto(url)
    expect(page.get_by_test_id("summary")).to_contain_text("Order dependent")
    yield page
    page.close()
    assert [e for e in errors if "400" not in e] == []


def choose(page, name: str) -> None:
    page.get_by_role("combobox", name="Workflow").select_option(name)


def test_divergence_is_highlighted_and_steps_show_state(page) -> None:
    banner = page.get_by_test_id("divergence")
    expect(banner).to_contain_text("First divergence, after step 2")
    expect(banner).to_contain_text("135000 in A but 120000 in B")
    assert page.locator(".step.diverges").count() == 2

    amount = page.locator(".state-table tr", has_text="/invoices/INV-1042/amount_cents")
    page.get_by_role("button", name="Back").click()
    expect(page.locator(".step-count")).to_have_text("Step 1 of 3")
    expect(amount).to_have_class("differs")
    page.get_by_role("button", name="Go to divergence").click()
    expect(amount).not_to_have_class("differs")
    # Same final state, different email: the case that comparing state alone would miss.
    expect(page.locator(".effect-list.track-a")).to_contain_text("135000")
    expect(page.locator(".effect-list.track-b")).to_contain_text("120000")


def test_applying_a_suggestion_compares_before_and_after(page, tmp_path: Path) -> None:
    page.get_by_role("button", name="Apply in simulation").first.click()
    table = page.get_by_test_id("before-after")
    expect(table).to_contain_text("Order dependent")
    expect(table).to_contain_text("Consistent")
    expect(table).to_contain_text("1 of 3")
    expect(page.get_by_test_id("divergence")).to_contain_text("same outcome")
    expect(page.locator(".link.added")).to_have_count(1)

    with page.expect_download() as download:
        page.get_by_role("button", name="Download revised JSON").click()
    target = tmp_path / "revised.json"
    download.value.save_as(target)
    actions = {a.id: a for a in load_workflow(target).actions}
    assert actions["send_invoice"].depends_on == ("update_invoice",)

    page.get_by_role("button", name="Undo").click()
    expect(table).to_have_count(0)
    expect(page.get_by_test_id("summary")).to_contain_text("Order dependent")


def test_assertion_failures_can_be_inspected(page) -> None:
    choose(page, "document-approve-publish")
    failure = page.locator(".assertions .fail", has_text="Publishing succeeds")
    failure.locator("summary").click()
    expect(failure).to_contain_text("DOC-7 has not been approved")


def test_bounded_runs_are_labelled(page) -> None:
    choose(page, "release-pipeline.fixed")
    summary = page.get_by_test_id("summary")
    expect(summary).to_contain_text("Inconclusive", timeout=30_000)
    expect(summary).to_contain_text("of 92,400 valid orders (bounded)")


def test_exploring_again_with_new_limits_updates_the_results(page) -> None:
    choose(page, "document-approve-publish")
    summary = page.get_by_test_id("summary")
    expect(summary).to_contain_text("3 of 3 valid orders (exhaustive)")
    page.get_by_role("spinbutton", name="Order limit").fill("2")
    page.get_by_role("button", name="Explore", exact=True).click()
    expect(summary).to_contain_text("2 of 3 valid orders (bounded)")

    # An applied dependency and its before/after table survive exploring again.
    page.get_by_role("button", name="Apply in simulation").first.click()
    table = page.get_by_test_id("before-after")
    expect(table).to_be_visible()
    page.get_by_role("spinbutton", name="Order limit").fill("50")
    page.get_by_role("button", name="Explore", exact=True).click()
    expect(page.get_by_role("button", name="Explore", exact=True)).to_be_enabled()
    expect(table).to_be_visible()
    expect(page.locator(".link.added")).to_have_count(1)


def test_schedules_can_be_chosen_for_comparison(page) -> None:
    page.get_by_role("combobox", name="Schedule B").select_option("ce-a")
    expect(page.get_by_test_id("divergence")).to_contain_text("same outcome")


def test_loading_a_file_and_reporting_invalid_input(page, tmp_path: Path) -> None:
    document = json.loads(example_source("independent-operations"))
    document["title"] = "Loaded from disk"
    good = tmp_path / "good.json"
    good.write_text(json.dumps(document))
    page.get_by_test_id("file-input").set_input_files(good)
    expect(page.locator(".intro h2")).to_have_text("Loaded from disk")
    expect(page.get_by_test_id("summary")).to_contain_text("120 of 120 valid orders (exhaustive)")

    document["actions"][0]["depends_on"] = ["ghost"]
    page.get_by_role("button", name="Edit JSON").click()
    page.get_by_role("textbox", name="Workflow JSON").fill(json.dumps(document))
    page.get_by_role("button", name="Explore this workflow").click()
    expect(page.locator("dialog .problems")).to_contain_text("unknown action 'ghost'")
    page.get_by_role("button", name="Cancel").click()
    expect(page.locator(".intro h2")).to_have_text("Loaded from disk")


def test_layout_does_not_overflow_on_a_narrow_screen(page) -> None:
    page.set_viewport_size({"width": 390, "height": 844})
    width = page.evaluate("document.documentElement.scrollWidth")
    assert width <= 390
