"""Check the SDK viewer and attached controller in Chrome without accessing hardware."""
import re
from contextlib import contextmanager
from pathlib import Path
from threading import Thread
from time import monotonic
from unittest.mock import MagicMock, patch

import numpy as np
from playwright.sync_api import expect, sync_playwright
from robot_lamp_sdk.adapter import load_profile
from robot_lamp_sdk.adapter.service import publish_viewer, server
from robot_lamp_sdk.audio import Microphone, Speaker
from robot_lamp_sdk.camera import Camera, RealSense
from robot_lamp_sdk.sim.dashboard import viewer

from behavior_controllers.api import Server
from behavior_controllers.behaviors.detect_objects.tracks import Box
from behavior_controllers.deployment import build
from behavior_controllers.runtime.controller import Runtime


@contextmanager
def running(host):
    worker = Thread(target=host.serve_forever, args=(.02,))
    worker.start()
    try:
        yield
    finally:
        host.shutdown()
        worker.join()


def check_viewer(page, *, embedded=False):
    expect(page.locator("#preview")).to_be_visible()
    expect(page.locator("figure.live figcaption")).to_have_text("Live" if embedded else "camera_preview")
    expect(page.locator("#connection")).to_have_text("Live")
    expect(page.locator("#motion")).to_be_visible()
    expect(page.locator("#light")).to_be_visible()
    expect(page.locator("button, input, select, meter, aside, ol")).to_have_count(0)
    expect(page.locator("canvas")).to_be_visible()
    expect(page.locator("#error")).to_be_hidden()


def check_aim(viewer, x, y):
    expect(viewer.locator("#aim-marker")).to_be_visible()
    expect(viewer.locator("#aim-state")).to_have_text("At target", timeout=10000)
    frame = viewer.locator("#preview").bounding_box()
    for selector in ("#beam-spot", "#aim-marker"):
        marker = viewer.locator(selector)
        expect(marker).to_be_visible()
        box = marker.bounding_box()
        for axis, size, fraction in (("x", "width", x), ("y", "height", y)):
            center = box[axis] + box[size] / 2
            assert abs(center - frame[axis] - fraction * frame[size]) < 1, (selector, box, frame)


def check_explorer(page, plan):
    with page.expect_popup() as popup:
        page.get_by_role("link", name="Explorer").click()
    explorer = popup.value
    expect(explorer.locator("#library .item")).to_have_count(len(plan.entries))
    explorer.locator('[data-name="acknowledge"]').click()
    expect(explorer.locator(".card strong")).to_have_text(["Start", "Nod the shade", "Finish"])
    expect(explorer.locator("#inspector")).to_be_hidden()
    explorer.get_by_role("button", name="Pause animation").click()
    expect(explorer.locator(".arrow i").first).to_have_css("animation-play-state", "paused")
    explorer.locator(".connection").click()
    expect(explorer.locator("#intro h1")).to_have_text("Follow object")
    expect(explorer.locator(".related")).to_contain_text("Detect objects")
    explorer.get_by_role("button", name="Play animation").click()
    explorer.locator('[data-name="dance_gangnam"]').click()
    explorer.locator("#preview .child").click()
    expect(explorer.locator(".trail")).to_contain_text("Dance gangnam / Neutral")
    expect(explorer.locator(".related")).to_contain_text("Dance stayin alive")
    explorer.locator(".trail a").click()
    explorer.locator("#technical > summary").click()
    expect(explorer.locator(".stage[aria-current]")).to_have_text("Preparing")
    expect(explorer.locator(".card.preparing")).to_contain_text("Confirm the lamp is neutral")
    expect(explorer.locator("#inspector h3").first).to_have_text("Preconditions after setup")
    expect(explorer.locator("#inspector .row code").first).to_have_text("not_neutral")
    explorer.locator('[data-name="follow_object"]').click()
    expect(explorer.locator("#inspector")).to_be_hidden()
    expect(explorer.locator(".related")).to_contain_text("Acknowledge")
    expect(explorer.locator("#inspector")).not_to_contain_text("Event schemas")
    expect(explorer.locator(".card.preparing")).to_have_count(0)
    expect(explorer.locator(".card.validating").last).to_contain_text("Before reserving resources")
    explorer.locator("#technical > summary").click()
    expect(explorer.locator(".stage[aria-current]")).to_have_text("Validating")
    expect(explorer.locator("#inspector h3").first).to_have_text("Preconditions before acquisition")
    expect(explorer.locator("#inspector .row code").first).to_have_text("stale_detections")
    explorer.get_by_role("link", name="Preparing", exact=True).click()
    expect(explorer.locator("#inspector h3").filter(has_text="Preconditions")).to_have_count(0)
    expect(explorer.locator(".card.running .invariants")).to_contain_text("Original track seen within 1 s")
    for phase in ("Running", "Suspended"):
        explorer.get_by_role("link", name=phase, exact=True).click()
        expect(explorer.locator("#inspector h3").first).to_have_text("Invariants")
        reasons = explorer.locator("#inspector .row code")
        expect(reasons.nth(0)).to_have_text("ambiguous_target")
        expect(reasons.nth(1)).to_have_text("target_lost")
    for name in ("detect_face", "detect_objects"):
        explorer.locator(f'[data-name="{name}"]').click()
        expect(explorer.locator(".card.running .invariants")).to_contain_text("2 s")
        explorer.locator("#technical > summary").click()
        expect(explorer.locator("#inspector .row code").first).to_have_text("detector_stalled")
    explorer.locator("#usage-tab").click()
    explorer.locator(".matrix summary").click()
    music = explorer.locator(".matrix tbody tr").filter(has=explorer.get_by_role("link", name="play_music"))
    expect(music).to_contain_text("optional write (sway)")
    expect(music).to_contain_text("voice_session")
    music.get_by_role("link", name="play_music").click()
    explorer.locator("#technical > summary").click()
    expect(explorer.locator("#inspector")).to_contain_text("audio.output")
    expect(explorer.locator("#inspector")).to_contain_text("lamp.motion")
    explorer.locator("#usage-tab").click()
    starts = explorer.locator("#usage section").filter(has_text="Start permissions")
    expect(starts.locator("button code")).to_have_text(["explicit", "launch", "child", "event"])
    expect(explorer.locator(".feature.unused")).to_have_count(0)
    expect(explorer.locator(".feature").filter(has_text="loans").locator(".links a")).to_have_count(12)
    preconditions = explorer.locator(".feature").filter(has=explorer.get_by_role("button", name="preconditions", exact=True))
    expect(preconditions.locator(".links a")).to_have_count(7)
    invariants = explorer.locator(".feature").filter(has=explorer.get_by_role("button", name="invariants", exact=True))
    expect(invariants.locator(".links a")).to_have_count(3)
    invariants.get_by_role("link", name="follow_object").click()
    expect(explorer.locator(".stage[aria-current]")).to_have_text("Running")
    explorer.locator("#usage-tab").click()
    explorer.get_by_role("button", name="Overrides").click()
    expect(starts.locator("button code")).to_have_text(["launch", "child", "event"])
    expect(explorer.get_by_role("button", name="finite", exact=True)).to_have_count(0)
    expect(explorer.get_by_role("button", name="reject", exact=True)).to_have_count(0)
    expect(explorer.get_by_role("button", name="reuse", exact=True)).to_have_count(1)
    explorer.get_by_role("button", name="Available", exact=True).click()
    expect(explorer.get_by_role("button", name="declared", exact=True)).to_have_count(0)
    expect(starts.locator("button code")).to_have_text(["explicit", "launch", "child", "event"])
    starts.get_by_text("explicit", exact=True).hover()
    expect(starts.get_by_role("tooltip")).to_contain_text("directly from Studio")
    expect(explorer.locator(".feature:not(:has(button[aria-describedby] + [role=tooltip]))")).to_have_count(0)
    expect(starts.locator(".feature > strong")).to_have_text(["24", "4", "2", "4"])
    expect(starts.locator(".feature").filter(has_text="child").locator(".links a")).to_have_count(2)
    expect(starts.locator(".feature").filter(has_text="child")).to_contain_text("neutral")
    execution = explorer.locator("#usage section").filter(has_text="Execution type")
    expect(execution.locator("button code")).to_have_text(["immediate", "finite", "ongoing"])
    expect(execution.locator(".feature > strong")).to_have_text(["4", "20", "5"])
    io = explorer.locator("#usage section").filter(has_text="Inputs and outputs")
    expect(io.locator(".feature > strong")).to_have_text(["12", "9", "4", "1", "2", "4", "3"])
    expect(io.locator("button code")).to_have_text(
        ["custom arguments", "configuration", "result constraints", "listens", "delegates", "emits", "provides"]
    )
    io.get_by_role("button", name="configuration").hover()
    expect(io.get_by_role("tooltip")).to_contain_text("three times")
    explorer.keyboard.press("Escape")
    expect(io.get_by_role("tooltip")).to_have_count(0)
    io.get_by_role("button", name="configuration").focus()
    explorer.keyboard.press("Tab")
    expect(io.get_by_role("tooltip")).to_have_count(0)
    io.get_by_role("button", name="result constraints").focus()
    expect(io.get_by_role("tooltip")).to_contain_text("cycles")
    io.get_by_role("button", name="listens").hover()
    expect(io.get_by_role("tooltip")).to_contain_text("observations")
    explorer.get_by_role("button", name="Unused").click()
    expect(explorer.locator("#usage")).to_contain_text("postconditions")
    expect(explorer.locator(".feature:not(.unused)")).to_have_count(0)
    explorer.close()


def check_music_search(page):
    # Exercise Studio through the real loopback API, with no provider or hardware access.
    with patch("behavior_controllers.behaviors.play_music.handler.Worker") as worker, \
            patch.object(Speaker, "stream") as stream:
        page.locator('#actions [data-name="play_music"] .launch').click()
        worker.return_value.read.return_value = None
        page.locator("#song").fill("Clouds")
        page.get_by_role("button", name="Search Audius").click()
        expect(page.locator("#stop-search")).to_be_visible()
        page.locator("#stop-search").click()
        expect(page.locator("#music-status")).to_have_text("Search stopped.")
        expect(page.locator("#runs")).not_to_contain_text("Search music")
        stream.assert_not_called()

        tracks = [{"id": "abc", "title": "Clouds", "artist": "Mira"},
                  {"id": "def", "title": "Clouds", "artist": "Kai"}]
        worker.return_value.read.return_value = ("results", tracks)
        page.get_by_role("button", name="Search Audius").click()
        expect(page.locator("#tracks button")).to_have_count(2)
        stream.assert_not_called()
        worker.return_value.read.return_value = None
        stream.return_value.poll.return_value = dict(status="running", result={}, rendered_frames=0,
                                                    queued_frames=0, available_frames=48000)
        page.locator("#tracks button").filter(has_text="Kai").click()
        expect(page.locator("#runs")).to_contain_text("Play music")
        assert worker.call_args.args[1] == "def"
        page.locator("#runs .entry").filter(has_text="Play music").get_by_role("button", name="Stop").click()
        expect(page.locator("#runs")).not_to_contain_text("Play music")
        stream.return_value.cancel.assert_called_once()


def main():
    height = 48

    def frame():
        return monotonic(), np.zeros((height, 64, 3), np.uint8)

    model = MagicMock()
    model.detect.return_value = [Box("bottle", .25, .4, .3, .3)]
    with sync_playwright() as pw, patch.object(Camera, "open"), patch.object(Microphone, "open"), \
            patch.object(RealSense, "open"), patch.object(RealSense, "latest_frame", side_effect=frame), \
            patch.object(Microphone, "read_since", return_value=(1, ())), \
            patch.object(Microphone, "latest_block", side_effect=lambda: (monotonic(), np.zeros(960, np.float32))), \
            patch.object(Speaker, "open"), patch.object(Speaker, "stream") as speech, \
            patch("behavior_controllers.behaviors.voice_session.handler.LiveWorker") as live, \
            patch.object(Camera, "latest_frame", side_effect=frame):
        live.return_value.connected.is_set.return_value = True
        live.return_value.active.return_value = True
        speech.return_value.poll.return_value = {"status": "running", "result": {}}
        robot, providers = load_profile("lamp_noodle/laptop")
        sdk = providers[0].robot
        browser = pw.chromium.launch(channel="chrome", headless=True, args=["--enable-unsafe-swiftshader"])
        page = browser.new_page(viewport={"width": 1440, "height": 950})
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.on("response", lambda r: errors.append(r.url) if r.status >= 400 and not (
            r.status == 503 and r.url.endswith("/camera.jpg") and sdk.rest_owner is not None) else None)
        with sdk, viewer(sdk) as url:
            with page.expect_response(url + "state", timeout=15000):
                page.goto(url)
            check_viewer(page)
            expect(page.locator("#motion")).to_have_text("Neutral")
            sdk.execute("set_light", {"brightness": .42, "color": "#ffaa77"})
            # A state request sent before set_light may still be in flight.
            expect(page.locator("#light")).to_have_text("LED 42%")
            assert page.request.get(url + "state").json()["led"]["brightness"] == .42
            expect(page.locator("#light")).to_have_css("--led", "#ffaa77")
            with patch.object(sdk.body, "clock", return_value=monotonic()) as clock:
                receipt = sdk.execute("aim_light_at", {"x": .5, "y": .5, "aspect": 4/3})
                expect(page.locator("#aim-state")).to_have_text("Aiming…")
                expect(page.locator("#motion")).to_have_text("aim_light_at")
                spot = page.locator("#beam-spot").bounding_box()
                marker = page.locator("#aim-marker").bounding_box()
                assert spot["y"] + spot["height"]/2 > marker["y"] + marker["height"]/2 + 10
                clock.return_value += receipt["duration_s"]
                check_aim(page, .5, .5)
                expect(page.locator("#motion")).to_have_text("Holding pose")
            sdk.execute("set_light", {"brightness": 0})
            expect(page.locator("#light")).to_have_text("LED 0%")
            expect(page.locator("#beam-spot")).to_be_hidden()
            expect(page.locator("#aim-marker")).to_be_visible()
            sdk.execute("set_light", {"brightness": .7})
            page.goto("about:blank")

        height = 36  # Exercise a 16:9 stream in the embedded controller view.
        with server(robot, providers, 0, config="laptop") as host, viewer(sdk, streams=host.streams) as url:
            publish_viewer(host, url)
            with running(host):
                plan, _ = build("lamp_noodle/laptop", robot_port=host.server_address[1], model=Path(__file__))
                from behavior_controllers.scheduling.sleep import SleepWindow
                plan.sleep = SleepWindow()  # Deterministic even when run at night.
                with patch.object(Speaker, "play") as play, Runtime(plan, lambda: model) as rt, \
                        Server(rt, 0) as http, running(http):
                    with page.expect_response(url + "state", timeout=15000):
                        page.goto(f"http://127.0.0.1:{http.server_port}/")
                    expect(page.locator("#health")).to_contain_text("Ready")
                    check_explorer(page, plan)
                    check_viewer(page.frame_locator("iframe"), embedded=True)
                    page.get_by_role("button", name="Toggle behaviors").click()
                    expect(page.locator("#sidebar")).to_be_hidden()
                    page.get_by_role("button", name="Toggle behaviors").click()
                    page.get_by_role("searchbox").fill("ack")
                    expect(page.locator(".action:visible")).to_have_count(1)
                    page.get_by_role("searchbox").fill("")
                    page.get_by_role("button", name="Options for Acknowledge").click()
                    cycles = page.get_by_label("Cycles", exact=True)
                    expect(cycles).to_have_value("3")
                    cycles.fill("2")
                    page.get_by_role("button", name="Run behavior").click()
                    expect(page.locator("#runs")).to_contain_text("Acknowledge")
                    expect(page.locator("#recent")).to_contain_text("Completed", timeout=12000)
                    page.locator("#recent summary").first.click()
                    expect(page.locator("#recent .timeline").first).to_contain_text("Finalizing")
                    page.get_by_role("button", name="Capture frame").click()
                    expect(page.locator("#snapshot")).to_be_visible()
                    page.get_by_role("button", name="Close").click()
                    page.get_by_role("button", name="Follow object").click()
                    target = page.get_by_role("combobox", name="Target object")
                    expect(target).to_have_value("bottle")
                    expect(page.locator("#fields label")).to_have_count(1)
                    target.select_option("mug")
                    expect(target).to_have_value("mug")
                    target.select_option("bottle")
                    page.get_by_role("button", name="Run behavior").click()
                    sim = page.frame_locator("iframe")
                    check_aim(sim, .25, .4)
                    model.detect.return_value = [Box("bottle", .35, .45, .3, .3)]
                    expect(sim.locator("#aim-marker")).to_have_attribute("style", re.compile(r"left: 35%"))
                    check_aim(sim, .35, .45)
                    page.get_by_role("button", name="Stop", exact=True).click()
                    expect(page.locator("#recent")).to_contain_text("Cancelled")
                    page.locator('#actions [data-name="neutral"] .launch').click()
                    expect(sim.locator("#motion")).to_have_text("Neutral")
                    page.locator('#actions [data-name="set_reminder"] .launch').click()
                    page.get_by_label("Message", exact=True).fill("Water break")
                    page.get_by_label("Point briefly at", exact=True).select_option("bottle")
                    page.get_by_role("button", name="Run behavior").click()
                    page.locator('#actions [data-name="list_reminders"] .launch').click()
                    expect(page.locator("#upcoming")).to_contain_text("Water break")
                    page.locator("#upcoming button").click()
                    expect(page.locator("#message")).to_contain_text("Cancel reminder")
                    page.locator('#actions [data-name="rest"] .launch').click()
                    page.get_by_role("button", name="Run behavior").click()
                    expect(page.locator("#health")).to_have_text("Napping", timeout=10000)
                    expect(sim.locator("#preview")).to_be_hidden()
                    expect(page.locator('#actions [data-name="neutral"] .launch')).to_be_disabled()
                    page.get_by_role("button", name="Wake up").click()
                    expect(page.locator("#health")).to_have_text("Ready", timeout=10000)
                    expect(sim.locator("#preview")).to_be_visible()

                    play.return_value.poll.return_value = {"status": "running", "result": {}}
                    expect(page.locator('#actions [data-name="search_music"]')).to_have_count(0)
                    page.locator('#actions [data-name="play_music"] .launch').click()
                    page.locator("#demo").click()
                    expect(sim.locator("#motion")).to_have_text("sway")
                    page.locator('#actions [data-name="acknowledge"] .launch').click()
                    expect(sim.locator("#motion")).to_have_text("nod")
                    expect(sim.locator("#motion")).to_have_text("sway", timeout=12000)
                    play.assert_called_once()
                    play.return_value.cancel.assert_not_called()
                    song = page.locator("#runs .entry").filter(has_text="Play music")
                    song.get_by_role("button", name="Stop").click()
                    expect(page.locator("#recent")).to_contain_text("Cancelled")
                    play.return_value.cancel.assert_called_once()
                    expect(page.locator("#runs")).not_to_contain_text("Play music")
                    check_music_search(page)
                    assert not errors, errors
                    browser.close()
        print("Read-only simulator, camera preview, service and controller passed")


if __name__ == "__main__":
    main()
