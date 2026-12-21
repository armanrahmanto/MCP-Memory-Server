import tempfile
import unittest
from pathlib import Path
from extensions.tasks import TaskQueue
from extensions.project_control import ProjectControl

class ProjectControlTests(unittest.TestCase):
    def test_default_and_isolation(self):
        with tempfile.TemporaryDirectory() as d:
            q = TaskQueue(Path(d)/'test.db')
            c = ProjectControl(q)
            self.assertIsNone(c.state('legacy'))
            self.assertTrue(c.register('alpha'))
            self.assertTrue(c.register('beta'))
            self.assertEqual(c.state('alpha'),'stopped')
            c.set_state('alpha','running')
            self.assertFalse(c.register('alpha'))
            self.assertEqual(c.state('alpha'),'running')
            self.assertEqual(c.state('beta'),'stopped')
            c.set_state('alpha','paused')
            self.assertEqual(ProjectControl(q).state('alpha'),'paused')
            with self.assertRaises(ValueError):
                c.set_state('alpha','invalid')
            with self.assertRaises(ValueError):
                c.set_state('legacy','running')

    def test_gateway_claim_policy_and_existing_lease(self):
        from extensions.gateway import Gateway, Principal
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/"memory.db"
            admin=Gateway(path,Principal("admin","alpha","supervisor"))
            worker=Gateway(path,Principal("worker","alpha","worker"))
            c=ProjectControl(admin.tasks)
            c.register("alpha")
            admin.enqueue("a","synthetic")
            admin.enqueue("b","synthetic")
            self.assertIsNone(worker.claim())
            c.set_state("alpha","running")
            task=worker.claim()
            c.set_state("alpha","paused")
            self.assertIsNone(worker.claim())
            self.assertTrue(worker.complete(task["task"],task["fence"],"done"))
            c.set_state("alpha","running")
            self.assertEqual(worker.claim()["task"],"b")
            c.set_state("alpha","stopped")
            self.assertIsNone(worker.claim())
