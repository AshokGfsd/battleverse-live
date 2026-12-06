import unittest
from unittest.mock import patch
import cluster

class ClusterTests(unittest.TestCase):
    def setUp(self):
        self.clock=1000
        self.patcher=patch("cluster.time.monotonic",side_effect=lambda:self.clock)
        self.patcher.start(); self.addCleanup(self.patcher.stop)
        self.c=cluster.Cluster()
    def hb(self,node,state="idle",steal=0,run=None,stopped=None,stats=None):
        return self.c.poll({"node":node,"state":state,"steal":steal,"load":0,"ready":True,"running_id":run,"stopped_id":stopped,"stats":stats or {}})
    def start(self):
        for _ in range(3):
            self.hb("a"); self.hb("b")
            self.clock+=3
        self.c.command({"action":"start","node":"a","profile":"4k60","key":"test-key-not-real","auto":True})
        m=self.hb("a")
        self.assertEqual(m["action"],"run")
        return m["id"]
    def test_no_second_encoder_before_ack(self):
        rid=self.start()
        # Keep both heartbeats fresh during the anti-flap cooldown.
        self.c.performance_failover=True
        for _ in range(101):
            self.hb("b"); self.hb("a","running",0,run=rid); self.clock+=3
        for _ in range(20):
            self.hb("b"); self.hb("a","running",30,run=rid); self.clock+=3
        self.assertTrue(self.c.stopping)
        self.assertEqual(self.hb("b")["action"],"stop")
        self.hb("a","idle",0,stopped=rid)
        self.assertEqual(self.c.active,"b")
        self.assertEqual(self.hb("b")["action"],"run")
    def test_stale_node_blocks_takeover(self):
        rid=self.start()
        self.hb("a","running",0,run=rid)
        self.clock+=20
        for _ in range(3): self.hb("b"); self.clock+=3
        self.assertTrue(self.c.stopping)
        self.assertEqual(self.c.active,"a")
        self.assertEqual(self.hb("b")["action"],"stop")
        self.hb("a","idle",0,stopped=rid)
        self.assertEqual(self.c.active,"b")
    def test_stop_never_restarts(self):
        rid=self.start()
        self.hb("a","running",0,run=rid)
        self.c.command({"action":"stop"})
        self.assertEqual(self.hb("a","running",0,run=rid)["action"],"stop")
        self.hb("a","idle",0,stopped=rid)
        self.assertIsNone(self.c.active)
        self.assertIsNone(self.c.key)
    def test_key_not_in_dashboard(self):
        self.start()
        self.assertNotIn("test-key-not-real",str(self.c.status()))
    def test_start_requires_both_online(self):
        for _ in range(3): self.hb("a")
        with self.assertRaises(ValueError):
            self.c.command({"action":"start","profile":"4k60","key":"test-key-not-real","auto":True})

if __name__=="__main__": unittest.main()
