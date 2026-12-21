import tempfile
import unittest
from pathlib import Path
from extensions.evidence import EvidenceLedger
from extensions.instruction_controller import InstructionController

class Mail:
    def __init__(self):
        self.sent=[]
        self.fail=False
    def send_instruction(self,project,event,instruction):
        self.sent.append((project,event,instruction))
        if self.fail:
            raise TimeoutError()
        return {"status":"accepted_by_gmail"}

class ControllerTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/"memory.db"
        self.ledger=EvidenceLedger(Path(self.tmp.name)/"memory.db")
        self.mail=Mail()
        self.now=1000
        self.c=self.open()
        self.c.control.set_state("synthetic","running")
    def open(self):
        return InstructionController(self.path,self.ledger,self.mail,project="synthetic",
            agent="computer",max_cycles=2,timeout=60,clock=lambda:self.now)
    def report(self,event,marker):
        key="instruction:"+event
        self.ledger.append("synthetic",key+":"+marker,key,marker,"agent:computer")
    def test_two_cycles_and_restart(self):
        with self.assertRaises(PermissionError):
            self.c.send_next("one")
        self.c.enable()
        for task in ("one","two"):
            event=self.c.send_next(task)["event"]
            self.c=self.open()
            with self.assertRaises(PermissionError):
                self.c.send_next("duplicate")
            self.report(event,"received")
            self.assertEqual(self.c.poll(lambda *_:True)["state"],"waiting")
            self.report(event,"completed")
            self.assertEqual(self.c.poll(lambda *_:True)["state"],"verified")
        self.assertEqual(len(self.mail.sent),2)
        self.assertFalse(self.c.status()["enabled"])
        with self.assertRaises(ValueError):
            self.c.enable()
    def test_timeout_and_uncertain(self):
        self.c.enable()
        self.c.send_next("one")
        self.now+=61
        self.assertEqual(self.c.poll(lambda *_:True)["state"],"timeout")
        with self.assertRaises(PermissionError):
            self.c.send_next("two")
    def test_delivery_uncertainty(self):
        self.c.enable()
        self.mail.fail=True
        self.assertEqual(self.c.send_next("one")["state"],"uncertain")
        with self.assertRaises(ValueError):
            self.open().enable()
        self.assertEqual(len(self.mail.sent),1)
    def test_verification_and_stop(self):
        self.c.enable()
        event=self.c.send_next("one")["event"]
        self.report(event,"received")
        self.report(event,"completed")
        self.assertEqual(self.c.poll(lambda *_:False)["state"],"verification_failed")
        self.assertFalse(self.c.status()["enabled"])
    def test_stop_blocks_next(self):
        self.c.enable()
        self.c.stop()
        with self.assertRaises(PermissionError):
            self.c.send_next("one")
        self.assertEqual(self.mail.sent,[])

    def test_project_pause_and_stop_gate(self):
        self.c.control.set_state("synthetic","stopped")
        with self.assertRaises(PermissionError):
            self.c.enable()
        self.c.control.set_state("synthetic","running")
        self.c.enable()
        self.c.control.set_state("synthetic","paused")
        with self.assertRaises(PermissionError):
            self.c.send_next("one")
        self.assertEqual(self.mail.sent,[])
        self.assertEqual(self.c.status()["cycles"],0)
        self.c.control.set_state("synthetic","running")
        self.c.send_next("one")
        self.c.control.set_state("synthetic","stopped")
        with self.assertRaises(PermissionError):
            self.c.send_next("two")
        self.assertEqual(len(self.mail.sent),1)

    def test_separate_db_rejected(self):
        with self.assertRaises(ValueError):
            InstructionController(Path(self.tmp.name)/"separate.db",self.ledger,self.mail,
                project="synthetic",agent="computer")

    def test_direct_mode_blocks_queue_wake_up(self):
        from extensions.tasks import TaskQueue
        from extensions.trigger_planner import TriggerPlanner
        planner=TriggerPlanner(TaskQueue(self.path))
        with self.assertRaises(PermissionError):
            planner.enable(True)
        self.assertEqual(planner.reserve("synthetic")["status"],"disabled")
        self.c.stop()
        with self.assertRaises(PermissionError):
            planner.enable(True)

    def test_existing_queue_reservation_blocks_direct_mode(self):
        from extensions.tasks import TaskQueue
        from extensions.trigger_planner import TriggerPlanner
        path=Path(self.tmp.name)/"other.db"
        q=TaskQueue(path)
        q.enqueue("synthetic","one","fixture")
        planner=TriggerPlanner(q)
        planner.enable(True)
        event=planner.reserve("synthetic")["event"]
        ledger=EvidenceLedger(path)
        def direct():
            return InstructionController(path,ledger,self.mail,project="synthetic",agent="computer")
        with self.assertRaises(PermissionError):
            direct()
        planner.enable(False)
        with self.assertRaises(PermissionError):
            direct()
        planner.reconcile("synthetic",event,confirmed_inactive=True)
        direct()
        with self.assertRaises(PermissionError):
            planner.enable(True)

    def test_reconcile_never_resets_budget(self):
        self.c.enable()
        self.c.send_next("one")
        self.c.stop()
        with self.assertRaises(PermissionError):
            self.c.reconcile(confirmed_inactive=False,observed_cycles=1)
        with self.assertRaises(ValueError):
            self.c.reconcile(confirmed_inactive=True,observed_cycles=0)
        self.c.reconcile(confirmed_inactive=True,observed_cycles=1)
        self.assertEqual(self.c.status()["state"],"reconciled")
        self.assertFalse(self.c.status()["enabled"])
        self.c.enable()
        self.c.send_next("two")
        self.c.stop()
        self.c.reconcile(confirmed_inactive=True,observed_cycles=2)
        with self.assertRaises(ValueError):
            self.c.enable()

    def test_restore_requires_external_budget_reconciliation(self):
        from extensions.gateway import Gateway, Principal
        from extensions.backup import snapshot
        from extensions.restore import restore_memory
        Gateway(self.path,Principal("operator","synthetic","supervisor"))
        self.c.enable()
        self.c.send_next("one")
        root=Path(self.tmp.name)
        snapshot(self.path,root/"snapshot")
        restored=root/"restored.db"
        restore_memory(root/"snapshot",restored)
        c=InstructionController(restored,EvidenceLedger(restored),self.mail,
            project="synthetic",agent="computer",max_cycles=2,timeout=60,clock=lambda:self.now)
        self.assertEqual(c.status()["state"],"recovery_required")
        self.assertEqual(c.control.state("synthetic"),"stopped")
        c.control.set_state("synthetic","running")
        with self.assertRaises(ValueError):
            c.enable()
        c.reconcile(confirmed_inactive=True,observed_cycles=2)
        with self.assertRaises(ValueError):
            c.enable()
        self.assertEqual(len(self.mail.sent),1)
