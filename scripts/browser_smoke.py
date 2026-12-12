"""Optional browser check with installed Chrome and a running demo robot."""
import argparse
from pathlib import Path
from threading import Thread

from playwright.sync_api import sync_playwright, expect

from behavior_controllers.__main__ import build
from behavior_controllers.api import Server
from behavior_controllers.runtime.controller import Runtime


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--robot-port", type=int, default=8764)
    args = parser.parse_args()
    profile = Path(__file__).resolve().parents[1] / "profiles/lamp_noodle/tracking.yaml"
    plan, factory = build(profile, robot_port=args.robot_port)
    with Runtime(plan, factory) as rt, Server(rt, 0) as server, sync_playwright() as pw:
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": .02})
        thread.start()
        try:
            browser = pw.chromium.launch(channel="chrome", headless=True,
                                         args=["--enable-unsafe-swiftshader"])
            page = browser.new_page()
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.on("response", lambda r: errors.append(r.url) if r.status >= 400 else None)
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            expect(page.locator("#health")).to_contain_text("Ready")
            expect(page.locator("#pose")).to_have_text("Holding pose", timeout=15000)
            page.get_by_role("button", name="Follow object").click()
            expect(page.locator("#runs")).to_contain_text("follow_object")
            page.get_by_role("button", name="Acknowledge").click()
            expect(page.locator("#runs")).to_contain_text("acknowledge")
            expect(page.locator("#message")).to_contain_text("completed", timeout=12000)
            expect(page.locator("#resources")).to_contain_text("follow_object")
            page.get_by_role("button", name="Capture frame").click()
            expect(page.locator("#snapshot")).to_be_visible()
            page.get_by_role("button", name="Stop").click()
            expect(page.locator("#runs")).not_to_contain_text("follow_object")
            assert not errors, errors
            print("3D viewer and controls passed")
            browser.close()
        finally:
            server.shutdown()
            thread.join()


if __name__ == "__main__":
    main()
