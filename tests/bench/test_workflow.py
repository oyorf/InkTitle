import unittest
import live
import realistic


class Workflow(unittest.TestCase):
    def test_keep_and_false_skip(self):
        result=realistic.evaluate(live.m.signals.continuation)
        self.assertGreaterEqual(result["n"],16)
        self.assertGreaterEqual(result["kept"]/result["same"],.70)
        self.assertEqual(result["false_skip"],0)
        self.assertEqual(len({e["prompt"] for e in result["records"]}),result["n"])
        self.assertTrue({"length","decision","question","parameter","handoff","symptom","independent"} <=
                        {e["group"] for e in result["records"]})
