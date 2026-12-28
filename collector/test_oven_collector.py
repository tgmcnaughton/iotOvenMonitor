import io
import json
import tempfile
import unittest
from unittest.mock import Mock
from pathlib import Path
from oven_collector import decode, sse_events, db_open, enqueue, flush

DEVICE = "a" * 24

def event():
    return json.dumps({"coreid": DEVICE, "data": json.dumps({
        "v": 1, "t": 1700000005, "s": 123, "q": 33, "m": 2, "f": [0, 1],
        "d": [[5, 3502, 2000], [0, 3515, None]]})})

class TestCollector(unittest.TestCase):
    def test_decode(self):
        lines = decode(event(), DEVICE)
        self.assertEqual(len(lines), 6)
        self.assertIn("temperature_f=350.2 1700000000", lines[0])
        self.assertIn("sequence=32i", lines[0])
        self.assertIn("valid=false", lines[3])
        self.assertNotIn("temperature_f", lines[3])
        self.assertIn("fault=1i,mode=2i 1700000005", lines[-1])
        self.assertEqual(decode(event(), "b" * 24), [])
    def test_slow_modes(self):
        e = json.loads(event())
        p = json.loads(e["data"])
        for m in (3, 4):
            p["m"] = m
            e["data"] = json.dumps(p)
            self.assertIn(f"mode={m}i", decode(json.dumps(e), DEVICE)[-1])
    def test_bad_packet(self):
        e = json.loads(event())
        p = json.loads(e["data"])
        p["d"][0][0] = 0
        e["data"] = json.dumps(p)
        with self.assertRaises(ValueError):
            decode(json.dumps(e), DEVICE)
    def test_sse(self):
        data = b": heartbeat\r\nevent: oven-data\r\ndata: " + event().encode() + b"\r\n\r\n"
        self.assertEqual(list(sse_events(io.BytesIO(data))), [event()])
    def test_outbox(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "queue.db"
            db = db_open(path)
            lines = decode(event(), DEVICE)
            enqueue(db, lines)
            with self.assertRaises(OSError):
                flush(db, Mock(side_effect=OSError("offline")))
            db.close()
            db = db_open(path)
            writer = Mock()
            self.assertEqual(flush(db, writer), 1)
            writer.assert_called_once_with("\n".join(lines))
            self.assertEqual(flush(db, writer), 0)
            db.close()

if __name__ == "__main__":
    unittest.main()
