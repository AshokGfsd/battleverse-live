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
if __name__=="__main__":unittest.main()
