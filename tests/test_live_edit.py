import tempfile,unittest
from pathlib import Path
from unittest.mock import patch
import cluster
class LiveEditTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.p=patch("cluster.RUN",Path(self.tmp.name));self.p.start();self.addCleanup(self.p.stop)
        self.c=cluster.Cluster(required_workers=1)
        self.hb={"node":"local","state":"idle","ready":True,"steal":0,"load":0,"revision":cluster.RELEASE}
        for _ in range(3):self.c.poll(self.hb)
        self.c.command({"action":"start","profile":"1080p60","key":"test-not-live"})
        self.hb.update(state="running",running_id=self.c.run_id);self.c.poll(self.hb)
    def ack(self):
        q=self.c.game_cmd
        self.c.poll(dict(self.hb,command_ack=q["id"],command_result="applied"))
    def test_live_rules(self):
        d=cluster.defaults();d["cfg"]["speed"]=300;d["roster"][0]["name"]="Test"
        self.c.command({"action":"settings","settings":d,"when":"next"})
        self.assertNotIn("settings",self.c.status()["game_command_pending"])
        self.assertEqual(self.c.game_cmd["when"],"next")
        self.ack();self.assertEqual(self.c.settings["cfg"]["speed"],300)
        self.assertEqual(self.c.active,"local")
    def test_audio_isolated(self):
        d=cluster.defaults();d["cfg"]["speed"]=400;d["cfg"]["cine"]["cm"]=1
        a=self.c.audio.copy();a["sfx_volume"]=.4
        self.c.command({"action":"audio","audio":a,"settings":d})
        self.ack();self.assertEqual(self.c.audio["sfx_volume"],.4)
        self.assertEqual(self.c.settings["cfg"]["cine"]["cm"],1)
        self.assertEqual(self.c.settings["cfg"]["speed"],240)
    def test_backend_locked(self):
        a=self.c.audio.copy();a["bgm_backend"]="browser"
        with self.assertRaises(ValueError):self.c.command({"action":"audio","audio":a,"settings":cluster.defaults()})
