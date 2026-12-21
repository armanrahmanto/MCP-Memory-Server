import json
import os
import tempfile
import unittest
from pathlib import Path
from extensions.gateway import Gateway,Principal
from extensions.memory_admin import read_manifest,dispatch

class MemoryAdminTests(unittest.TestCase):
    def test_manifest_permissions_and_symlink(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"record.json"
            p.write_text('{"synthetic":true}')
            p.chmod(0o600)
            self.assertEqual(read_manifest(p),{"synthetic":True})
            p.chmod(0o644)
            with self.assertRaises(PermissionError):
                read_manifest(p)
            p.chmod(0o600)
            link=p.with_name("link")
            link.symlink_to(p)
            with self.assertRaises(OSError):
                read_manifest(link)
            p.write_bytes(b"x"*32769)
            with self.assertRaises(ValueError):
                read_manifest(p)
    def test_dispatch_import_and_replace(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"memory.sqlite3"
            g=Gateway(path,Principal("operator","synthetic","supervisor"))
            g.knowledge.configure("synthetic","python","example")
            r=dict(project="synthetic",event="first",claim_key="design",value="old",reviewer="operator",reference="example")
            self.assertTrue(dispatch(path,"import",r)["created"])
            seq=json.loads(g.bootstrap())["claims"][0]["seq"]
            self.assertTrue(dispatch(path,"project-supersede",dict(project="synthetic",claim="design",event="second",expected_seq=seq,value="new",reviewer="operator",reference="example two"))["created"])
            self.assertEqual(json.loads(g.bootstrap())["claims"][0]["value"],"new")
            with self.assertRaises(ValueError):
                dispatch(path,"unknown",{})
