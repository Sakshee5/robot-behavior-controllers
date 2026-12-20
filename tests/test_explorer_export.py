"""Check the offline reference without starting robot services."""

import json
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import replace
from importlib.util import find_spec
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

import yaml

from behavior_controllers.behaviors import CATALOG
from behavior_controllers.profiles import profile
from scripts import render_behavior_diagram as exporter


class ExplorerExportTests(unittest.TestCase):
    def test_export_requires_profile(self):
        with patch.object(sys, "argv", ["export"]), redirect_stderr(StringIO()) as error:
            with self.assertRaises(SystemExit) as exit:
                exporter.main()
        self.assertEqual(exit.exception.code, 2)
        self.assertIn("profile", error.getvalue())

    @patch("behavior_controllers.adapters.discovery.entry_points")
    def test_offline_export_uses_only_the_profile_adapter(self, discover):
        other, cart = Mock(), Mock()
        other.name, cart.name = "another_driver", "cart_driver"
        discover.return_value = [other, cart]
        device = Mock()
        device.describe.return_value = {
            "version": 1, "robot_id": "cart", "provider": "mast",
            "resources": ["mast.pan"], "streams": {},
            "operations": {"nod": {"input": "empty.v1", "output": "playback.v1",
                                   "claims": {"mast.pan": "write"}}},
        }
        cart.load.return_value.return_value = [device]
        with TemporaryDirectory() as folder:
            path = Path(folder) / "cart" / "office.yaml"
            path.parent.mkdir()
            path.write_text("adapter: cart_driver\nbehaviors: [acknowledge]", encoding="utf8")
            output = Path(folder) / "index.html"
            with patch.object(sys, "argv", ["export", str(path), "--output", str(output)]), redirect_stdout(StringIO()):
                exporter.main()
            other.load.assert_not_called()
            cart.load.return_value.assert_called_once_with("cart", None, config="office")
            device.open.assert_not_called()
            rules = output.parent / "resolved/cart/office/acknowledge.yaml"
            self.assertEqual(yaml.safe_load(rules.read_text(encoding="utf8"))["resources"]["required"],
                             {"mast.pan": "write"})

    @unittest.skipUnless(find_spec("robot_lamp_sdk"), "Requires the optional lamp adapter")
    def test_export_includes_only_profile_behaviors_and_declared_loans(self):
        with TemporaryDirectory() as folder:
            output = Path(folder) / "explorer.html"

            def render(target):
                # Resolution checks that the model path exists without loading its contents.
                argv = ["export", target, "--output", str(output), "--model", __file__]
                with patch.object(sys, "argv", argv), redirect_stdout(StringIO()):
                    exporter.main()
                page = output.read_text(encoding="utf8")
                return json.loads(page.split('id="catalog">')[1].split("</script>")[0])["entries"]

            with patch.dict(CATALOG, salute=replace(CATALOG["acknowledge"], name="salute")):
                target = "lamp_noodle/laptop"
                deployed = render(target)
                self.assertCountEqual(deployed, profile(target).names)
                self.assertNotIn("salute", deployed)
                self.assertIn("dance_gangnam", deployed["voice_session"]["resources"]["lends_to"])
                self.assertEqual(deployed["play_music"]["resources"]["borrows_from"],
                                 {"voice_session": ["audio.output"]})
                self.assertFalse(deployed["search_music"]["resources"]["borrows_from"])
                directory = output.parent / "resolved" / "lamp_noodle" / "laptop"
                matrix = yaml.safe_load((directory / "resources.yaml").read_text(encoding="utf8"))["behaviors"]
                self.assertCountEqual(matrix, deployed)
                for name, entry in deployed.items():
                    spec = yaml.safe_load((directory / f"{name}.yaml").read_text(encoding="utf8"))
                    self.assertEqual(spec["schema_version"], 2)
                    self.assertEqual(set(spec), {
                        "schema_version", "name", "description", "execution", "activation", "interface", "configuration",
                        "dependencies", "communication", "resources", "concurrency", "lifecycle", "timeouts",
                        "presentation",
                    })
                    self.assertEqual(spec, {key: entry[key] for key in spec}, name)
                    self.assertEqual(set(spec["dependencies"]), {"operations", "streams", "services", "checks"})
                music = deployed["play_music"]
                self.assertEqual(music["execution"]["handler"], "PlayMusic")
                operations = {op["name"]: op for op in music["dependencies"]["operations"]}
                self.assertEqual(operations["sway"]["resolved"], {
                    "available": True, "provider": "robot", "claims": {"lamp.motion": "write"},
                })
                self.assertEqual(deployed["follow_object"]["dependencies"]["services"][0]["name"],
                                 "detect_objects")
                self.assertEqual(deployed["detect_objects"]["dependencies"]["checks"][0]["kind"], "model")
                self.assertEqual(matrix["play_music"]["access"]["lamp.motion"], "optional write (sway)")
                self.assertNotIn("follow_object", matrix["play_music"]["required_conflicts"])
                self.assertEqual(matrix["play_music"]["required_conflicts"]["dance_gangnam"], ["audio.output"])
                self.assertEqual(matrix["acknowledge"]["interrupts"]["idle_motion"],
                                 {"resources": ["lamp.motion"], "automatic": True})
                previous = output.read_bytes()
                with self.assertRaises(FileNotFoundError):
                    render(str(Path(folder) / "robot" / "missing.yaml"))
                self.assertEqual(output.read_bytes(), previous)
