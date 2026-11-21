import unittest
from main import DOMAINS, solve, verify, evaluate
class SmokeTests(unittest.TestCase):
    def test_domains(self): self.assertEqual(len(DOMAINS),5)
    def test_mock(self): self.assertTrue(solve("hello").startswith("MOCK:"))
    def test_reject_live(self):
        with self.assertRaises(ValueError): solve("hello","openai")
    def test_verifier_positive(self): self.assertEqual(verify("PASS tolerance",{"must_contain":["PASS","tolerance"]}),1.0)
    def test_verifier_negative(self): self.assertEqual(verify("unknown",{"must_contain":["PASS"]}),0.0)
    def test_dev_case(self): self.assertEqual(len(evaluate("engineering")["cases"]),1)
    def test_all_domains(self):
        for d in DOMAINS: self.assertEqual(len(evaluate(d)["cases"]),1)
if __name__=="__main__": unittest.main()
