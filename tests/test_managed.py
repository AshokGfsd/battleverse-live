import unittest
from unittest.mock import patch
import cluster
class ManagedTests(unittest.TestCase):
    def setUp(self):
        self.c=cluster.Cluster()
        self.rev="a"*40
        for _ in range(3):
            for n in ("a","b"): self.hb(n)
    def hb(self,n,boot="old",rev=None,**kw):
        return self.c.poll({"node":n,"state":"idle","ready":True,"steal":0,"load":0,"revision":rev or self.rev,"boot":boot,**kw})
    def start(self):
        return self.c.command({"action":"start","node":"a","profile":"1080p60","key":"test-not-live","auto":True})
    def test_active_update_refused(self):
        self.start()
        self.assertFalse(self.c.maintenance({"node":"b","boot":"old","revision":"b"*40})["granted"])
        with self.assertRaises(ValueError): self.c.command({"action":"maintenance_begin"})
        self.assertEqual(self.c.active,"a")
    def test_worker_update_fences_start(self):
        self.assertTrue(self.c.maintenance({"node":"b","boot":"old","revision":"b"*40})["granted"])
        self.hb("b")
        with self.assertRaises(ValueError):self.start()
        self.hb("b",boot="new",rev="b"*40)
        self.assertFalse(self.c.update_holds)
    def test_controller_update_fences_start(self):
        self.c.command({"action":"maintenance_begin"})
        with self.assertRaises(ValueError):self.start()
        self.c.command({"action":"maintenance_cancel"})
        self.start()
    def test_mixed_release_refused(self):
        self.hb("b",rev="b"*40)
        with patch("cluster.RELEASE",self.rev):
            with self.assertRaises(ValueError):self.start()
    def test_benchmark_fences_live_and_updates(self):
        bid="a"*32
        self.c.command({"action":"benchmark_begin","id":bid})
        with self.assertRaises(ValueError):self.start()
        with self.assertRaises(ValueError):self.c.command({"action":"maintenance_begin"})
        self.assertFalse(self.c.maintenance({"node":"b","boot":"old","revision":"b"*40})["granted"])
        self.c.command({"action":"benchmark_end","id":bid})
        self.start()
    def test_stable_mode_ignores_fps_dips(self):
        self.start()
        self.c.last_switch-=600
        for _ in range(25):
            self.hb("b")
            self.c.poll({"node":"a","state":"running","running_id":self.c.run_id,"steal":40,"load":0,"ready":True,"stats":{"interval_fps":30}})
        self.assertFalse(self.c.stopping)
if __name__=="__main__": unittest.main()
