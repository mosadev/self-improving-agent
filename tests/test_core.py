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
    def test_engineering_heldout_dataset(self):
        import json
        from decimal import Decimal
        from main import DATA
        cases = json.loads(DATA.read_text())
        engineering = [c for c in cases if c["domain"] == "engineering"]
        heldout = [c for c in engineering if c["split"] == "test"]
        self.assertEqual(len(heldout), 75)
        self.assertEqual(len({c["id"] for c in heldout}), 75)
        self.assertEqual(len({c["input"] for c in heldout}), 75)
        tolerance_cases = [c for c in heldout if "measured_mm" in c]
        self.assertEqual(len(tolerance_cases), 50)
        self.assertEqual(sum(c["must_contain"][0] == "PASS" for c in tolerance_cases), 25)
        self.assertEqual(sum(c["must_contain"][0] == "FAIL" for c in tolerance_cases), 25)
        dev_inputs = {c["input"] for c in engineering if c["split"] != "test"}
        for case in heldout:
            self.assertNotIn(case["input"], dev_inputs)
        for case in tolerance_cases:
            measurement = Decimal(case["measured_mm"])
            nominal = Decimal(case["nominal_mm"])
            tolerance = Decimal(case["tolerance_mm"])
            expected = "PASS" if nominal - tolerance <= measurement <= nominal + tolerance else "FAIL"
            self.assertEqual(case["must_contain"][0], expected, case["id"])
    def test_heldout_boundary_coverage(self):
        import json
        from decimal import Decimal
        from main import DATA
        cases = [c for c in json.loads(DATA.read_text()) if c["domain"] == "engineering" and c["split"] == "test" and "measured_mm" in c]
        signed_deltas = {
            Decimal(c["measured_mm"]) - Decimal(c["nominal_mm"]) for c in cases
        }
        self.assertTrue(any(delta < 0 for delta in signed_deltas))
        self.assertTrue(any(delta > 0 for delta in signed_deltas))
        self.assertTrue(any(Decimal(c["measured_mm"]) - Decimal(c["nominal_mm"]) == Decimal(c["tolerance_mm"]) for c in cases))
        self.assertTrue(any(Decimal(c["nominal_mm"]) - Decimal(c["measured_mm"]) == Decimal(c["tolerance_mm"]) for c in cases))
    def test_advanced_engineering_dataset(self):
        import json
        from main import DATA
        cases = [c for c in json.loads(DATA.read_text()) if c["domain"] == "engineering" and c["split"] == "test" and "expected_number" in c]
        self.assertEqual(len(cases), 25)
        for category in ("unit-conversion", "tolerance-stackup", "dimensional-analysis", "safety-factor", "multi-step"):
            self.assertEqual(sum(c["category"] == category for c in cases), 5)
        for case in cases:
            self.assertIn("FINAL ANSWER:", case["input"])
            self.assertEqual(
                verify("Reasoning.\nFINAL ANSWER: " + case["expected_number"] + " " + case["expected_unit"], case),
                1.0, case["id"])
            self.assertEqual(verify("FINAL ANSWER: 999999 " + case["expected_unit"], case), 0.0, case["id"])
    def test_numeric_verifier_rejects_wrong_unit_and_bait(self):
        case = {"expected_number": "25", "expected_unit": "m/s", "abs_tolerance": "0.001"}
        self.assertEqual(verify("90 km/h = 25 m/s", case), 0.0)
        self.assertEqual(verify("FINAL ANSWER: 25 km/h", case), 0.0)
        self.assertEqual(verify("FINAL ANSWER: 25 m/s", case), 1.0)
        self.assertEqual(verify("FINAL ANSWER: 25 m/s\nFINAL ANSWER: 25 m/s", case), 0.0)
        self.assertEqual(verify("FINAL ANSWER: 25.1 m/s", case), 0.0)
    def test_numeric_verifier_terminal_punctuation_and_superscript_units(self):
        case = {"expected_number": "0.03", "expected_unit": "m^2", "abs_tolerance": "0.00001"}
        self.assertEqual(verify("Area = 30,000 mm².\nFINAL ANSWER: 0.03 m²", case), 1.0)
        self.assertEqual(verify("FINAL ANSWER: 0.03 m^2.", case), 1.0)
        self.assertEqual(verify("FINAL ANSWER: 0.03 cm².", case), 0.0)
        self.assertEqual(verify("FINAL ANSWER: 0.3 m².", case), 0.0)
        scalar = {"expected_number": "2750", "expected_unit": "mm", "abs_tolerance": "0.001"}
        self.assertEqual(verify("FINAL ANSWER: 2750 mm.", scalar), 1.0)
        self.assertEqual(verify("FINAL ANSWER: 2750 mm; extra", scalar), 0.0)
    def test_numeric_verifier_tolerance(self):
        case = {"expected_number": "2513.274", "expected_unit": "N", "abs_tolerance": "0.1"}
        self.assertEqual(verify("FINAL ANSWER: 2513.3 N", case), 1.0)
        self.assertEqual(verify("FINAL ANSWER: 2513.5 N", case), 0.0)
    def test_dev_case(self): self.assertEqual(len(evaluate("engineering")["cases"]),1)
    def test_all_domains(self):
        for d in DOMAINS: self.assertEqual(len(evaluate(d)["cases"]),1)
if __name__=="__main__": unittest.main()
