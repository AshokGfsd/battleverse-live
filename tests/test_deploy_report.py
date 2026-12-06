"""Regression coverage for the actual deploy.sh report generator."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

class DeployReportTests(unittest.TestCase):
    def test_elapsed_and_native_profiles(self):
        script = (ROOT / "deploy.sh").read_text()
        marker = 'python3 - "$P" "$N" "$BRANCH" "$profile" "$w" "$h" "$fps" "$rate" <<\'PY\'\n'
        code = script.split(marker, 1)[1].split("\nPY\n", 1)[0]
        for profile,w,h,fps,rate in (
            ("1080p60",1080,1920,60,17000),
            ("1440p60",1440,2560,60,34000),
            ("4k30",2160,3840,30,42000),
            ("4k60",2160,3840,60,50000),
        ):
            with self.subTest(profile=profile), tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp)
                for mode,peak,source,dup in (
                    ("off",-91,"silent",0),
                    ("on",-20,"battleverse_97.monitor",2),
                ):
                    values = {
                        "encoder.log":f"frame= {30*fps} fps={fps} dup={dup} drop=0 speed=0.999x\n",
                        "probe.json":json.dumps({"streams":[{
                            "codec_name":"h264","width":w,"height":h,
                            "avg_frame_rate":f"{fps}/1","nb_read_frames":str(30*fps),"duration":"30.0"
                        }]}),
                        "exit":"0\n","elapsed":"39\n","source":source+"\n",
                        "audio.log":f"max_volume: {peak}.0 dB\n",
                        "cpu.log":"r b swpd st\n1 0 0 0\n2 0 0 0\n",
                    }
                    for suffix,value in values.items():
                        (path / f"{mode}.{suffix}").write_text(value)
                args = [sys.executable,"-c",code,str(path),"30","single-machine",profile,str(w),str(h),str(fps),str(rate)]
                result = subprocess.run(args,capture_output=True,text=True)
                self.assertEqual(result.returncode,0,result.stderr)
                report=json.loads((path/"report.json").read_text())
                self.assertEqual(report["audio_off"]["status"],"PASS")
                self.assertEqual(report["audio_on"]["status"],"PASS")
                self.assertEqual(report["audio_on"]["elapsed_seconds"],39)
                self.assertEqual(report["audio_on"]["duplicates"],2)
                (path/"on.elapsed").write_text("61\n")
                result=subprocess.run(args,capture_output=True,text=True)
                self.assertEqual(result.returncode,0,result.stderr)
                self.assertEqual(json.loads((path/"report.json").read_text())["audio_on"]["status"],"WARNING")
