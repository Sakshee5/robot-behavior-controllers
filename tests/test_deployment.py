"""Exercise deployment without any hardware SDK installed."""
import os
import unittest
from contextlib import nullcontext
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from behavior_adapter import schemas
from behavior_controllers import __main__ as cli
from behavior_controllers.behaviors import CATALOG
from behavior_controllers.behaviors.helpers.playback import playback_behavior
from behavior_controllers.behaviors.helpers.voice.prompt_catalog import PROMPT_SETS, prompt_sets
from behavior_controllers.behaviors.voice_session_live.live import session_start
from behavior_controllers.behaviors.voice_session_live.tools import BehaviorTools
from behavior_controllers.deployment import build, plan_for, plan_from_profile
from behavior_controllers.explorer import catalog
from behavior_controllers.profiles import profile
from behavior_controllers.runtime.behavior_context import BehaviorContext
from behavior_controllers.runtime.controller import Runtime
from behavior_controllers.runtime.dependency_resolver import configure, resolve
from behavior_controllers.runtime.resource_manager import FreePeriod, ResourceManager
from behavior_controllers.runtime.sdk_capability_handler import SDKCapabilityHandler
from behavior_controllers.schema.behavior import Behavior, Execution, Interface
from behavior_controllers.schema.composition import Call
from behavior_controllers.schema.dependencies import Dependencies, DependencyCheck
from behavior_controllers.schema.resources import ResolvedResources, ResourcePolicy
from helpers import custom_prompt_set

PARK = Behavior(
    name="park",
    execution=Execution(handler=SDKCapabilityHandler),
    dependencies=Dependencies(
        operations=(DependencyCheck("operations", "park", "parked.v1", schemas.EMPTY, "write"),)
    ),
)


def provider():
    device = Mock()
    device.describe.return_value = {
        "version": 1, "robot_id": "cart", "provider": "drive",
        "resources": ["wheels", "odometry"],
        "streams": {"position": {"output": "position.v1", "role": "state",
                                 "claims": {"odometry": "read"}}},
        "operations": {"park": {"input": schemas.EMPTY, "output": "parked.v1",
                                "claims": {"wheels": "write"}}},
    }
    device.open.return_value = nullcontext(device)
    device.start.return_value.poll.return_value = {"status": "completed", "result": {"parked": True}}
    return device


class EnvironmentTests(unittest.TestCase):
    def test_cli_warms_detector_once_before_runtime_opens(self):
        plan = Mock(robot="cart", config="office", entries={"perception": None})
        factory = Mock()

        def runtime(plan, load, **kwargs):
            factory.assert_called_once_with()
            self.assertIs(load(), factory.return_value)
            return nullcontext()

        with patch("sys.argv", ["behaviors", "ready", "cart/office"]), patch("builtins.print"), \
                patch.object(cli, "build", return_value=(plan, factory)), patch.object(cli, "load_dotenv"), \
                patch.object(cli, "Runtime", runtime), patch.object(cli, "logging"):
            cli.main()
        factory.assert_called_once_with()

    def test_cli_loads_local_dotenv_without_overwriting_shell_variables(self):
        with TemporaryDirectory() as folder, patch.object(Path, "cwd", return_value=Path(folder)), \
                patch.dict(os.environ, {"OPENAI_API_KEY": "shell"}, clear=True), \
                patch("sys.argv", ["behaviors", "check", "cart/office"]), patch("builtins.print"), \
                patch.object(cli, "logging"), patch.object(cli, "build") as build:
            plan = Mock()
            plan.describe.return_value = {}
            build.return_value = (plan, None)
            cli.main()
            self.assertNotIn("SPOTIFY_CLIENT_ID", os.environ)
            (Path(folder) / ".env").write_text(
                "OPENAI_API_KEY=file\nSPOTIFY_CLIENT_ID='music'\n", encoding="utf-8-sig"
            )
            cli.main()
            self.assertEqual(os.environ["OPENAI_API_KEY"], "shell")
            self.assertEqual(os.environ["SPOTIFY_CLIENT_ID"], "music")


class ProfileFormatTests(unittest.TestCase):
    def test_shipped_profiles_cover_the_catalog_with_either_voice_service(self):
        profiles = Path(__file__).resolve().parents[1] / "profiles"
        names = set()
        for source in profiles.glob("*/*.yaml"):
            with self.subTest(profile=source), TemporaryDirectory() as folder:
                deployed = profile(source)
                names.update(deployed.names)
                if "voice_session_live" not in deployed.names:
                    continue
                path = Path(folder) / source.parent.name / source.name
                path.parent.mkdir()
                path.write_text(source.read_text(encoding="utf8").replace(
                    "voice_session_live", "voice_session_realtime"), encoding="utf8")
                manifest = source.with_suffix(".manifest.json")
                live, _ = build(source, manifest=manifest, model=Path(__file__))
                realtime, _ = build(path, manifest=manifest, model=Path(__file__))
                names.update(realtime.entries)
                original = live.entries["voice_session_live"]
                alternate = realtime.entries["voice_session_realtime"]
                self.assertEqual(original.delegates, alternate.delegates)
                self.assertEqual(original.resources.lends_to, alternate.resources.lends_to)
                self.assertEqual(original.resources.required, alternate.resources.required)
                for key, value in original.spec.configuration.values.items():
                    self.assertEqual(alternate.spec.configuration.values[key], value)
        self.assertEqual(names, set(CATALOG))

    def test_profile_requires_a_behavior_mapping_and_known_fields(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "cart" / "office.yaml"
            path.parent.mkdir()
            path.write_text("behaviors: [park]", encoding="utf8")
            deployment = profile(path)
            self.assertEqual(deployment.names, ("park",))
            self.assertEqual(deployment.loans, ())
            for content in (
                "- park",
                "behaviors: [park]\nadapter: null",
                "behaviors: [park]\nadapter: [cart]",
                "behaviors: [park]\nadapter: '  '",
                "behaviors: [park]\noverrides: {}",
                "behaviors: [park]\ndescriptions: {park: Stop here}",
                "behaviors: [park]\noptions: {voice: {behaviors: [voice_session_live]}}",
                "behaviors: [park]\nloans: true",
                "behaviors: [park]\nloans: [park]",
                "behaviors: [park]\nloans: [{lender: park}]",
                "behaviors: [park]\nloan: []",
            ):
                path.write_text(content, encoding="utf8")
                with self.subTest(content=content), self.assertRaises(ValueError):
                    profile(path)

    def test_settings_are_local_to_the_plan_and_validated_before_open(self):
        device = provider()
        device.describe.return_value["operations"]["nod"] = {
            "input": schemas.EMPTY,
            "output": schemas.PLAYBACK,
            "claims": {"wheels": "write"},
        }
        with TemporaryDirectory() as folder:
            path = Path(folder) / "cart" / "office.yaml"
            path.parent.mkdir()

            def load(settings):
                path.write_text(f"behaviors: [acknowledge]\nsettings: {settings}\n", encoding="utf8")
                return plan_from_profile(profile(path), [device])[0]

            plan = load("{acknowledge: {cycles: 5}}")
            for invalid in (
                "{missing: {cycles: 1}}",
                "{acknowledge: null}",
                "{acknowledge: {cyclse: 3}}",
                "{acknowledge: {cycles: true}}",
                "{acknowledge: {cycles: 1001}}",
                "{acknowledge: {cycle_timeout_s: -.inf}}",
            ):
                with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                    load(invalid)
        device.open.assert_not_called()
        config = plan.describe()["behaviors"]["acknowledge"]["configuration"]
        self.assertEqual(config["schema"]["properties"]["cycles"]["default"], 3)
        self.assertEqual(config["values"]["cycles"], 5)
        self.assertEqual(CATALOG["acknowledge"].configuration.values["cycles"], 3)
        self.assertEqual(catalog(plan)["entries"]["acknowledge"]["configuration"], config)
        with Runtime(plan, None) as rt:
            run = rt.start("acknowledge")
            for _ in range(5):
                rt.tick()
            self.assertEqual(rt.get(run["run_id"])["result"], {"cycles": 5})

    def test_catalog_prompts_preserve_identity_and_permissions(self):
        ctx = Mock()
        ctx.commands.return_value = {"acknowledge": CATALOG["acknowledge"]}
        session = CATALOG["voice_session_live"]
        with self.assertRaises(ValueError):
            configure(session, {"prompt_set": "../other"})
        config = configure(session, {"identity": "Atlas"}).configuration.values
        self.assertEqual(config["prompt_set"], "expressive")
        tools = BehaviorTools(ctx, config["identity"], config["prompt_set"])
        wire = session_start(tools, 24000)["session"]
        planner = wire["delegation"]["responses"]
        self.assertIn("Atlas", wire["instructions"])
        self.assertEqual(wire["model"], "gpt-live-1")
        self.assertIn("Generate <|SpawnThinking|>", wire["instructions"])
        self.assertIn("Do not generate <|SpawnThinking|>", wire["instructions"])
        self.assertNotIn("SpawnThinking", planner["instructions"])
        self.assertIn("Atlas", planner["instructions"])
        folder = PROMPT_SETS[config["prompt_set"]]
        interaction = (folder / "interaction.md").read_text(encoding="utf8").strip()
        delegation = (folder / "delegation.md").read_text(encoding="utf8").strip()
        self.assertIn(interaction, wire["instructions"])
        self.assertNotIn(delegation, wire["instructions"])
        self.assertIn(delegation, planner["instructions"])
        self.assertNotIn(interaction, planner["instructions"])
        self.assertIn("Use run_behavior for one action at a time", planner["instructions"])
        self.assertEqual(planner["tools"], list(tools.definitions.values()))

    def test_prompt_sets_require_both_files_and_allow_custom_names(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "gruff-coach"
            path.mkdir()
            (path / "interaction.md").write_text("Speak gruffly.", encoding="utf8")
            self.assertEqual(prompt_sets(Path(folder)), {})
            (path / "delegation.md").write_text("Choose one gesture.", encoding="utf8")
            self.assertEqual(prompt_sets(Path(folder)), {path.name: path})

    def test_swapping_prompts_preserves_the_robots_identity_and_tools(self):
        ctx = Mock(commands=lambda: {"acknowledge": CATALOG["acknowledge"]})
        first = session_start(BehaviorTools(ctx, "Atlas", "expressive"), 24000)["session"]
        with custom_prompt_set() as name:
            second = session_start(BehaviorTools(ctx, "Atlas", name), 24000)["session"]
        self.assertIn("Speak gruffly.", second["instructions"])
        self.assertIn("Choose one gesture.", second["delegation"]["responses"]["instructions"])
        self.assertNotEqual(first["instructions"], second["instructions"])
        self.assertIn("Atlas", second["instructions"])
        a, b = [s["delegation"]["responses"] for s in (first, second)]
        self.assertNotEqual(a["instructions"], b["instructions"])
        self.assertEqual(a["tools"], b["tools"])
        self.assertIn(CATALOG["acknowledge"].description, str(b["tools"]))
        self.assertNotIn("cheer", str(b["tools"]))

    def test_behavior_queries_use_all_required_outputs_only(self):
        resources = ResourceManager(clock=lambda: 1.)
        entry = Mock(resources=ResolvedResources(ResourcePolicy()))
        entry.resources.required = {"camera": "read", "x": "write", "y": "write"}
        entry.resources.optional = {"effect": {"led": "write"}}
        runtime = Mock(resources=resources)
        runtime.plan.entries = {"gesture": entry}
        run = Mock()
        run.spec = PARK
        ctx = BehaviorContext(runtime, run)
        owner = Mock()
        owner.entry.resources.required = {"camera": "write", "led": "write", "x": "write"}
        owner.spec.resources.policy.yield_to_optional = False
        for key in owner.entry.resources.required:
            resources.owners[key][owner] = "write"
        self.assertTrue(ctx.foreground_busy_for("gesture"))
        self.assertIsNone(ctx.free_period_for("gesture"))
        resources.owners["x"].clear()
        resources.free.update(x=FreePeriod(7., "move", 3), y=FreePeriod(9., "turn", 1))
        self.assertFalse(ctx.foreground_busy_for("gesture"))
        self.assertEqual(ctx.free_period_for("gesture"), FreePeriod(9., "turn", 4))
        self.assertIsNone(ctx.free_period_for("missing"))
        self.assertFalse(ctx.foreground_busy_for("missing"))

    def test_queued_writes_recheck_telemetry_before_acquiring(self):
        device = provider()
        device.describe.return_value["streams"]["position"]["required_for_actions"] = True
        device.latest.return_value = (0, {})
        device.start.return_value.poll.return_value = {"status": "running"}
        spec = replace(PARK, concurrency=replace(PARK.concurrency, policy="queue"))
        plan = resolve("cart", ["park"], {"park": spec}, [device])
        with Runtime(plan, None) as rt:
            first = rt.start("park")
            second = rt.start("park")
            self.assertEqual(second["phase"], "ACQUIRING")
            device.latest.side_effect = RuntimeError("odometry lost")
            rt.cancel(first["run_id"])
            rt.tick()
            self.assertEqual(rt.get(second["run_id"])["reason"], "state_unavailable")
            device.start.assert_called_once()

    def test_lost_feedback_during_finalization_marks_outputs_unsafe(self):
        device = provider()
        handle = device.start.return_value
        handle.poll.return_value = {"status": "running", "committed": True}
        plan = resolve("cart", ["park"], {"park": PARK}, [device])
        with Runtime(plan, None) as rt:
            run = rt.start("park")
            rt.cancel(run["run_id"])
            handle.poll.side_effect = RuntimeError("lost device")
            with self.assertLogs(level="ERROR"):
                rt.tick()
            handle.cancel.assert_called_once()
            self.assertEqual(rt.health, "ASSISTANCE_REQUIRED")
            self.assertEqual(rt.resources.unsafe_outputs, {"wheels"})

    def test_repetition_deadline_is_per_cycle(self):
        device = provider()
        device.describe.return_value["operations"]["nod"] = {
            "input": schemas.EMPTY,
            "output": schemas.PLAYBACK,
            "claims": {"wheels": "write"},
        }
        plan, _ = plan_for("cart", ["acknowledge"], [device])
        now = 0
        handle = device.start.return_value
        handle.poll.return_value = {"status": "running"}
        with Runtime(plan, None, clock=lambda: now) as rt:
            run = rt.start("acknowledge", {"cycles": 1000})
            now = 14
            handle.poll.return_value = {"status": "completed"}
            rt.tick()
            now = 16
            handle.poll.return_value = {"status": "running"}
            rt.tick()
            self.assertEqual(rt.get(run["run_id"])["phase"], "RUNNING")
            now = 30
            rt.tick()
            self.assertEqual(rt.get(run["run_id"])["reason"], "cycle_timeout")
            handle.cancel.assert_called_once()

    def test_profile_settings_reach_the_plan(self):
        device = provider()
        device.describe.return_value["rest_control"] = True
        for name in ("droop", "neutral"):
            device.describe.return_value["operations"][name] = {
                "input": schemas.EMPTY, "output": schemas.PLAYBACK, "claims": {"wheels": "write"},
            }
        with TemporaryDirectory() as folder:
            path = Path(folder) / "cart" / "office.yaml"
            path.parent.mkdir()
            path.write_text(
                "behaviors: [scheduler, rest, droop, neutral]\nsleep: {enabled: true, start: \"22:15\"}",
                encoding="utf8",
            )
            deployment = profile(path)
            plan, _ = plan_from_profile(deployment, [device])
        self.assertEqual(plan.config, "office")
        self.assertTrue(plan.sleep.enabled)
        self.assertEqual(plan.sleep.start, "22:15")
        device.open.assert_not_called()

    def test_result_edges_reject_wrong_argument_shape_non_actions_and_cycles(self):
        source = CATALOG["search_music"]
        consumer = replace(source, name="consume", dependencies=Dependencies(results={"previous": source.name}))
        with self.assertRaisesRegex(ValueError, "previous must be a declared string"):
            resolve("cart", ["consume", source.name], {"consume": consumer, source.name: source}, [])
        interface = Interface(arguments={"type": "object", "properties": {"previous": {"type": "string"}},
                                         "required": ["previous"], "additionalProperties": False})
        consumer = replace(consumer, interface=interface, dependencies=Dependencies(results={"previous": "scheduler"}))
        with self.assertRaisesRegex(ValueError, "enabled explicit producer"):
            resolve("cart", ["consume", "scheduler"], {"consume": consumer, "scheduler": CATALOG["scheduler"]}, [])
        consumer = replace(consumer, dependencies=Dependencies(results={"previous": "consume"}))
        with self.assertRaisesRegex(ValueError, "Cyclic behavior dependencies"):
            resolve("cart", ["consume"], {"consume": consumer}, [])

    def test_reminder_commands_require_scheduler_during_resolution(self):
        device = provider()
        for name in ("set_reminder", "list_reminders", "cancel_reminder"):
            with self.subTest(name=name):
                with self.assertRaisesRegex(ValueError, f"{name} -> scheduler: missing from profile"):
                    plan_for("cart", [name], [device])
                plan, _ = plan_for("cart", [name, "scheduler"], [device])
                self.assertEqual(plan.entries[name].services, {"scheduler"})
        device.open.assert_not_called()

    def test_large_playback_catalog_uses_the_same_validation(self):
        device = provider()
        manifest = device.describe.return_value
        commands = manifest["operations"] = {}
        specs = {}
        for i in range(60):
            name = f"gesture_{i}"
            specs[name] = playback_behavior(name)
            commands[name] = {
                "input": schemas.EMPTY, "output": schemas.PLAYBACK, "claims": {"wheels": "write"},
            }
        plan = resolve("cart", specs, specs, [device])
        self.assertEqual(len(catalog(plan)["entries"]), 60)
        self.assertEqual(plan.entries["gesture_59"].resources.required, {"wheels": "write"})
        commands["gesture_59"]["output"] = "unexpected.v1"
        with self.assertRaisesRegex(ValueError, "gesture_59: incompatible schema"):
            resolve("cart", specs, specs, [device])
        device.open.assert_not_called()


@patch("behavior_controllers.deployment.connect")
class DeploymentTests(unittest.TestCase):
    def test_shared_input_supplies_the_argument_form(self, discover):
        device = provider()
        device.describe.return_value["operations"]["look_at"] = {
            "input": schemas.IMAGE_POINT, "output": schemas.PLAYBACK, "claims": {"wheels": "write"},
        }
        catalog = {"look_at": playback_behavior("look_at", input=schemas.IMAGE_POINT)}
        plan = resolve("cart", catalog, catalog, [device])
        arguments = plan.entries["look_at"].spec.interface.arguments
        self.assertEqual(set(arguments["required"]), {"x", "y", "aspect"})
        discover.assert_not_called()
        device.open.assert_not_called()

    def test_cart_profile_discovers_service_and_reuses_existing_rules_without_catalog_edits(self, discover):
        device = provider()
        manifest = device.describe.return_value
        manifest["resources"].append("mast.pan")
        for name in ("nod", "neutral"):
            manifest["operations"][name] = dict(input=schemas.EMPTY, output=schemas.PLAYBACK,
                                                claims={"mast.pan": "write"})
        discover.return_value = [device]
        device.start.return_value.poll.return_value = {"status": "running"}
        with TemporaryDirectory() as folder:
            path = Path(folder) / "cart" / "office.yaml"
            path.parent.mkdir()
            path.write_text(
                "behaviors: [acknowledge, neutral]\n"
                "settings: {acknowledge: {cycles: 1}}\n"
                "interrupts: [{requester: neutral, owner: acknowledge}]\n", encoding="utf8"
            )
            plan, factory = build(path)
            discover.assert_called_once_with("cart", 8764, config="office")
            device.open.assert_not_called()
            rule = catalog(plan)["entries"]["neutral"]["resources"]["interrupts"]["acknowledge"]
            self.assertEqual(list(rule["resources"]), ["mast.pan"])
            with Runtime(plan, factory) as rt:
                run = rt.start("acknowledge")
                device.start.assert_called_once_with("nod", {})
                rt.start("neutral")
                device.start.assert_called_once_with("nod", {})
                rt.tick()  # The interrupt must release the old handle before neutral starts.
                self.assertEqual(rt.get(run["run_id"])["status"], "CANCELLED")
                device.start.assert_called_with("neutral", {})

    def test_unrelated_robot_can_run_a_declared_behavior(self, discover):
        device = provider()
        discover.return_value = [device]
        with TemporaryDirectory() as folder, patch.dict(CATALOG, {"park": PARK}):
            path = Path(folder) / "cart" / "office.yaml"
            path.parent.mkdir()
            path.write_text("behaviors: [park]", encoding="utf8")
            plan, factory = build(path, robot_port=9000)
        discover.assert_called_once_with("cart", 9000, config="office")
        device.open.assert_not_called()
        self.assertEqual(plan.entries["park"].resources.required, {"wheels": "write"})
        self.assertEqual(plan.state_stream, ("drive", "position"))
        with Runtime(plan, factory) as runtime:
            self.assertEqual(runtime.start("park")["result"], {"parked": True})
        device.start.assert_called_once_with("park", {})

    def test_offline_manifest_is_bound_to_profile(self, discover):
        from behavior_adapter import write_manifest
        with TemporaryDirectory() as folder:
            path = Path(folder) / "cart" / "office.yaml"
            path.parent.mkdir()
            path.write_text("behaviors: [park]", encoding="utf8")
            snapshot = path.with_suffix(".manifest.json")
            write_manifest(snapshot, "cart", "elsewhere", [provider()])
            with self.assertRaisesRegex(ValueError, "does not match"):
                build(path, robot_port=None)
            discover.assert_not_called()

    def test_offline_plan_cannot_drive_robot(self, discover):
        from behavior_adapter import write_manifest
        with TemporaryDirectory() as folder, patch.dict(CATALOG, {"park": PARK}):
            path = Path(folder) / "cart" / "office.yaml"
            path.parent.mkdir()
            path.write_text("behaviors: [park]", encoding="utf8")
            snapshot = path.parent / "custom.json"
            write_manifest(snapshot, "cart", "office", [provider()])
            plan, factory = build(path, manifest=snapshot)
            with self.assertRaisesRegex(RuntimeError, "Offline manifests"), Runtime(plan, factory):
                self.fail()
            discover.assert_not_called()


class ManifestTests(unittest.TestCase):
    def test_published_operation_cannot_be_enabled_or_called_without_a_declaration(self):
        device = provider()
        with self.assertRaisesRegex(ValueError, "park: unknown behavior"):
            plan_for("cart", ["park"], [device])
        parent = Behavior(name="finish", execution=Execution(composition=Call("park")))
        with patch.dict(CATALOG, {"finish": parent}), self.assertRaisesRegex(ValueError, "Unavailable child park"):
            plan_for("cart", ["finish"], [device])
        device.open.assert_not_called()

    def test_declared_operations_preserve_read_claims(self):
        device = provider()
        operations = device.describe.return_value["operations"]
        operations["locate"] = {"input": schemas.EMPTY, "output": "position.v1",
                                "claims": {"odometry": "read"}}
        locate = Behavior(
            name="locate",
            execution=Execution(handler=SDKCapabilityHandler),
            dependencies=Dependencies(
                operations=(DependencyCheck("operations", "locate", "position.v1", schemas.EMPTY, "read"),)
            ),
        )
        with patch.dict(CATALOG, {"locate": locate}):
            plan, _ = plan_for("cart", ["locate"], [device])
            self.assertEqual(plan.entries["locate"].resources.required, {"odometry": "read"})
            operations["locate"]["claims"].clear()
            with self.assertRaisesRegex(ValueError, "incompatible schema or access"):
                plan_for("cart", ["locate"], [device])

    @patch.dict(CATALOG, {"park": PARK})
    def test_state_stream_is_optional_unique_and_read_only(self):
        device = provider()
        streams = device.describe.return_value["streams"]
        with patch.dict(streams["position"], required_for_actions="yes"):
            with self.assertRaisesRegex(ValueError, "required_for_actions"):
                plan_for("cart", ["park"], [device])
        streams["other"] = streams["position"]
        with self.assertRaisesRegex(ValueError, "Multiple robot state"):
            plan_for("cart", ["park"], [device])
        del streams["other"]
        streams["position"]["claims"]["odometry"] = "write"
        with self.assertRaisesRegex(ValueError, "shared read"):
            plan_for("cart", ["park"], [device])
        streams.clear()
        plan, _ = plan_for("cart", ["park"], [device])
        self.assertIsNone(plan.state_stream)
