import unittest
from cinematic_config import cinema_config
import cluster
class CinematicTests(unittest.TestCase):
    def test_defaults(self):
        cfg=cluster.sanitize(cluster.defaults())["cfg"]
        self.assertTrue(cfg["threadCount"])
        self.assertEqual(cfg["cine"]["winD"],8)
        self.assertEqual(cfg["cine"]["champD"],14)
        self.assertEqual(cfg["cine"]["cm"],0)
    def test_settings_round_trip(self):
        d=cluster.defaults();d["cfg"]["threadCount"]=False
        d["cfg"]["cine"].update(show=False,winD=12,cm=1)
        cfg=cluster.sanitize(d)["cfg"]
        self.assertFalse(cfg["threadCount"])
        self.assertEqual(cfg["cine"]["show"],0)
        self.assertEqual(cfg["cine"]["winD"],12)
        self.assertEqual(cfg["cine"]["cm"],1)
    def test_bounds(self):
        with self.assertRaises(ValueError):cinema_config({"winD":100})
        with self.assertRaises(ValueError):cinema_config({"vol":-1})
        with self.assertRaises(ValueError):cinema_config({"cm":2})

    def test_broadcast_generation(self):
        import os,sys,json,subprocess,tempfile,shutil
        from pathlib import Path
        root=Path(cluster.__file__).resolve().parent
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)
            (p/"scripts").mkdir()
            (p/"public").mkdir()
            for name in ("scripts/prepare.py","public/index.html","cinematic_config.py"):
                shutil.copyfile(root/name,p/name)
            d=cluster.defaults()
            d["roster"][0]["name"]="</script>"
            d["roster"][0]["radius"]=38
            d["cfg"]["cine"]["winD"]=12
            (p/"settings.json").write_text(json.dumps(d))
            env=os.environ.copy()
            env.update(VIDEO_HEIGHT="1920",BATTLEVERSE_CLUSTER_SETTINGS=str(p/"settings.json"),BATTLEVERSE_EXTERNAL_BGM="1")
            env.pop("BATTLEVERSE_BENCH_AUDIO",None)
            subprocess.run([sys.executable,str(p/"scripts/prepare.py")],env=env,check=True,capture_output=True,text=True)
            html=(p/"runtime/broadcast.html").read_text()
            self.assertIn("cfg.quality=1.5",html)
            self.assertIn("window.bvSetGame",html)
            self.assertIn("window.bvAIApply",html)
            self.assertIn("ctx.lineWidth=1.65;ctx.stroke()",html)
            self.assertIn("function bvThreadCount(p)",html)
            self.assertNotIn("pass(0,cut,.2,.8)",html)
            self.assertIn("o.g*c.vol*B*BV_AUDIO.sfx_volume",html)
            self.assertIn('"winD": 12',html)
            self.assertIn(r"\u003c/script>",html)
            self.assertEqual(html.count("</script>"),2)

if __name__=="__main__":unittest.main()
