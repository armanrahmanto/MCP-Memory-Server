import tempfile
import unittest
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
from extensions.tasks import TaskQueue

class TaskTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.q=TaskQueue(Path(tmp.name)/"queue.sqlite3")
        for agent in ("a","b"):
            self.q.register("p",agent)

    def test_claim_and_fencing(self):
        self.assertTrue(self.q.enqueue("p","t","synthetic"))
        self.assertFalse(self.q.enqueue("p","t","synthetic"))
        with self.assertRaises(ValueError):
            self.q.enqueue("p","t","different")
        with patch("extensions.tasks.time.time",return_value=100):
            first=self.q.claim("p","a",seconds=10)
            self.assertIsNone(self.q.claim("p","b"))
            self.assertTrue(self.q.heartbeat("p","a","t",first["fence"],seconds=20))
        with patch("extensions.tasks.time.time",return_value=121):
            second=self.q.claim("p","b")
            self.assertGreater(second["fence"],first["fence"])
            self.assertFalse(self.q.complete("p","a","t",first["fence"],"old"))
            self.assertFalse(self.q.heartbeat("p","a","t",first["fence"]))
            self.assertTrue(self.q.complete("p","b","t",second["fence"],"done"))
            self.assertIsNone(self.q.claim("p","a"))

    def test_concurrent_claim(self):
        self.q.enqueue("p","t","synthetic")
        with ThreadPoolExecutor(max_workers=8) as pool:
            results=list(pool.map(lambda i:self.q.claim("p",("a","b")[i%2]),range(24)))
        self.assertEqual(sum(r is not None for r in results),1)

    def test_priority_and_project(self):
        self.q.enqueue("p","low","synthetic",priority=1)
        self.q.enqueue("p","high","synthetic",priority=2)
        self.q.enqueue("other","high","other",priority=100)
        with self.assertRaises(PermissionError):
            self.q.claim("other","a")
        self.assertEqual(self.q.claim("p","a")["task"],"high")
        self.assertEqual(self.q.claim("p","b")["task"],"low")
