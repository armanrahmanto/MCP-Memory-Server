import base64
import hashlib
import json
import tempfile
import unittest
from email import policy
from email.parser import BytesParser
from pathlib import Path
from extensions.auth import AgentAuth
from extensions.remote_dispatch import RemoteDispatch
from extensions.evidence import EvidenceLedger
from extensions.gmail_trigger import GmailTrigger,SCOPE
from extensions.instruction_controller import InstructionController

class InstructionIntegrationTests(unittest.TestCase):
    def test_two_cycles(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            auth=AgentAuth(root/"auth.db")
            remote=RemoteDispatch(root/"memory.db",auth)
            worker=auth.issue("computer","synthetic")
            other=auth.issue("computer","other")
            peer=auth.issue("peer","synthetic")
            ledger=EvidenceLedger(root/"memory.db")
            messages=[]
            def transport(url,data,headers):
                if url=="https://oauth2.googleapis.com/token":
                    return dict(scope=SCOPE,token_type="Bearer",access_token="synthetic")
                self.assertEqual(url,"https://gmail.googleapis.com/gmail/v1/users/me/messages/send")
                messages.append(BytesParser(policy=policy.default).parsebytes(
                    base64.urlsafe_b64decode(json.loads(data)["raw"])))
                return {"id":str(len(messages))}
            mail=GmailTrigger(sender="example@gmail.com",recipient="example@dotmail.com",
                client_id="synthetic",client_secret="synthetic",refresh_token="synthetic",transport=transport)
            c=InstructionController(root/"memory.db",ledger,mail,project="synthetic",agent="computer")
            c.control.set_state("synthetic","running")
            c.enable()
            for n in (1,2):
                expected=f"synthetic result {n}"
                event=c.send_next(f"Write fixture {n}")["event"]
                self.assertIn(event,messages[-1].get_content())
                self.assertIn(f"Write fixture {n}",messages[-1].get_content())
                key="instruction:"+event
                def report(token,marker,value):
                    return remote.call(token,"memory_observe",dict(event_id=key+":"+marker,claim_key=key,value=value))
                report(other,"received","received")
                report(peer,"received","received")
                report(peer,"completed","wrong")
                with self.assertRaises(PermissionError):
                    remote.call(peer,"memory_observe",dict(event_id="instruction-marker:computer:"+key+":received",claim_key=key,value="spoof"))
                self.assertEqual(ledger.instruction_status("synthetic","computer",event)["status"],"pending")
                report(worker,"received","received")
                self.assertEqual(c.poll(lambda *_:False)["state"],"waiting")
                self.assertEqual(len(messages),n)
                artifact=root/f"fixture-{n}.txt"
                artifact.write_text(expected)
                digest=hashlib.sha256(artifact.read_bytes()).hexdigest()
                report(worker,"completed",digest)
                def verify(e,report):
                    return (e==event and artifact.read_text()==expected
                            and report["reports"][-1]["value"]==hashlib.sha256(artifact.read_bytes()).hexdigest())
                self.assertEqual(c.poll(verify)["state"],"verified")
            self.assertEqual(len(messages),2)
            self.assertEqual(c.status()["cycles"],2)
            self.assertFalse(c.status()["enabled"])
            with self.assertRaises(PermissionError):
                c.send_next("third")
