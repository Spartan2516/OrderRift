"""Record docs/images from the real visualizer. Nothing in the images is mocked.

pip install -e ".[e2e]"
npm --prefix visualizer ci && npm --prefix visualizer run build
python scripts/record_demo.py --channel chrome
"""

from __future__ import annotations

import argparse
import io
import threading
from pathlib import Path

from PIL import Image
from playwright.sync_api import Page, sync_playwright

from orderrift import builtin_registry
from orderrift.server import create_server

OUT = Path(__file__).parent.parent / "docs" / "images"
SIZE = {"width": 1180, "height": 760}


class Recorder:
    def __init__(self, page: Page) -> None:
        self.page = page
        self.frames: list[Image.Image] = []
        self.durations: list[int] = []

    def hold(self, milliseconds: int) -> None:
        self.page.wait_for_timeout(120)
        image = Image.open(io.BytesIO(self.page.screenshot())).convert("RGB")
        self.frames.append(image.quantize(colors=128, dither=Image.Dither.NONE))
        self.durations.append(milliseconds)

    def show(self, selector: str) -> None:
        self.page.locator(selector).first.evaluate(
            "e => window.scrollTo(0, e.getBoundingClientRect().top + scrollY - 70)"
        )

    def save(self, path: Path) -> None:
        self.frames[0].save(
            path,
            save_all=True,
            append_images=self.frames[1:],
            duration=self.durations,
            loop=0,
            optimize=True,
        )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--channel", help='installed browser to use, such as "chrome"')
    args = parser.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)

    server = create_server(builtin_registry())
    threading.Thread(target=server.serve_forever, daemon=True).start()
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel=args.channel)
        page = browser.new_page(viewport=SIZE, color_scheme="light")
        page.goto(f"http://127.0.0.1:{server.server_port}/")
        page.wait_for_selector(".steps")

        demo = Recorder(page)
        demo.hold(3200)
        demo.show("#compare-heading")
        page.get_by_role("button", name="Back").click()
        demo.hold(2200)
        page.get_by_role("button", name="Next").click()
        demo.hold(3600)
        demo.show(".state-table")
        demo.hold(3600)
        demo.show("#assertions-heading")
        demo.hold(2600)
        page.get_by_role("button", name="Apply in simulation").first.click()
        page.wait_for_selector(".before-after")
        demo.show(".intro")
        demo.hold(4200)
        demo.save(OUT / "demo.gif")

        still = browser.new_page(
            viewport={"width": 1180, "height": 900}, device_scale_factor=2, color_scheme="light"
        )
        still.goto(f"http://127.0.0.1:{server.server_port}/")
        still.wait_for_selector(".steps")
        still.screenshot(path=OUT / "visualizer.png", full_page=True)
        browser.close()
    server.shutdown()
    for name in ("demo.gif", "visualizer.png"):
        print(f"{name}: {(OUT / name).stat().st_size / 1024:.0f} KB")


if __name__ == "__main__":
    main()
