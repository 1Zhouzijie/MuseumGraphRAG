"""Contract tests for the standalone kernel, including a non-catalogue plugin."""

import sys
import unittest
from dataclasses import replace

from gallery.kernel import (
    Halt,
    Observation,
    Ports,
    Review,
    Task,
    Tools,
    drive,
    trace_log,
)


def miniature(tasks, limit=8):
    actions = []
    finished = set()

    def execute(key):
        actions.append(key)
        finished.add(key)

    def snapshot():
        return tuple(v._replace(done=v.key in finished) for v in tasks)

    def revise(report):
        tasks.append(Task("extra", "measure", ("a",), False))
        return 1

    ports = Ports(
        lambda: "run",
        snapshot,
        len,
        lambda keys: None,
        Tools([("measure", execute)], [("standalone", lambda: "separate")]),
        lambda task: Observation(task.key, "done", 1),
        lambda events: Review(),
        revise,
        lambda: "published",
        lambda reason: "held",
        limit,
    )
    return ports, actions


class Isolated(unittest.TestCase):
    def setUp(self):
        self.items = [Task("a", "measure", (), False), Task("b", "measure", ("a",), False)]
        self.ports, self.actions = miniature(self.items)
        self.trace = trace_log()

    def run_with(self, **changes):
        return drive(replace(self.ports, **changes), "plan", self.trace)

    def test_external_plugin(self):
        self.assertEqual(self.run_with(), "published")
        self.assertEqual(self.actions, ["a", "b"])

    def test_reverse_registration(self):
        self.items.reverse()
        self.assertEqual(self.run_with(), "published")
        self.assertEqual(self.actions, ["a", "b"])

    def test_mutation(self):
        with self.assertRaises(TypeError):
            self.ports.tools.functions["new"] = print

    def test_duplicates(self):
        with self.assertRaises(Halt):
            Tools([("x", print)], [("x", print)])

    def test_unknown(self):
        self.items[1] = Task("b", "invented", (), False)
        self.assertEqual(self.run_with(), "held")
        self.assertFalse(self.actions)

    def test_delegation_cannot_enter_plan(self):
        self.items[1] = Task("b", "standalone", (), False)
        self.assertEqual(self.run_with(), "held")
        self.assertFalse(self.actions)

    def test_handoff(self):
        self.assertEqual(self.run_with(plan=lambda: "standalone"), "separate")
        self.assertFalse(self.actions)

    def test_unauthorized_handoff(self):
        self.assertEqual(self.run_with(plan=lambda: "other"), "held")
        self.assertFalse(self.actions)

    def test_unknown_need(self):
        self.items[1] = self.items[1]._replace(needs=("x",))
        self.assertEqual(self.run_with(), "held")
        self.assertFalse(self.actions)

    def test_cycle(self):
        self.items[0] = self.items[0]._replace(needs=("b",))
        self.assertEqual(self.run_with(), "held")
        self.assertFalse(self.actions)

    def test_unrelated_observation(self):
        self.assertEqual(self.run_with(observe=lambda task: Observation("z", "done")), "held")
        self.assertEqual(self.actions, ["a"])

    def test_empty(self):
        self.items.clear()
        self.assertEqual(self.run_with(), "held")

    def test_limit(self):
        self.assertEqual(self.run_with(limit=1), "held")
        self.assertFalse(self.actions)

    def test_invalid_width(self):
        for v in (0, -1, True, 100):
            self.assertEqual(self.run_with(width=lambda kinds: v), "held")
        self.assertFalse(self.actions)

    def test_extra_preserves_work(self):
        status = self.run_with(
            verify=lambda e: Review("amend", ("missing",)) if len(e) < 3 else Review()
        )
        self.assertEqual(status, "published")
        self.assertEqual(self.actions, ["a", "b", "extra"])
        self.assertEqual(self.trace["reused"], 2)

    def test_second_repair_denied(self):
        self.assertEqual(self.run_with(verify=lambda _: Review("amend", ("again",))), "held")
        self.assertEqual(self.actions, ["a", "b", "extra"])

    def test_change_completed(self):
        def change(report):
            self.items[1] = Task("b", "measure", (), True)

        self.assertEqual(
            self.run_with(verify=lambda _: Review("amend", ("change",)), revise=change), "held"
        )
        self.assertEqual(self.actions, ["a", "b"])

    def test_partial_stop(self):
        self.items[1] = self.items[1]._replace(needs=())
        self.assertEqual(
            self.run_with(observe=lambda task: Observation(task.key, "stop")), "published"
        )
        self.assertEqual(self.actions, ["a"])

    def test_forged_finish(self):
        def skip(t):
            self.items.remove(self.items[-1])
            return Observation(t.key, "done")

        self.assertEqual(self.run_with(observe=skip), "held")
        self.assertEqual(self.actions, ["a"])


