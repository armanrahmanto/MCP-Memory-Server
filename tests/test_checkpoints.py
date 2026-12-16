import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from extensions.tasks import TaskQueue
from extensions.checkpoints import Checkpoints

class CheckpointTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.q=TaskQueue(Path(tmp.name)/"tasks.sqlite3")
        self.cp=Checkpoints(self.q)
        self.q.register("p","a")
        self.q.register("p","b")
        self.q.enqueue("p","t","synthetic")

    def test_takeover(self):
        with patch("time.time",return_value=100):
            first=self.q.claim("p","a",seconds=10)["fence"]
            self.assertEqual(self.cp.save("p","a","t",first,"e1","step one"),1)
            self.assertEqual(self.cp.save("p","a","t",first,"e1","step one"),1)
            with self.assertRaises(ValueError):
                self.cp.save("p","a","t",first,"e1","changed")
        with patch("time.time",return_value=111):
            self.assertEqual(self.cp.watchdog("p")["recoverable"],["t"])
            second=self.q.claim("p","b")["fence"]
            self.assertEqual(self.cp.load("p","b","t",second)["state"],"step one")
            with self.assertRaises(PermissionError):
                self.cp.save("p","a","t",first,"e2","stale")
            with self.assertRaises(PermissionError):
                self.cp.load("p","a","t",first)
            self.assertEqual(self.cp.save("p","b","t",second,"e2","step two"),2)

    def test_retry_ceiling(self):
        for i in range(5):
            with patch("time.time",return_value=100+i*2):
                self.assertEqual(self.q.claim("p","a",seconds=1)["fence"],i+1)
        with patch("time.time",return_value=111):
            self.assertIsNone(self.q.claim("p","b"))

    def test_watchdog_quarantine(self):
        with patch("time.time",return_value=100):
            self.q.claim("p","a",seconds=1)
        with patch("time.time",return_value=102):
            self.assertEqual(self.cp.watchdog("p",max_attempts=1)["blocked"],["t"])
            self.assertIsNone(self.q.claim("p","b"))
