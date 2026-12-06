import json,tempfile,unittest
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
    def test_720_profile(self):
        self.assertEqual(cluster.PROFILES["720p60"],(1280,60,8000))
    def test_4k60_network_test_profile(self):
        self.assertEqual(cluster.PROFILES["4k60-40"],(3840,60,40000))
        self.assertEqual(cluster.PROFILES["4k60"],(3840,60,50000))
if __name__=="__main__": unittest.main()
