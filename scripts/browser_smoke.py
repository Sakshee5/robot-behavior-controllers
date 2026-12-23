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

    def select(name):
        explorer.locator("#library").get_by_role("link", name=name, exact=True).click()

    def choose(*labels):
        for label in labels:
            explorer.get_by_role("button", name=label, exact=True).click()

    expect(explorer.locator("#library .item")).to_have_count(len(plan.entries))
    expect(explorer.locator("#usage, #technical")).to_have_count(0)
    select("Acknowledge")
    expect(explorer.locator(".card strong")).to_have_text([
        "Request", "Acquire resources", "Execution", "Cleanup", "Release resources",
    ])
    expect(explorer.locator("#connections, #related")).to_have_count(0)
    borrow = explorer.locator(".acquire .loan")
    expect(borrow.locator(".peer")).to_be_hidden()
    borrow.locator("summary").click()
    borrow.get_by_role("link", name="Follow object").click()
    expect(explorer.locator("#intro h1")).to_contain_text("Follow object")
    follow = plan.entries["follow_object"].spec
    expect(explorer.locator(".source")).to_have_count(len(follow.activation.triggers))
    expect(explorer.locator(".source").last).to_contain_text("Detect objects")
    expect(explorer.locator(".source .event")).to_have_text("object_alert")
    expect(explorer.locator("#intro p")).to_have_text(follow.description)
    expect(explorer.locator(".before")).to_contain_text(follow.interface.failures["stale_detections"])
    expect(explorer.locator(".guard")).to_contain_text(follow.interface.failures["target_lost"])
    expect(explorer.locator(".run .body")).to_contain_text("look_at")
    choose("Expand all")
    expect(explorer.locator(".run .loan .peer")).to_have_count(9)
    expect(explorer.locator(".run .suspend")).to_have_count(0)
    expect(explorer.locator(".run .stop .peer")).to_have_count(3)
    expect(explorer.locator(".acquire .stop .peer")).to_have_text("Idle motion")
    choose("Collapse all")
    expect(explorer.locator(".branch[open], .triggers[open]")).to_have_count(0)
    explorer.locator(".triggers summary").click()
    choose("Step through", "object_alert", "Pass", "Interrupt owner", "Owner released")
    expect(explorer.locator(".current strong")).to_have_text("Execution")
    choose("Reset", "Step through", "Explicit request", "Fail")
    expect(explorer.locator(".outcome")).to_contain_text("Declined")
    choose("Back", "Pass", "Available", "Lend")
    expect(explorer.locator(".run .loan[open]")).to_be_visible()
    explorer.locator(".run .loan summary").click()
    choose("Return and resume", "Interrupt", "Go to cleanup")
    expect(explorer.locator(".current strong")).to_have_text("Cleanup")
    choose("Next", "Show outcome")
    expect(explorer.locator(".outcome")).to_contain_text("Interrupted")

    select("Dance gangnam")
    expect(explorer.locator(".before")).to_have_count(0)
    expect(explorer.locator(".after")).to_contain_text("neutral pose")
    explorer.locator("#preview .child a").click()
    expect(explorer.locator(".trail")).to_contain_text("Dance gangnam / Neutral")
    expect(explorer.locator(".acquire")).to_contain_text("parent")
    expect(explorer.locator(".stop, .loan")).to_have_count(0)
    explorer.locator(".trail a").click()
    expect(explorer.locator(".after")).to_be_visible()
    for name in ("Detect face", "Detect objects"):
        select(name)
        spec = plan.entries[name.lower().replace(" ", "_")].spec
        expect(explorer.locator(".guard")).to_contain_text(spec.interface.failures["detector_stalled"])

    select("Point at object")
    stale = plan.entries["point_at_object"].spec.interface.failures["stale_detections"]
    expect(explorer.locator(".before")).to_contain_text(stale)
    expect(explorer.locator(".after")).to_contain_text(stale)
    expect(explorer.locator(".run .body")).to_contain_text("body.posture")
    expect(explorer.locator(".post")).to_contain_text("On success")
    explorer.locator(".run .busy summary").click()
    expect(explorer.locator(".run .busy")).to_contain_text("not_neutral")
    choose("Step through", "Next", "Pass", "Available", "Fail", "Next", "Show outcome")
    expect(explorer.locator(".outcome")).to_contain_text("Failed before execution")
    choose("Reset", "Step through", "Next", "Pass", "Available", "Pass", "Finish", "Next")
    expect(explorer.locator(".current strong")).to_have_text("Postconditions")

    select("Play music")
    explorer.locator(".run .resource summary").click()
    expect(explorer.locator(".run .resource")).to_contain_text("Optional sway")
    expect(borrow).to_contain_text("Voice session")
    choose("Step through", "Next", "Borrow", "Use loan")
    choose("Suspend", "Resources busy")
    expect(explorer.locator(".run .suspend[open]")).to_contain_text("Still suspended")
    choose("Resume")
    expect(explorer.locator(".current strong")).to_have_text("Execution")
    choose("Suspend", "Cancel", "Next", "Show outcome")
    expect(explorer.locator(".outcome")).to_contain_text("Cancelled")

    explorer.set_viewport_size({"width": 375, "height": 810})
    choose("Behaviors")
    select("Follow object")
    explorer.locator(".run .loan summary").click()
    expect(explorer.locator(".run .loan")).to_contain_text("Lamp motion")
    expect(explorer.locator(".run .loan .peer").first).to_be_visible()
    choose("Step through", "Explicit request", "Pass", "Available", "Check conditions", "Pass, repeat",
           "Check conditions", "Fail", "Next", "Show outcome")
    expect(explorer.locator(".outcome")).to_contain_text("Failed during execution")
    choose("Behaviors")
    select("Greet person")
    choose("Step through", "face_alert", "Pass")
    expect(explorer.get_by_role("button", name="Borrow", exact=True)).to_have_count(0)
    choose("Reset", "Step through", "Explicit request", "Pass", "Borrow")
    expect(borrow.locator(".peer")).to_be_visible()
    explorer.close()


def check_music_search(page, stream):
    # Keep the working voice stream mock when speech resumes after Stop.
    stream.reset_mock()
    with patch("behavior_controllers.behaviors.helpers.music.worker.Worker") as worker:
        page.locator('#actions [data-name="play_music"] .launch').click()
        worker.return_value.read.return_value = None
        page.locator("#song").fill("Clouds")
        page.get_by_role("button", name="Search Spotify").click()
        expect(page.locator("#stop-search")).to_be_visible()
        page.locator("#stop-search").click()
        expect(page.locator("#music-status")).to_have_text("Search stopped.")
        expect(page.locator("#runs")).not_to_contain_text("Search music")
        stream.assert_not_called()

        tracks = [{"id": "abc", "title": "Clouds", "type": "track", "subtitle": "Mira"},
                  {"id": "def", "title": "Clouds", "type": "track", "subtitle": "Kai"}]
        worker.return_value.read.return_value = ("results", tracks)
        page.get_by_role("button", name="Search Spotify").click()
        expect(page.locator("#music-items button")).to_have_count(2)
        stream.assert_not_called()
        worker.return_value = MagicMock()
        worker.return_value.read.return_value = ("playing", None)
        page.locator("#music-items button").filter(has_text="Kai").click()
        expect(page.locator("#runs")).to_contain_text("Play music")
        assert worker.call_args.args[1] == tracks[1]
        motion = page.frame_locator("iframe").locator("#motion")
        expect(motion).to_have_text("sway")
        worker.return_value.control.return_value.result.return_value = {"action": "volume", "volume": 35}
        page.locator('#actions [data-name="control_music"] .launch').click()
        action = page.get_by_label("Action", exact=True)
        action.select_option("pause")
        expect(page.locator("#fields input")).to_have_count(0)
        action.select_option("seek")
        expect(page.get_by_label("Position (seconds)", exact=True)).to_be_visible()
        action.select_option("volume")
        page.get_by_label("Change (points)", exact=True).fill("-10")
        page.get_by_role("button", name="Run behavior").click()
        expect(page.locator("#recent")).to_contain_text("Control music")
        worker.return_value.control.assert_called_once_with({"action": "volume", "delta": -10})
        worker.return_value.close.assert_not_called()
        expect(page.locator("#runs")).to_contain_text("Play music")
        expect(motion).to_have_text("sway")
        page.locator('#actions [data-name="acknowledge"] .launch').click()
        expect(motion).to_have_text("nod")
        expect(motion).to_have_text("sway", timeout=12000)
        stream.assert_not_called()

        def control(options):
            name = options["action"]
            worker.return_value.read.return_value = ("user_paused" if name == "pause" else "playing", None)
            reply = MagicMock()
            reply.result.return_value = {"action": name}
            return reply

        worker.return_value.control.side_effect = control
        song = page.locator("#runs .entry").filter(has_text="Play music")
        for name, phase in (("pause", "Suspended"), ("resume", "Running")):
            page.locator('#actions [data-name="control_music"] .launch').click()
            action.select_option(name)
            page.get_by_role("button", name="Run behavior").click()
            expect(song.locator(".badge")).to_have_text(phase)
            if name == "pause":
                expect(song).to_contain_text("Voluntary")
        expect(motion).to_have_text("sway")
        worker.return_value.close.assert_not_called()
        page.locator("#runs .entry").filter(has_text="Play music").get_by_role("button", name="Stop").click()
        expect(page.locator("#runs")).not_to_contain_text("Play music")
        expect(page.locator("#recent")).to_contain_text("Cancelled")
        worker.return_value.close.assert_called_once()

        page.locator('#actions [data-name="play_music"] .launch').click()
        page.locator("#music-kind").select_option("top_tracks")
        expect(page.locator("#music-period")).to_have_value("medium_term")
        expect(page.locator("#music-limit")).to_have_value("20")
        expect(page.locator("#music-limit")).to_have_attribute("max", "50")
        page.locator("#music-period").select_option("short_term")
        page.locator("#music-limit").fill("12")
        page.locator("#music-shuffle").check()
        page.locator("#music-volume").fill("35")
        page.get_by_role("button", name="Play collection").click()
        expect(page.locator("#runs")).to_contain_text("Play music")
        _, selection, opts = worker.call_args.args
        assert selection is None and opts == {
            "source": "top_tracks", "time_range": "short_term", "limit": 12,
            "shuffle": True, "volume": 35, "repeat": "off",
        }
        page.locator("#runs .entry").filter(has_text="Play music").get_by_role("button", name="Stop").click()
        expect(page.locator("#runs")).not_to_contain_text("Play music")


def check_result_views(page):
    """Exercise real navigation declarations with simulated responses and a second list producer."""
    plan, _ = build("turtlebot3/companion", robot_port=None)
    specs = plan.describe()["behaviors"]
    catalog = page.request.get(page.url + "api/v1/actions").json()
    actions = catalog["behaviors"]
    for name in ("remember_place", "where_am_i", "go_to_place"):
        actions[name] = specs[name]
    actions["destinations"] = dict(specs["list_places"], name="destinations")
    actions["fallback"] = dict(specs["list_places"], name="fallback", presentation={"result_view": "unknown"})
    results = {
        "destinations": {"names": ["desk"]},
        "remember_place": {"name": "desk"},
        "where_am_i": {"at": True, "nearest": "desk", "pose": {"x": 1, "y": 2, "yaw": 0}},
        "fallback": {"names": ["desk"]},
        "go_to_place": {},
    }

    def respond(route):
        name = route.request.post_data_json["name"]
        route.fulfill(json={"name": name, "result": results[name], "phase": "SUCCESS"})

    page.route("**/api/v1/actions", lambda route: route.fulfill(json=catalog))
    page.route("**/api/v1/actions/run_behavior", respond)
    page.reload()
    page.locator('[data-name="remember_place"] .launch').click()
    page.locator("#fields input").fill("desk")
    page.get_by_role("button", name="Run behavior").click()
    expect(page.locator("#message")).to_have_text("Saved desk")
    page.locator('[data-name="where_am_i"] .launch').click()
    expect(page.locator("#message")).to_contain_text("At desk · X 1.00")
    page.locator('[data-name="destinations"] .launch').click()
    with page.expect_request("**/api/v1/actions/run_behavior") as request:
        page.get_by_role("button", name="Go to desk").click()
    assert request.value.post_data_json == {"name": "go_to_place", "arguments": {"name": "desk"}}
    page.locator('[data-name="fallback"] .launch').click()
    expect(page.locator("#message")).to_have_text("Fallback · Success")
    expect(page.locator("#places")).to_be_hidden()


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
            patch("behavior_controllers.behaviors.helpers.music.spotify.manage_receiver"), \
            patch("behavior_controllers.behaviors.voice_session_live.handler.LiveWorker") as live, \
            patch.object(Camera, "latest_frame", side_effect=frame):
        live.return_value.connected.is_set.return_value = True
        live.return_value.active.return_value = True
        speech.return_value.poll.return_value = {
            "status": "running", "result": {}, "queued_frames": 0, "rendered_frames": 0, "available_frames": 48000,
        }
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
                plan.robot = "studio_browser_fixture"  # Separate lock for the mock devices.
                from behavior_controllers.scheduling.sleep import SleepWindow
                plan.sleep = SleepWindow()  # Deterministic even when run at night.
                with Runtime(plan, lambda: model) as rt, \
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

                    expect(page.locator('#actions [data-name="search_music"]')).to_have_count(0)
                    check_music_search(page, speech)
                    expect(page.locator("#health")).to_contain_text("Ready")
                    check_result_views(page)
                    assert not errors, errors
                    browser.close()
        print("Read-only simulator, camera preview, service and controller passed")


if __name__ == "__main__":
    main()
