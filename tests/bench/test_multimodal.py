"""Offline gate boundary checks. Model evidence is produced only by the --live runner."""
import unittest
import sqlite3

import multimodal as mm


class Gates(unittest.TestCase):
    def test_no_intermediate_events(self):
        db=sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.execute("CREATE TABLE events(event TEXT,detail TEXT)")
        db.execute("INSERT INTO events VALUES('phase','T1')")
        self.assertEqual(mm.intermediate_events(db),0)
        db.executemany("INSERT INTO events VALUES(?,?)",[("progress",""),("phase","T0.5")])
        self.assertEqual(mm.intermediate_events(db),2)

    def test_stop_groups(self):
        samples = [dict(id=k,stop_ms=v) for k,v in zip(
            (c["id"] for c in mm.CASES),(30,45,53,55,50,830,40,67,55,61,85))]
        result = mm.stop_metrics(samples)
        self.assertEqual(result["t0_p50"],55)
        self.assertEqual(result["t0_max"],830)
        self.assertEqual(result["t1_p50"],54)
        self.assertEqual(result["t1_max"],61)

    def test_strict_boundaries(self):
        case=mm.CASES[1]
        row=dict(naming_calls=2,t0_calls=1,slot=["oneshot_image","spare"],title="Antigravity",observed_at_turn_end="Antigravity",
                 initial="置顶聊天列表",rss_mib=23.99,submit_ms=30,stop_ms=4500,errors=[],writes=[{},{}],
                 assessment=dict(grounded=True,needs_followup=True),wire=[dict(images=["low"]),dict(images=[])],
                 discard=1,provisional_write=True,answer="Antigravity",background_ms=3200,
                 t1_ms=3200,service_stop_ms=.999,refined=True)
        self.assertTrue(all(mm.validation(row,case).values()))
        for key,value in (("rss_mib",24),("stop_ms",4501),("observed_at_turn_end","Antigravity 初名"),("observed_at_turn_end",None),("background_ms",4501),
                          ("t1_ms",4501),("slot",["oneshot_image","reuse"]),("discard",0),("naming_calls",3),
                          ("assessment",dict(grounded=True,needs_followup=False)),("wire",[dict(images=[])])):
            with self.subTest(key=key):
                self.assertFalse(all(mm.validation({**row,key:value},case).values()))

    def test_slice_boundary(self):
        row=dict(naming_calls=1,t0_calls=1,slot=["reuse"],title="证书过期签名失败",observed_at_turn_end="证书过期签名失败",initial="签名失败",
                 rss_mib=22,submit_ms=30,stop_ms=61,service_stop_ms=.1,errors=[],parse_ms=4.999,slice_ms=4.99,
                 wire=[dict(images=[])],refined=False,discard=0,provisional_write=False,writes=[{}],
                 assessment=dict(grounded=True,needs_followup=False))
        self.assertTrue(all(mm.validation(row,mm.CASES[7]).values()))
        self.assertFalse(mm.validation(dict(row,service_stop_ms=2),mm.CASES[7])["service_stop"])
        self.assertFalse(mm.validation(dict(row,parse_ms=5),mm.CASES[7])["slice"])

    def test_warm_timing_includes_hook_process_and_actual_write(self):
        case=mm.CASES[0]
        row=dict(naming_calls=1,t0_calls=1,slot=["oneshot_image"],title="DNS",observed_at_turn_end="DNS",
                 initial="DNS",rss_mib=22,submit_ms=100,stop_ms=45,errors=[],writes=[{"title":"DNS"}],before=None,
                 assessment=dict(grounded=True,needs_followup=False),wire=[dict(images=["low"])],
                 discard=1,provisional_write=False,background_ms=None,t1_ms=None,service_stop_ms=.2,
                 refined=False,first_turn=True,locked=False,first_snapshot=False,claim_ms=40,parse_ms=.1,
                 initial_ms=5100,plugin_initial_ms=2800)
        self.assertTrue(all(mm.validation(row,case).values()))
        for key,value in (("plugin_initial_ms",2800.01),("before","previous"),("first_turn",False),
                          ("provisional_write",True),("naming_calls",2)):
            self.assertFalse(all(mm.validation({**row,key:value},case).values()))

    def test_double_cold_requires_actual_interruption(self):
        case=dict(mm.CASES[0],id="M0_cold")
        row=dict(naming_calls=2,t0_calls=1,slot=["oneshot_image","spare"],title="DNS",observed_at_turn_end="DNS",
                 initial=None,rss_mib=22,submit_ms=100,stop_ms=45,errors=[],writes=[{"title":"DNS"}],before=None,
                 assessment=None,wire=[dict(images=["low"]),dict(images=[])],generated_count=1,
                 discard=1,provisional_write=False,preempt_dispatch_ms=50,background_ms=3800,t1_ms=3750,service_stop_ms=.2,
                 refined=True,first_turn=True,locked=False,claim_ms=40,parse_ms=.1,preempted=True,interrupted=True)
        self.assertTrue(all(mm.validation(row,case).values()))
        for key,value in (("observed_at_turn_end",""),("interrupted",False),("background_ms",3801),("preempt_dispatch_ms",51),
                          ("preempt_dispatch_ms",None),("generated_count",2)):
            self.assertFalse(all(mm.validation({**row,key:value},case).values()))
