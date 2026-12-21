import base64
import json
import unittest
from email import policy
from email.parser import BytesParser
from extensions.gmail_trigger import GmailTrigger,SCOPE

class GmailTriggerTests(unittest.TestCase):
    def setUp(self):
        self.calls=[]
        self.scope=SCOPE
        def transport(url,data,headers):
            self.calls.append((url,data,headers))
            if len(self.calls)==1:
                return dict(scope=self.scope,token_type="Bearer",access_token="synthetic-token")
            return dict(id="synthetic-message")
        self.adapter=GmailTrigger(sender="example@gmail.com",recipient="example@dotmail.com",
            client_id="synthetic",client_secret="synthetic",refresh_token="synthetic",transport=transport)
    def test_send_only_and_fixed_recipient(self):
        result=self.adapter.send("synthetic","a"*32)
        self.assertEqual(result["status"],"accepted_by_gmail")
        message=BytesParser(policy=policy.default).parsebytes(base64.urlsafe_b64decode(json.loads(self.calls[1][1])["raw"]))
        self.assertEqual(message["To"],"example@dotmail.com")
        self.assertEqual(message["From"],"example@gmail.com")
        self.assertIn("a"*32,message.get_content())
    def test_scope_rejected(self):
        self.scope="https://mail.google.com/"
        with self.assertRaises(ValueError):
            self.adapter.send("synthetic","a"*32)
        self.assertEqual(len(self.calls),1)
    def test_invalid_reservation_rejected(self):
        with self.assertRaises(ValueError):
            self.adapter.send("synthetic","bad")
        self.assertEqual(self.calls,[])
    def test_dynamic_instruction(self):
        result=self.adapter.send_instruction("synthetic","b"*32,"Inspect synthetic fixture only.")
        self.assertEqual(result["status"],"accepted_by_gmail")
        message=BytesParser(policy=policy.default).parsebytes(base64.urlsafe_b64decode(json.loads(self.calls[1][1])["raw"]))
        self.assertEqual(message["To"],"example@dotmail.com")
        self.assertEqual(message["Subject"],"Computer instruction "+"b"*32)
        body=message.get_content()
        self.assertIn("Inspect synthetic fixture only.",body)
        self.assertIn("memory_observe",body)
        self.assertIn("b"*32,body)
        self.assertNotIn("current MCP task queue",body)

    def test_invalid_instruction_no_network(self):
        for event,body in (("bad","test"),("b"*32,""),("b"*32,"é"*6001)):
            with self.assertRaises(ValueError):
                self.adapter.send_instruction("synthetic",event,body)
        self.assertEqual(self.calls,[])
