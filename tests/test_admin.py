import importlib.util
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

spec=importlib.util.spec_from_file_location("battleverse_admin",Path(__file__).resolve().parents[1]/"admin/server.py")
app=importlib.util.module_from_spec(spec)
spec.loader.exec_module(app)

class AdminTests(unittest.TestCase):
    def test_settings_defaults(self):
        with tempfile.TemporaryDirectory() as d, patch.object(app,"CONFIG",Path(d)/"settings.json"):
            data=app.load_settings()
            clean=app.clean_settings(data)
            self.assertEqual(len(clean["roster"]),8)
            self.assertEqual(clean["cfg"]["quality"],1.5)
            self.assertTrue(clean["cfg"]["auto"])
            self.assertFalse(clean["cfg"]["demo"])

    def test_invalid_settings(self):
        with tempfile.TemporaryDirectory() as d, patch.object(app,"CONFIG",Path(d)/"settings.json"):
            data=app.load_settings()
            data["cfg"]["mode"]="invalid"
            with self.assertRaises(ValueError):app.clean_settings(data)

    def test_retain_key(self):
        with tempfile.TemporaryDirectory() as d, patch.object(app,"ENV",Path(d)/".env"):
            app.ENV.write_text("YOUTUBE_STREAM_KEY=test-secret-1234\nDISPLAY_NUMBER=97\n")
            app.save_encoder({"key":"","bitrate":17000,"preset":"ultrafast"})
            self.assertEqual(app.env_values()["YOUTUBE_STREAM_KEY"],"test-secret-1234")
            self.assertEqual(app.env_values()["DISPLAY_NUMBER"],"97")
            self.assertEqual(app.ENV.stat().st_mode & 0o777,0o600)
            with self.assertRaises(ValueError):app.save_encoder({"key":"bad;command","bitrate":17000,"preset":"ultrafast"})

    def test_metrics_no_secrets(self):
        with tempfile.TemporaryDirectory() as d, patch.object(app,"RUN",Path(d)):
            (app.RUN/"encoder.log").write_text("private stream address\nframe= 3600 fps= 60 bitrate=17271.6kbits/s speed=0.999x\r")
            self.assertEqual(app.encoder_stats("live"),{"frames":3600.0,"fps":60.0,"bitrate":17271.6,"speed":.999})

    def test_lock(self):
        with tempfile.TemporaryDirectory() as d, patch.object(app,"RUN",Path(d)):
            self.assertFalse(app.lock_busy())
            with (app.RUN/"stream.lock").open("a") as f:
                app.fcntl.flock(f,app.fcntl.LOCK_EX|app.fcntl.LOCK_NB)
                self.assertTrue(app.lock_busy())

if __name__=="__main__":unittest.main()
