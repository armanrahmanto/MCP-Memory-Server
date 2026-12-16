"""Single-process admission control; no credential material retained."""
import time
from threading import Lock

class Admission:
    def __init__(self,rate=2,burst=32,max_active=32,max_principals=1024):
        self.rate=rate
        self.burst=burst
        self.max_active=max_active
        self.max_principals=max_principals
        self.active=0
        self.buckets={}
        self.lock=Lock()

    def enter(self):
        with self.lock:
            if self.active>=self.max_active:
                return False
            self.active+=1
            return True

    def leave(self):
        with self.lock:
            self.active-=1

    def allow(self,principal):
        key=(principal.project,principal.agent)
        now=time.monotonic()
        with self.lock:
            if key not in self.buckets and len(self.buckets)>=self.max_principals:
                for k,(tokens,last) in list(self.buckets.items()):
                    if now-last>=self.burst/self.rate:
                        del self.buckets[k]
                if len(self.buckets)>=self.max_principals:
                    return False
            tokens,last=self.buckets.get(key,(self.burst,now))
            tokens=min(self.burst,tokens+(now-last)*self.rate)
            allowed=tokens>=1
            self.buckets[key]=(tokens-int(allowed),now)
            return allowed
