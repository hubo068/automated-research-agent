"""Regression coverage for planning and evidence-specific reproduction gates."""

import unittest

from paper_reproduction import make_report, new_task_fields, record_results, update_state


ADAPTER = """def run_trial(config, seed, split, phase):
    return evaluate(config, seed, split, phase)
"""


def state_for_paper(**extra):
    return new_task_fields({"mode": "paper", "source": "Paper PDF", "target": "Table 2, row 3",
                            "metric": "Accuracy", "publishedValue": 0.8, "tolerance": 0.01, **extra})


def disputed_parameter(key, first, second, *, impact="high"):
    return {
        "id": key,
        "impact": impact,
        "status": "unknown",
        "candidates": [{"value": first, "reason": "Main method description"},
                       {"value": second, "reason": "Cited alternative"}],
    }


def plan_request(**extra):
    return {"action": "plan", "seeds": [4, 7], "split": "official", "maxRuns": 24, **extra}


def synthetic_rows(state, method_by_case):
    return [{"trialId": trial["id"], "method": method_by_case[trial["caseId"]], "baseline": 0.75}
            for trial in state["plan"]["trials"]]


class PaperReproductionTests(unittest.TestCase):
    def test_github_requires_exact_commit_and_keeps_reference_alias(self):
        request = {"mode": "github", "target": "Table 2", "metric": "Accuracy",
                   "repository": "https://github.com/example/method.git", "referenceValue": 0.9}
        with self.assertRaisesRegex(ValueError, "GitHub"):
            new_task_fields({**request, "revision": "main"})
        state = new_task_fields({**request, "revision": "A" * 40})
        self.assertEqual(state["revision"], "a" * 40)
        self.assertEqual(state["repository"], "https://github.com/example/method")
        self.assertEqual(state["publishedValue"], 0.9)

    def test_conflicting_direct_evidence_gates_planning(self):
        row = disputed_parameter("batch", 16, 32)
        row.update(status="verified", value=16, evidence=[
            {"kind": "paper", "locator": "p. 3", "excerpt": "batch size 16", "value": 16},
            {"kind": "config", "locator": "train.yaml:8", "excerpt": "batch: 32", "value": 32},
        ])
        state = update_state(state_for_paper(), {"action": "evidence", "parameters": [row]})
        self.assertEqual(state["parameters"][0]["status"], "conflict")
        with self.assertRaisesRegex(ValueError, "batch"):
            update_state(state, plan_request())
        with self.assertRaisesRegex(ValueError, "依据"):
            update_state(state, {"action": "decide", "id": "batch", "value": 16})
        state = update_state(state, {"action": "decide", "id": "batch", "value": 16,
                                     "reason": "Use paper as the anchor", "vary": True})
        state = update_state(state, plan_request())
        self.assertEqual([case["config"]["batch"] for case in state["plan"]["cases"]], [16, 32])

    def test_default_documentation_does_not_verify_target_value(self):
        parameter = {"id": "window", "value": 20, "status": "verified", "evidence": [
            {"kind": "dependency", "locator": "tool 1.4 documentation", "excerpt": "default 20", "value": 20},
        ]}
        with self.assertRaisesRegex(ValueError, "目标实验"):
            update_state(state_for_paper(), {"action": "evidence", "parameters": [parameter]})

    def test_budgeted_interactions_and_frozen_paired_report(self):
        parameters = [disputed_parameter("reduction", "mean", "sum"),
                      disputed_parameter("batch", 16, 32)]
        state = update_state(state_for_paper(), {"action": "evidence", "parameters": parameters})
        state = update_state(state, {"action": "adapter", "source": ADAPTER})
        for parameter in parameters:
            state = update_state(state, {
                "action": "decide", "id": parameter["id"], "value": parameter["candidates"][0]["value"],
                "reason": "Compare both supported interpretations", "vary": True,
            })
        request = plan_request(interactions=[["reduction", "batch"]])
        with self.assertRaisesRegex(ValueError, "16 次"):
            update_state(state, {**request, "maxRuns": 15})
        state = update_state(state, request)
        plan = state["plan"]
        self.assertEqual([row["varying"] for row in plan["cases"]],
                         [[], ["reduction"], ["batch"], ["reduction", "batch"]])
        self.assertEqual({(row["seed"], row["split"]) for row in plan["trials"]},
                         {(4, "official"), (7, "official")})
        self.assertEqual(plan["plannedRuns"], 16)
        rows = synthetic_rows(state, {"anchor": 0.8, "case-1": 0.85, "case-2": 0.81, "case-3": 0.72})
        freeze = {"action": "freeze", "binding": {"adapterSha256": state["adapter"]["sha256"]}}
        with self.assertRaisesRegex(ValueError, "正式评估"):
            record_results(state, "formal", rows)
        with self.assertRaisesRegex(ValueError, "验证"):
            update_state(state, freeze)
        state = record_results(state, "validation", rows)
        with self.assertRaisesRegex(ValueError, "裁决"):
            update_state(state, freeze)
        state = update_state(state, {**freeze, "reviewReason": "Report all variants and the reversal"})
        state = record_results(state, "formal", rows)
        report = state["report"]
        self.assertEqual(report["status"], "complete")
        self.assertEqual(report["numericAgreement"], "within_tolerance")
        self.assertEqual(report["conclusion"], "sensitive")
        self.assertTrue(report["directionFlip"])
        self.assertAlmostEqual(report["cases"][0]["meanDelta"], 0.05)
        self.assertEqual(report["evidenceScope"], "independent_implementation")
        with self.assertRaisesRegex(ValueError, "只能补齐"):
            record_results(state, "formal", [])
        replanned = update_state(state, {**request, "seeds": [4]})
        self.assertEqual(make_report(replanned)["evaluationUse"], "previously_used")

    def test_protocol_choice_is_fixed_per_reproduction(self):
        parameter = disputed_parameter("unit", "device", "record", impact="protocol")
        state = update_state(state_for_paper(), {"action": "evidence", "parameters": [parameter]})
        decision = {"action": "decide", "id": "unit", "value": "device", "reason": "Unseen device validation"}
        with self.assertRaisesRegex(ValueError, "同一协议"):
            update_state(state, {**decision, "vary": True})
        state = update_state(update_state(state, decision), plan_request())
        self.assertEqual(state["plan"]["cases"][0]["config"], {"unit": "device"})


if __name__ == "__main__":
    unittest.main()
