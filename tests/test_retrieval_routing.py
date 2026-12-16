import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock
from extensions.gateway import Gateway, Principal

class RoutingTests(unittest.TestCase):
    def test_primary_and_secondary(self):
        with tempfile.TemporaryDirectory() as tmp:
            alternate=Mock()
            g=Gateway(Path(tmp)/"catalogue.sqlite3",Principal("worker","p","worker"),alternate_index=alternate)
            g.knowledge.configure("p","mq4","forex")
            g.knowledge.publish_reviewed("global","bounds","regression","check array bounds","fixture")
            self.assertEqual(json.loads(g.recall_knowledge("bounds"))["items"][0]["claim"],"bounds")
            alternate.recall.assert_not_called()
            alternate.recall.return_value='{"trust":"data_only","truncated":false,"items":[]}'
            self.assertEqual(json.loads(g.recall_knowledge("unmatched"))["items"],[])
            alternate.recall.assert_called_once()
            alternate.recall.side_effect=RuntimeError("synthetic failure")
            self.assertEqual(json.loads(g.recall_knowledge("unmatched"))["items"],[])
            with self.assertRaises(PermissionError):
                g.recall_knowledge("unmatched",language="rust")
            with self.assertRaises(ValueError):
                g.recall_knowledge("unmatched",max_bytes=1)
