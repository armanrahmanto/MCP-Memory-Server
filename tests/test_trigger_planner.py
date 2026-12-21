import tempfile
import unittest
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
from extensions.tasks import TaskQueue
from extensions.trigger_planner import TriggerPlanner

class TriggerPlannerTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.q=TaskQueue(Path(tmp.name)/"memory.sqlite3")
        self.p=TriggerPlanner(self.q)
        self.q.enqueue("synthetic","a","example")

    def test_disabled_and_concurrent_reservation(self):
        self.assertEqual(self.p.reserve("synthetic")["status"],"disabled")
        self.p.enable(True)
        with ThreadPoolExecutor(max_workers=6) as pool:
            results=list(pool.map(lambda _:self.p.reserve("synthetic"),range(12)))
        self.assertEqual(sum(r["status"]=="reserved" for r in results),1)
        self.assertEqual(sum(r["status"]=="awaiting_ack" for r in results),11)
        event=next(r["event"] for r in results if r["status"]=="reserved")
        self.assertTrue(self.p.finish("synthetic",event,acknowledged=True))
        self.assertFalse(self.p.finish("synthetic",event,acknowledged=True))
        self.assertEqual(self.p.reserve("synthetic")["status"],"execution_unresolved")
        self.p.execution("synthetic",event,"synthetic-run","running")
        self.p.execution("synthetic",event,"synthetic-run","completed")
        self.assertEqual(self.p.reserve("synthetic")["status"],"cooldown")

    def test_global_rate_and_expiration(self):
        self.p.enable(True)
        self.q.enqueue("other","b","example")
        with patch("extensions.trigger_planner.time.time",return_value=100000):
            first=self.p.reserve("synthetic")
        with patch("extensions.trigger_planner.time.time",return_value=100601):
            self.assertEqual(self.p.reserve("other")["status"],"execution_unresolved")
            self.assertTrue(self.p.reconcile("synthetic",first["event"],confirmed_inactive=True))
            second=self.p.reserve("other")
            self.assertEqual(second["status"],"reserved")
            with self.assertRaises(ValueError):
                self.p.finish("synthetic",first["event"],acknowledged=True)
            self.p.finish("other",second["event"],acknowledged=False)
        with patch("extensions.trigger_planner.time.time",return_value=100800):
            self.assertEqual(self.p.reserve("synthetic")["status"],"rate_limited")

    def test_busy_idle_and_stop(self):
        self.p.enable(True)
        self.q.register("synthetic","worker")
        lease=self.q.claim("synthetic","worker")
        self.assertEqual(self.p.reserve("synthetic")["status"],"busy")
        self.assertTrue(self.q.complete("synthetic","worker","a",lease["fence"],"done"))
        self.assertEqual(self.p.reserve("synthetic")["status"],"idle")
        self.q.enqueue("synthetic","b","example")
        r=self.p.reserve("synthetic")
        self.p.enable(False)
        with self.assertRaises(ValueError):
            self.p.finish("synthetic",r["event"],acknowledged=True)
        self.assertEqual(self.p.reserve("synthetic")["status"],"disabled")

    def test_lifecycle_identity_and_reconciliation(self):
        self.p.enable(True)
        r=self.p.reserve("synthetic")
        e=r["event"]
        self.p.finish("synthetic",e,acknowledged=True)
        with self.assertRaises(ValueError):
            self.p.execution("synthetic",e,"run-a","completed")
        with self.assertRaises(ValueError):
            self.p.execution("other",e,"run-a","running")
        self.assertTrue(self.p.execution("synthetic",e,"run-a","running"))
        self.assertFalse(self.p.execution("synthetic",e,"run-a","running"))
        with self.assertRaises(ValueError):
            self.p.execution("synthetic",e,"run-b","completed")
        self.assertEqual(self.p.reserve("synthetic")["status"],"execution_unresolved")
        with self.assertRaises(PermissionError):
            self.p.reconcile("synthetic",e,confirmed_inactive=False)
        self.assertTrue(self.p.execution("synthetic",e,"run-a","completed"))
        self.assertFalse(self.p.execution("synthetic",e,"run-a","completed"))
        with self.assertRaises(ValueError):
            self.p.execution("synthetic",e,"run-a","running")
    def test_stop_requires_reconciliation_after_restart(self):
        self.p.enable(True)
        e=self.p.reserve("synthetic")["event"]
        self.p.enable(False)
        restarted=TriggerPlanner(self.q)
        restarted.enable(True)
        self.assertEqual(restarted.reserve("synthetic")["status"],"execution_unresolved")
        self.assertTrue(restarted.reconcile("synthetic",e,confirmed_inactive=True))
        self.assertEqual(restarted.reserve("synthetic")["status"],"cooldown")

    def test_restore_disables_trigger(self):
        from extensions.gateway import Gateway,Principal
        from extensions.backup import snapshot
        from extensions.restore import restore_memory
        root=Path(self.q.path).parent
        g=Gateway(self.q.path,Principal("operator","synthetic","supervisor"))
        self.p.enable(True)
        event=self.p.reserve("synthetic")["event"]
        snapshot(self.q.path,root/"snapshot")
        restore_memory(root/"snapshot",root/"restored.sqlite3")
        restored=TriggerPlanner(TaskQueue(root/"restored.sqlite3"))
        self.assertEqual(restored.reserve("synthetic")["status"],"disabled")
        restored.enable(True)
        self.assertEqual(restored.reserve("synthetic")["status"],"execution_unresolved")
        self.assertTrue(restored.reconcile("synthetic",event,confirmed_inactive=True))
