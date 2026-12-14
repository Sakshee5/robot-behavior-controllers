"""Check the offline reference without starting robot services."""

import json
import sys
import unittest
from contextlib import redirect_stdout
from dataclasses import replace
from importlib.util import find_spec
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from behavior_controllers.behaviors import CATALOG
from behavior_controllers.runtime.dependency_resolver import profile
from scripts import render_behavior_diagram as exporter


class ExplorerExportTests(unittest.TestCase):
    @unittest.skipUnless(find_spec("robot_lamp_sdk"), "Requires the optional lamp adapter")
    def test_default_includes_unlisted_behaviors_and_optional_policy(self):
        with TemporaryDirectory() as folder:
            output = Path(folder) / "explorer.html"

            def render(*options):
                # Resolution checks that the model path exists without loading its contents.
                argv = ["export", "--output", str(output), "--model", __file__, *options]
                with patch.object(sys, "argv", argv), redirect_stdout(StringIO()):
                    exporter.main()
                page = output.read_text(encoding="utf8")
                return json.loads(page.split('id="catalog">')[1].split("</script>")[0])["entries"]

            with patch.dict(CATALOG, salute=replace(CATALOG["acknowledge"], name="salute")):
                entries = render()
                self.assertCountEqual(entries, CATALOG)
                self.assertIn("dance_gangnam", entries["voice_session"]["resources"]["lends_to"])
                target = str(exporter.DEFAULT_PROFILE)
                self.assertCountEqual(render(target), profile(target).names)
                self.assertCountEqual(render(target, "--enable", "voice"), profile(target, enable=["voice"]).names)
                previous = output.read_bytes()
                with self.assertRaisesRegex(ValueError, "Unknown profile option"):
                    render("--enable", "invalid")
                self.assertEqual(output.read_bytes(), previous)
