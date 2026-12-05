import tempfile,unittest
from pathlib import Path
from unittest.mock import patch
import cluster
class LiveControlsTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.patch=patch("cluster.RUN",Path(self.tmp.name)); self.patch.start(); self.addCleanup(self.patch.stop)
        self.c=cluster.Cluster()
        for _ in range(3):
            for n in ("a","b"):
                self.c.poll({"node":n,"state":"idle","steal":0,"load":0,"ready":True,"stats":{}})
        self.c.command({"action":"start","profile":"4k60","key":"test-not-a-live-key","auto":True,"node":"a"})
        self.rid=self.c.run_id
    def heartbeat(self,**extra):
        return self.c.poll({"node":"a","state":"running","running_id":self.rid,"steal":0,"load":0,"ready":True,"stats":{},**extra})
    def test_mode_ack_persists(self):
        self.c.director.cfg["rotate"]=True
        self.c.command({"action":"game","command":"set_mode","mode":"bomb","when":"now"})
        q=self.heartbeat()["game"]
        self.assertEqual(q["mode"],"bomb")
        self.assertFalse(self.c.director.cfg["rotate"])
        self.heartbeat(command_ack=q["id"],command_result="applied",audio_path="ffmpeg-mix")
        self.assertEqual(self.c.settings["cfg"]["mode"],"bomb")
        self.assertEqual(self.c.status()["last_game_command"]["result"],"applied")
        self.assertEqual(self.c.status()["nodes"]["a"]["audio_path"],"ffmpeg-mix")
        self.assertEqual(self.c.run_id,self.rid)
    def test_queue_and_invalid(self):
        with self.assertRaises(ValueError):
            self.c.command({"action":"game","command":"set_mode","mode":"invalid","when":"now"})
        self.c.command({"action":"game","command":"set_mode","mode":"blade","when":"next"})
        q=self.heartbeat()["game"]
        self.assertEqual(q["when"],"next")
        self.heartbeat(command_ack=q["id"],command_result="failed")
        self.assertNotEqual(self.c.settings["cfg"]["mode"],"blade")
    def test_live_state(self):
        self.heartbeat(game_state={"phase":"running","battle":2,"mode":"thread","next_mode":"bomb","players":[{"name":"A","alive":True},{"name":"B","alive":True}]})
        self.assertEqual(self.c.status()["game_state"]["next_mode"],"bomb")
if __name__=="__main__":unittest.main()
