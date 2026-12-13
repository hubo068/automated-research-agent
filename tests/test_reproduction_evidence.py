"""Check that a cited excerpt actually supports the reported number."""

import unittest

from paper_reproduction import new_task_fields
from reproduction_evidence import _contains_value, ground_suggestions


class ReproductionEvidenceTests(unittest.TestCase):
    def test_numeric_tokens_preserve_sign(self):
        for text in ("The offset was -1.", "The offset was −1.", "The offset was − 1."):
            with self.subTest(text=text):
                self.assertTrue(_contains_value(text, -1))
                self.assertFalse(_contains_value(text, 1))

    def test_exponents_and_equivalent_decimal_forms(self):
        for text in ("Use 0.0010.", "Use 1e-3.", "Use 1E−03.", "Use 1 × 10^{−3}.", "Use 1×10⁻³."):
            with self.subTest(text=text):
                self.assertTrue(_contains_value(text, 0.001))
                self.assertFalse(_contains_value(text, 1))
                self.assertFalse(_contains_value(text, -3))

    def test_matching_does_not_accept_parts_of_identifiers_or_numbers(self):
        for text, value in (("width 128", 12), ("unit conv1", 1), ("threshold .125", 125), ("rate 1.25", 1)):
            with self.subTest(text=text, value=value):
                self.assertFalse(_contains_value(text, value))
        self.assertTrue(_contains_value("Using seed 42.", 42))

    def test_grounding_downgrades_fabricated_excerpt_or_wrong_value(self):
        state = new_task_fields({"mode": "paper", "target": "Table 1", "metric": "Accuracy"})
        sources = [{"id": "1", "kind": "paper", "locator": "page 2", "content": "The offset was −1."}]

        def suggestion(excerpt, value):
            return {"parameters": [{"id": "offset", "status": "verified", "value": value,
                                    "evidence": [{"sourceId": "1", "excerpt": excerpt, "scope": "target",
                                                  "value": value}]}]}

        genuine = ground_suggestions(state, suggestion("The offset was −1.", -1), sources)[0]
        self.assertEqual(genuine["status"], "verified")
        wrong_value = ground_suggestions(state, suggestion("The offset was −1.", 1), sources)[0]
        self.assertEqual(wrong_value["status"], "unknown")
        self.assertNotIn("value", wrong_value["evidence"][0])
        fabricated = ground_suggestions(state, suggestion("The offset was 1.", 1), sources)[0]
        self.assertEqual(fabricated["status"], "unknown")
        self.assertEqual(fabricated["evidence"], [])


if __name__ == "__main__":
    unittest.main()
