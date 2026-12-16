import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
from extensions.gateway import Principal
from extensions.rate_limit import Admission

class AdmissionTests(unittest.TestCase):
    def test_refill_and_identity(self):
        a=Admission(rate=2,burst=2)
        p=Principal("agent","project","worker")
        with patch("extensions.rate_limit.time.monotonic",return_value=100):
            self.assertTrue(a.allow(p))
            self.assertTrue(a.allow(p))
            self.assertFalse(a.allow(p))
            self.assertFalse(a.allow(Principal("agent","project","supervisor")))
            self.assertTrue(a.allow(Principal("agent","other","worker")))
        with patch("extensions.rate_limit.time.monotonic",return_value=100.5):
            self.assertTrue(a.allow(p))
            self.assertFalse(a.allow(p))

    def test_concurrent_admission(self):
        a=Admission(max_active=4)
        with ThreadPoolExecutor(max_workers=16) as pool:
            results=list(pool.map(lambda _:a.enter(),range(64)))
        self.assertEqual(sum(results),4)
        for _ in range(4): a.leave()
        self.assertEqual(a.active,0)
        self.assertTrue(a.enter())

    def test_bounded_registry(self):
        a=Admission(rate=1,burst=2,max_principals=1)
        with patch("extensions.rate_limit.time.monotonic",return_value=100):
            self.assertTrue(a.allow(Principal("a","p","worker")))
            self.assertFalse(a.allow(Principal("b","p","worker")))
        with patch("extensions.rate_limit.time.monotonic",return_value=102):
            self.assertTrue(a.allow(Principal("b","p","worker")))
            self.assertEqual(len(a.buckets),1)
