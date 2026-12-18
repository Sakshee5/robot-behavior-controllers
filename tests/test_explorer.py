"""Exercise the read-only explorer without a lamp or a running controller."""

import json
import unittest

from behavior_controllers.explorer import catalog, render
from behavior_controllers.runtime.dependency_resolver import resolve
from behavior_controllers.runtime.handler import BehaviorHandler
from behavior_controllers.schema.behavior import (
    Activation,
    Behavior,
    Communication,
    Execution,
    Lifecycle,
    Timeouts,
)
from behavior_controllers.schema.composition import (
    Call,
    Condition,
    parallel,
    retry,
    sequence,
    when,
)
from behavior_controllers.schema.triggers import CHILD, on_event


class Example(BehaviorHandler):
    def poll(self):
        return {}


def fixture():
    check = Condition("needs_work", lambda h: True)
    specs = [
        Behavior(
            name="parent",
            execution=Execution(composition=sequence(Call("branch"), Call("branch", on_failure="continue"))),
            lifecycle=Lifecycle(
                setup=when(check, Call("leaf")),
                preconditions=(
                    Condition("early", lambda h: True),
                    Condition("late", lambda h: True, check_at=("before_execution",)),
                ),
                cleanup=Call("leaf"),
                postconditions=(check,),
                recovery=Call("leaf"),
            ),
            timeouts=Timeouts(execution_s=15),
        ),
        Behavior(
            name="branch",
            execution=Execution(
                composition=parallel(retry(Call("leaf", forward_arguments=True), attempts=3), Call("leaf"))
            ),
            activation=Activation(triggers=(CHILD,)),
        ),
        Behavior(
            name="leaf",
            description="</script><script>bad()</script>",
            execution=Execution(handler=Example),
            activation=Activation(triggers=(CHILD,)),
            communication=Communication(emits={"done": {"type": "object"}, "ignored": {"type": "object"}}),
        ),
        Behavior(
            name="listener",
            execution=Execution(handler=Example),
            activation=Activation(triggers=(on_event("done", source="leaf"),)),
        ),
    ]
    return resolve("cart", ["parent", "listener"], {s.name: s for s in specs}, [])


class ExplorerTests(unittest.TestCase):
    def test_tree_preserves_calls_but_counts_each_declaration_once(self):
        plan = fixture()
        original = plan.describe()
        entries = catalog(plan)["entries"]
        self.assertEqual(original, plan.describe())
        self.assertEqual(entries["parent"]["execution"]["composition"]["steps"][1]["on_failure"], "continue")
        self.assertEqual(entries["branch"]["callers"], [["parent", "execution"]])
        self.assertCountEqual(
            entries["leaf"]["callers"],
            [
                ["parent", "setup"],
                ["parent", "cleanup"],
                ["parent", "recovery"],
                ["branch", "execution"],
            ],
        )
        self.assertEqual(entries["branch"]["execution"]["composition"]["steps"][0]["limit"], 3)
        self.assertTrue({"parallel", "retry", "forward_arguments"} <= set(entries["branch"]["features"]))
        self.assertTrue({"setup", "when", "continue on failure", "recovery"} <= set(entries["parent"]["features"]))
        self.assertEqual(entries["leaf"]["listeners"], {"done": ["listener"], "ignored": []})

    def test_precondition_timing_is_visible_but_counts_once(self):
        plan = fixture()
        entry = catalog(plan)["entries"]["parent"]
        self.assertEqual(
            entry["lifecycle"]["preconditions"],
            [
                {"reason": "early", "check_at": ["validation"]},
                {"reason": "late", "check_at": ["before_execution"]},
            ],
        )
        self.assertEqual(
            entry["lifecycle"]["preconditions"],
            plan.entries["parent"].describe()["lifecycle"]["preconditions"],
        )
        self.assertEqual(entry["features"].count("preconditions"), 1)

    def test_usage_defaults_follow_the_behavior_contract(self):
        self.assertCountEqual(catalog(fixture())["defaults"], ["finite", "explicit", "reject"])

    def test_execution_type_is_separate_from_implementation_and_deadline(self):
        plan = fixture()
        spec = plan.entries["parent"].describe()
        self.assertEqual(spec["timeouts"]["execution_s"], 15)
        self.assertEqual(spec["execution"]["composition"]["kind"], "sequence")
        hidden = {"handler", "body", "composition", "timeout_s", "hooks", "source"}
        for entry in catalog(plan, include_source=True)["entries"].values():
            self.assertTrue(hidden.isdisjoint(entry))
            self.assertTrue(hidden.isdisjoint(entry["features"]))
            self.assertIn("finite", entry["features"])

    def test_html_escapes_data_and_only_embeds_source_on_request(self):
        plan = fixture()
        page = render(plan)
        self.assertNotIn("def poll(", page)
        self.assertNotIn("lambda h:", page)
        self.assertNotIn("<script>bad()", page)
        data = json.loads(page.split('id="catalog">')[1].split("</script>")[0])
        self.assertEqual(data["entries"]["leaf"]["description"], plan.entries["leaf"].spec.description)
        export = render(plan, include_source=True)
        self.assertNotIn("def poll(", export)
        self.assertIn("lambda h:", export)
