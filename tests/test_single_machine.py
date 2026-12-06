import tempfile,unittest
from pathlib import Path
from unittest.mock import patch
import cluster

class SingleMachineTests(unittest.TestCase):
    def test_local_worker_start_stop_and_fence(self):
        with tempfile.TemporaryDirectory() as d, patch("cluster.RUN",Path(d)):
            c=cluster.Cluster(required_workers=1)
            msg={"node":"local","state":"idle","ready":True,"steal":0,"load":0,"revision":cluster.RELEASE}
            cmd={"action":"start","profile":"4k60","key":"test-not-live","auto":True}
            with self.assertRaises(ValueError):c.command(cmd)
            for _ in range(3):c.poll(msg)
            self.assertEqual(c.status()["required_workers"],1)
            c.command({"action":"benchmark_begin","id":"a"*32})
            with self.assertRaises(ValueError):c.command(cmd)
            c.command({"action":"benchmark_end","id":"a"*32})
            c.command(cmd)
            self.assertFalse(c.auto)
            self.assertEqual(c.poll(msg)["action"],"run")
            with self.assertRaises(ValueError):c.poll(dict(msg,node="remote"))
            with self.assertRaises(ValueError):c.command({"action":"switch"})
            rid=c.run_id
            c.command({"action":"stop"})
            c.poll(dict(msg,stopped_id=rid))
            self.assertIsNone(c.active)
