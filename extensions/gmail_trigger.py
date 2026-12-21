"""Trusted send-only Gmail adapter. No retries or remote MCP exposure."""
import base64
import json
import re
from email.message import EmailMessage
from urllib.parse import urlencode
from urllib.request import Request,build_opener,HTTPRedirectHandler
from extensions.knowledge import identifier

SCOPE="https://www.googleapis.com/auth/gmail.send"

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):
        raise ValueError("Unexpected OAuth/API redirect")

def post(url,data,headers):
    with build_opener(NoRedirect()).open(Request(url,data=data,headers=headers,method="POST"),timeout=20) as response:
        raw=response.read(65537)
    if len(raw)>65536:
        raise ValueError("Oversize response")
    return json.loads(raw)

class GmailTrigger:
    def __init__(self,*,sender,recipient,client_id,client_secret,refresh_token,transport=post):
        if not re.fullmatch(r"[^@\s\r\n]+@gmail\.com",sender,re.I):
            raise ValueError("Authenticated Gmail owner required")
        if not re.fullmatch(r"[A-Za-z0-9._+-]+@dotmail\.com",recipient,re.I):
            raise ValueError("Dot recipient required")
        self.sender=sender
        self.recipient=recipient
        self.credentials=dict(client_id=client_id,client_secret=client_secret,refresh_token=refresh_token,grant_type="refresh_token")
        self.transport=transport

    def send(self,project,event):
        identifier(project)
        if not isinstance(event,str) or not re.fullmatch(r"[0-9a-f]{32}",event):
            raise ValueError("Invalid reservation")
        return self._send("MCP task wake-up "+event,
            "Reservation: "+event+"\nProject: "+project+
            "\nCheck the current MCP task queue and authorized project instructions. "
            "Do not start work if no task can be claimed. Respect pause and stop instructions. "
            "Preserve checkpoints and report actual execution status.\n")

    def send_instruction(self,project,event,instruction):
        identifier(project)
        if not isinstance(event,str) or not re.fullmatch(r"[0-9a-f]{32}",event):
            raise ValueError("Invalid instruction ID")
        if not isinstance(instruction,str) or not instruction.strip() or len(instruction.encode())>12000:
            raise ValueError("Invalid instruction body")
        return self._send("Computer instruction "+event,
            "Instruction ID: "+event+"\nProject: "+project+
            "\nConfirm the authorized project matches before work. "
            "Respect pause and stop; do not repeat an already processed instruction. "
            "Report RECEIVED before work and COMPLETED or FAILED after work via memory_observe, "
            "using event_id instruction:"+event+":received/completed/failed (choose the applicable suffix), "
            "claim_key instruction:"+event+", and a value describing actual status and evidence. "
            "If MCP acknowledgement fails, do not start work.\n\nInstruction:\n"+instruction+"\n")

    def _send(self,subject,body):
        token=self.transport("https://oauth2.googleapis.com/token",
            urlencode(self.credentials).encode(),{"Content-Type":"application/x-www-form-urlencoded"})
        if token.get("scope")!=SCOPE or str(token.get("token_type","")).lower()!="bearer":
            raise ValueError("Unexpected OAuth scope or token type")
        access=token["access_token"]
        msg=EmailMessage()
        msg["From"]=self.sender
        msg["To"]=self.recipient
        msg["Subject"]=subject
        msg.set_content(body)
        raw=base64.urlsafe_b64encode(msg.as_bytes()).decode()
        response=self.transport("https://gmail.googleapis.com/gmail/v1/users/me/messages/send",
            json.dumps({"raw":raw}).encode(),{"Content-Type":"application/json","Authorization":"Bearer "+access})
        mid=response.get("id")
        if not isinstance(mid,str) or not mid:
            raise ValueError("Gmail delivery status unknown")
        # Acceptance by Gmail is not proof of delivery or Dot execution.
        return {"message_id":mid,"status":"accepted_by_gmail"}
