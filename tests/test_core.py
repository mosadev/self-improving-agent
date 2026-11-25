import unittest
from main import DOMAINS, solve, verify, evaluate
class SmokeTests(unittest.TestCase):
    def test_domains(self): self.assertEqual(len(DOMAINS),5)
    def test_mock(self): self.assertTrue(solve("hello").startswith("MOCK:"))
    def test_reject_live(self):
        with self.assertRaises(ValueError): solve("hello","openai")
    def test_verifier_positive(self): self.assertEqual(verify("PASS tolerance",{"must_contain":["PASS","tolerance"]}),1.0)
    def test_verifier_negative(self): self.assertEqual(verify("unknown",{"must_contain":["PASS"]}),0.0)
    def test_engineering_pass_without_literal_pass(self):
        case = {"id": "engineering-test", "must_contain": ["PASS", "tolerance"]}
        self.assertEqual(verify("Yes, 20.08 mm falls within the tolerance range.", case), 1.0)
    def test_engineering_fail_without_literal_fail(self):
        case = {"id": "engineering-dev", "must_contain": ["FAIL", "tolerance"]}
        self.assertEqual(verify("19.85 mm is outside the tolerance range.", case), 1.0)
        self.assertEqual(verify("19.85 mm is not within tolerance.", case), 1.0)
    def test_engineering_wrong_or_ambiguous_verdict(self):
        case = {"id": "engineering-test", "must_contain": ["PASS", "tolerance"]}
        self.assertEqual(verify("No, 20.08 mm is outside tolerance.", case), 0.0)
        self.assertEqual(verify("The tolerance is 0.1 mm.", case), 0.0)
        self.assertEqual(verify("It does not meet tolerance.", case), 0.0)
    def test_engineering_dev_rejects_pass(self):
        case = {"id": "engineering-dev", "must_contain": ["FAIL", "tolerance"]}
        self.assertEqual(verify("Yes, it is within tolerance.", case), 0.0)
    def test_dev_case(self): self.assertEqual(len(evaluate("engineering")["cases"]),1)
    def test_all_domains(self):
        for d in DOMAINS: self.assertEqual(len(evaluate(d)["cases"]),1)
if __name__=="__main__": unittest.main()
