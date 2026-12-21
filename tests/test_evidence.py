import tempfile
import unittest
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from extensions.evidence import EvidenceLedger

class EvidenceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name)/"test.sqlite3"
        self.ledger = EvidenceLedger(self.path)
    def tearDown(self):
        self.tmp.cleanup()
    def add(self, event="e1", value="rule", verified=True, project="p"):
        return self.ledger.append(project,event,"key",value,"synthetic",verified=verified)
    def test_replay(self):
        self.assertTrue(self.add())
        self.assertFalse(self.add())
        with self.assertRaises(ValueError):
            self.add(value="different")
        self.assertEqual(EvidenceLedger(self.path).resolve("p","key")["value"],"rule")
    def test_conflict_and_isolation(self):
        self.add()
        self.add("e2","guess",False)
        self.assertEqual(self.ledger.resolve("p","key")["value"],"rule")
        self.add("e3","different")
        self.assertEqual(self.ledger.resolve("p","key")["status"],"conflict")
        self.assertEqual(self.ledger.resolve("other","key")["status"],"unverified")
        self.assertTrue(self.add(project="other"))
    def test_concurrent_replay(self):
        with ThreadPoolExecutor(max_workers=10) as pool:
            self.assertEqual(sum(pool.map(lambda _: self.add(),range(30))),1)

    def test_instruction_status_scope_and_lifecycle(self):
        event="a"*32
        key="instruction:"+event
        def report(marker,project="p",source="agent:computer",verified=False):
            return self.ledger.append(project,key+":"+marker,key,marker,source,verified=verified)
        status=lambda: self.ledger.instruction_status("p","computer",event)
        self.assertEqual(status()["status"],"pending")
        report("received",project="other")
        self.assertEqual(status()["status"],"pending")
        report("received")
        self.assertEqual(status()["status"],"received")
        self.assertFalse(report("received"))
        report("completed")
        self.assertEqual(status()["status"],"completed")
        self.assertFalse(status()["verified"])
        report("failed")
        self.assertEqual(status()["status"],"conflict")

    def test_instruction_status_wrong_agent_and_order(self):
        event="b"*32
        key="instruction:"+event
        self.ledger.append("p",key+":received",key,"received","agent:other")
        self.assertEqual(self.ledger.instruction_status("p","computer",event)["status"],"pending")
        self.ledger.append("p",key+":completed",key,"done","agent:computer")
        self.assertEqual(self.ledger.instruction_status("p","computer",event)["status"],"conflict")
        with self.assertRaises(ValueError):
            self.ledger.instruction_status("p","computer","bad")

    def test_instruction_status_failure_and_verified_exclusion(self):
        event="c"*32
        key="instruction:"+event
        self.ledger.append("p",key+":completed",key,"done","agent:computer",verified=True)
        self.assertEqual(self.ledger.instruction_status("p","computer",event)["status"],"pending")
        self.ledger.append("p",key+":received",key,"received","agent:computer")
        self.ledger.append("p",key+":failed",key,"failed","agent:computer")
        self.assertEqual(self.ledger.instruction_status("p","computer",event)["status"],"failed")

    def test_legacy_marker_replay_and_other_agent_collision(self):
        from contextlib import closing
        event="d"*32
        key="instruction:"+event
        with closing(self.ledger._connect()) as db, db:
            db.execute("INSERT INTO evidence(project,event_id,claim_key,value,source,verified) VALUES(?,?,?,?,?,0)",
                       ("p",key+":received",key,"received","agent:computer"))
            db.execute("INSERT INTO evidence(project,event_id,claim_key,value,source,verified) VALUES(?,?,?,?,?,0)",
                       ("p",key+":completed",key,"spoof","agent:other"))
        self.assertFalse(self.ledger.append("p",key+":received",key,"received","agent:computer"))
        self.assertTrue(self.ledger.append("p",key+":completed",key,"done","agent:computer"))
        self.assertEqual(self.ledger.instruction_status("p","computer",event)["status"],"completed")
        with self.assertRaises(ValueError):
            self.ledger.append("p",key+":received",key,"different","agent:computer")
