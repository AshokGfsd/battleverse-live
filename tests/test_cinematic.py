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
            for name in ("scripts/prepare.py","scripts/commentary.js","scripts/live-controls.js","public/index.html","cinematic_config.py"):
                shutil.copyfile(root/name,p/name)
            d=cluster.defaults()
            d["roster"][0]["name"]="</script>"
            d["roster"][0]["radius"]=38
            d["cfg"]["cine"]["winD"]=12
            (p/"settings.json").write_text(json.dumps(d))
            env=os.environ.copy()
            env.update(VIDEO_HEIGHT="1920",BATTLEVERSE_CLUSTER_SETTINGS=str(p/"settings.json"),BATTLEVERSE_EXTERNAL_BGM="1")
            env.pop("BATTLEVERSE_BENCH_AUDIO",None)
            env["BV_RENDER_CACHE"]="1"
            subprocess.run([sys.executable,str(p/"scripts/prepare.py")],env=env,check=True,capture_output=True,text=True)
            html=(p/"runtime/broadcast.html").read_text()
            self.assertIn("cfg.quality=1.5",html)
            self.assertIn("window.bvSetGame",html)
            self.assertIn("window.bvAIApply",html)
            self.assertIn("window.bvCommentaryState",html)
            self.assertIn("window.bvApplySettings",html)
            self.assertIn("window.bvApplyAudio",html)
            self.assertNotIn("SP.speak(u)",html)
            self.assertIn("ctx.lineWidth=1.65;ctx.stroke()",html)
            self.assertIn("function bvThreadCount(p)",html)
            self.assertNotIn("pass(0,cut,.2,.8)",html)
            self.assertIn("o.g*c.vol*B*BV_AUDIO.sfx_volume",html)
            self.assertIn('"winD": 12',html)
            self.assertIn(r"\u003c/script>",html)
            self.assertEqual(html.count("</script>"),2)
            self.assertIn("function bvBand(",html)
            self.assertIn("bvStaticRim()",html)
            self.assertIn("bvHeader();",html)
            self.assertIn("bvFooter();",html)
            env["VIDEO_HEIGHT"]="3840"
            env["BV_RENDER_CACHE"]="0"
            subprocess.run([sys.executable,str(p/"scripts/prepare.py")],env=env,check=True,capture_output=True,text=True)
            baseline=(p/"runtime/broadcast.html").read_text()
            self.assertNotIn("function bvBand(",baseline)
            self.assertIn("cfg.quality=3.0",baseline)
            env["BV_RENDER_CACHE"]="1"
            subprocess.run([sys.executable,str(p/"scripts/prepare.py")],env=env,check=True,capture_output=True,text=True)
            optimized=(p/"runtime/broadcast.html").read_text()
            self.assertIn("cfg.quality=3.0",optimized)
            self.assertIn("function bvBand(",optimized)
            env["BV_RENDER_CACHE"]="0"
            env["BV_RENDER_PROFILE"]="1"
            subprocess.run([sys.executable,str(p/"scripts/prepare.py")],env=env,check=True,capture_output=True,text=True)
            profiled=(p/"runtime/broadcast.html").read_text()
            self.assertIn("bvTimed(\'render_total\',render)",profiled)
            self.assertIn("interval_p95_ms",profiled)
            self.assertNotIn("function bvBand(",profiled)
            self.assertIn("cfg.quality=3.0",profiled)

if __name__=="__main__":unittest.main()
