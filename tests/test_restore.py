import tempfile
import unittest
import json
from pathlib import Path
from extensions.gateway import Gateway,Principal
from extensions.backup import snapshot
from extensions.restore import restore_memory

class RestoreTests(unittest.TestCase):
    def test_recover_memory_and_quarantine(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            live=root/"live.sqlite3"
            g=Gateway(live,Principal("a","p","supervisor"))
            g.ledger.append("p","e","rule","trusted","review",verified=True)
            g.enqueue("t","work")
            task=g.claim()
            g.save_checkpoint("t",task["fence"],"cp","progress")
            g.enqueue("queued","work")
            g.bootstrap()
            snapshot(live,root/"backup")
            live.unlink()
            restored=root/"restored.sqlite3"
            result=restore_memory(root/"backup",restored)
            self.assertEqual(result["quarantined"],2)
            recovered=Gateway(restored,Principal("a","p","supervisor"))
            self.assertEqual(json.loads(recovered.bootstrap())["claims"][0]["value"],"trusted")
            self.assertIsNone(recovered.claim())
            self.assertFalse(recovered.complete("t",task["fence"],"stale"))
            with self.assertRaises(PermissionError):
                recovered.load_checkpoint("t",task["fence"])
            with self.assertRaises(FileExistsError):
                restore_memory(root/"backup",restored)
