"""Exercise the read-only explorer without a lamp or a running controller."""

import json
import unittest

from behavior_controllers.explorer import catalog, render
from behavior_controllers.runtime.dependency_resolver import resolve
from behavior_controllers.runtime.handler import BehaviorHandler
from behavior_controllers.schema.behavior import Behavior
from behavior_controllers.schema.composition import Call, Condition, parallel, retry, sequence, when
from behavior_controllers.schema.triggers import CHILD, on_event


class Example(BehaviorHandler):
    def poll(self):
        return {}


def fixture():
    check = Condition("needs_work", lambda h: True)
    specs = [
        Behavior("parent", "finite", setup=when(check, Call("leaf")),
                 body=sequence(Call("branch"), Call("branch", optional=True)),
                 cleanup=Call("leaf"), postconditions=(check,), recovery=Call("leaf")),
        Behavior("branch", "finite", triggers=(CHILD,),
                 body=parallel(retry(Call("leaf", forward_arguments=True), attempts=3), Call("leaf"))),
        Behavior("leaf", "finite", Example, triggers=(CHILD,), description="</script><script>bad()</script>",
                 emits={"done": {"type": "object"}, "ignored": {"type": "object"}}),
        Behavior("listener", "finite", Example, triggers=(on_event("done", source="leaf"),)),
    ]
    return resolve("cart", ["parent", "listener"], {s.name: s for s in specs}, [])


class ExplorerTests(unittest.TestCase):
    def test_tree_preserves_calls_but_counts_each_declaration_once(self):
        plan = fixture()
        original = plan.describe()
        entries = catalog(plan)["entries"]
        self.assertEqual(original, plan.describe())
        self.assertTrue(entries["parent"]["body"]["steps"][1]["optional"])
        self.assertEqual(entries["branch"]["callers"], [["parent", "body"]])
        self.assertCountEqual(entries["leaf"]["callers"], [
            ["parent", "setup"], ["parent", "cleanup"], ["parent", "recovery"], ["branch", "body"],
        ])
        self.assertEqual(entries["branch"]["body"]["steps"][0]["limit"], 3)
        self.assertTrue({"parallel", "retry", "forward_arguments"} <= set(entries["branch"]["features"]))
        self.assertTrue({"setup", "when", "optional", "recovery"} <= set(entries["parent"]["features"]))
        self.assertEqual(entries["leaf"]["listeners"], {"done": ["listener"], "ignored": []})
        self.assertEqual(entries["leaf"]["hooks"], ["poll"])

    def test_html_escapes_data_and_only_embeds_source_on_request(self):
        plan = fixture()
        page = render(plan)
        self.assertNotIn("def poll(", page)
        self.assertNotIn("lambda h:", page)
        self.assertNotIn("<script>bad()", page)
        data = json.loads(page.split('id="catalog">')[1].split("</script>")[0])
        self.assertEqual(data["entries"]["leaf"]["description"], plan.entries["leaf"].spec.description)
        export = render(plan, include_source=True)
        self.assertIn("def poll(", export)
        self.assertIn("lambda h:", export)
