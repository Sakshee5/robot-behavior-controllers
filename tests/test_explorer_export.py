"""Check the offline reference and watcher without starting robot services."""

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

    def test_watch_retries_after_changes_and_ignores_its_output(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            source = root / "src/behavior_controllers/behaviors/example.py"
            source.parent.mkdir(parents=True)
            output = root / "build/behavior-explorer.html"
            output.parent.mkdir()

            def edits():
                output.write_text("exported")
                yield
                source.write_text("invalid")
                yield
                source.write_text("repaired")
                yield
                source.unlink()
                yield
                raise KeyboardInterrupt

            argv = ["export", "--watch", "--output", str(output)]
            with (patch.object(exporter, "ROOT", root), patch.object(sys, "argv", argv),
                  patch.object(exporter.time, "sleep", side_effect=edits()),
                  patch.object(exporter.subprocess, "run") as run,
                  redirect_stdout(StringIO()), redirect_stderr(StringIO()) as errors):
                run.side_effect = [Mock(returncode=code) for code in (0, 1, 0, 0)]
                exporter.main()
            self.assertEqual(run.call_count, 4)
            self.assertIn("Export failed", errors.getvalue())
            self.assertNotIn("--watch", run.call_args.args[0])
            self.assertIn(str(output), run.call_args.args[0])
