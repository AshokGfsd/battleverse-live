import base64,json,tempfile,unittest
import bgm_playlist as playlist
from pathlib import Path
from unittest.mock import patch
import cluster
class StudioTests(unittest.TestCase):
    def test_defaults(self):
        d=cluster.sanitize(cluster.defaults())
        self.assertEqual(len(d["roster"]),8)
        self.assertEqual(d["cfg"]["mode"],"thread")
    def test_bad_color(self):
        d=cluster.defaults(); d["roster"][0]["color"]="<script>"
        with self.assertRaises(ValueError): cluster.sanitize(d)
    def test_invalid_mode(self):
        d=cluster.defaults(); d["cfg"]["mode"]="not-a-mode"
        with self.assertRaises(ValueError): cluster.sanitize(d)
    def test_audio(self):
        self.assertEqual(cluster.audio_config({"bgm_volume":.4})["bgm_volume"],.4)
        self.assertEqual(cluster.audio_config({})["bgm_backend"],"separate")
        self.assertEqual(cluster.audio_config({"bgm_backend":"browser"})["bgm_backend"],"browser")
        with self.assertRaises(ValueError):cluster.audio_config({"bgm_backend":"invalid"})
        with self.assertRaises(ValueError): cluster.audio_config({"sfx_volume":2})
    def test_shared_settings_and_bgm_remove(self):
        with tempfile.TemporaryDirectory() as p, patch("cluster.RUN",Path(p)):
            c=cluster.Cluster()
            d=cluster.defaults(); d["cfg"]["mode"]="bomb"
            c.command({"action":"settings","settings":d})
            self.assertEqual(json.loads((Path(p)/"settings.json").read_text())["cfg"]["mode"],"bomb")
            c.command({"action":"bgm","data":None})
            self.assertFalse(c.audio["bgm_enabled"])
    def test_playlist_chunked_upload_over_4_mib(self):
        with tempfile.TemporaryDirectory() as p, patch("cluster.RUN",Path(p)), patch("bgm_playlist.validate_mp3"), patch("bgm_playlist.RESERVE",0):
            root=Path(p);c=cluster.Cluster();first="a"*32;second="b"*32
            data=base64.b64encode(b"x"*playlist.CHUNK).decode()
            for i in range(5):
                c.command({"action":"bgm_chunk","id":first,"offset":i*playlist.CHUNK,"name":"First.mp3","data":data,"final":i==4})
            self.assertEqual(c.bgm[0]["size"],5*playlist.CHUNK)
            c.command({"action":"bgm_chunk","id":second,"offset":0,"name":"Second.mp3","data":data,"final":True})
            c.command({"action":"bgm_reorder","ids":[second,first]})
            self.assertEqual([x["id"] for x in playlist.manifest(root)],[second,first])
            with self.assertRaises(ValueError):c.command({"action":"bgm_reorder","ids":[first,first]})
            c.command({"action":"bgm_remove","id":first})
            self.assertFalse(playlist.track_path(root,first).exists())
            self.assertEqual(len(c.bgm),1)
            c.command({"action":"bgm_clear"})
            self.assertFalse(c.bgm);self.assertFalse(c.audio["bgm_enabled"])
    def test_playlist_migrates_legacy(self):
        with tempfile.TemporaryDirectory() as p,patch("cluster.RUN",Path(p)):
            root=Path(p);(root/"bgm.mp3").write_bytes(b"old music")
            c=cluster.Cluster()
            self.assertEqual(c.bgm[0]["id"],"legacy")
            self.assertEqual((root/"bgm.mp3").read_bytes(),b"old music")
    def test_playlist_sync_gate(self):
        with tempfile.TemporaryDirectory() as p,patch("cluster.RUN",Path(p)):
            (Path(p)/"bgm.mp3").write_bytes(b"old music")
            c=cluster.Cluster();c.audio["bgm_enabled"]=True
            for _ in range(3):
                for name in ("one","two"):c.poll({"node":name,"state":"idle","ready":True,"steal":0,"load":0,"revision":cluster.RELEASE})
            start={"action":"start","profile":"4k60","key":"test-key-123","auto":True}
            with self.assertRaisesRegex(ValueError,"playlist syncing"):c.command(start)
            for name in ("one","two"):
                c.poll({"node":name,"state":"idle","ready":True,"steal":0,"load":0,"revision":cluster.RELEASE,"bgm_version":c.bgm_version})
            self.assertTrue(c.status()["bgm_ready"])
            c.command(start)
            self.assertTrue(c.active)
    def test_720_profile(self):
        self.assertEqual(cluster.PROFILES["720p60"],(1280,60,8000))
    def test_4k60_network_test_profile(self):
        self.assertEqual(cluster.PROFILES["4k60-40"],(3840,60,40000))
        self.assertEqual(cluster.PROFILES["4k60"],(3840,60,50000))
if __name__=="__main__": unittest.main()
