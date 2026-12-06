import json,tempfile,unittest,wave
from pathlib import Path
import commentary_preview as cp

class PreviewTests(unittest.TestCase):
    def test_bank_preview(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            rel="commentary-cache/0123456789abcdef/1.wav"
            p=root/rel;p.parent.mkdir(parents=True)
            with wave.open(str(p),"wb") as w:
                w.setnchannels(1);w.setsampwidth(2);w.setframerate(24000);w.writeframes(b"\0"*480)
            (root/"commentary-bank.json").write_text(json.dumps({
                '["test"]':[{"file":rel,"text":"Sample"}],
                '["win","X"]':[{"file":"../../etc/passwd","text":"Invalid"}]}))
            (root/"commentary-meta.json").write_text(json.dumps({"voice":"am_fenrir","bank":"0123456789abcdef"}))
            data=cp.catalog(root);self.assertTrue(data["ready"])
            self.assertEqual(data["voice"],"am_fenrir")
            self.assertEqual(len(data["samples"]),1)
            self.assertEqual(cp.audio(root,data["samples"][0]["id"]),p.read_bytes())
            self.assertIsNone(cp.audio(root,"../../etc/passwd"))
            p.unlink();self.assertFalse(cp.catalog(root)["ready"])
    def test_missing_and_bad_bank(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertFalse(cp.catalog(d)["ready"])
            (Path(d)/"commentary-bank.json").write_text("invalid")
            self.assertEqual(cp.catalog(d)["samples"],[])
