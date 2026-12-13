import json
import unittest

from resource_requirements import RESOURCE_BLOCKER_LIMIT, parse_resource_blocker


class ResourceRequirementsTests(unittest.TestCase):
    def test_ovo_groups_keep_common_inputs_and_each_route_dependency(self):
        blocker = (
            "media [unbound]: need matching videos or a timestamped 1 fps frame bank with verified video IDs and time base; "
            "event descriptions [unbound]: need causal per-video events with completion times and frame references or a verified local descriptor; "
            "formal QA route [unbound]: need the protocol-matched StreamRAG implementation, shared local answer generator and scorer; "
            "retrieval proxy route [unbound]: need independent held-out state-change labels with entity, value and evidence intervals"
        )
        parsed = parse_resource_blocker("Experiment blocked: " + blocker)
        formal, retrieval = parsed["routes"]
        rows = parsed["requirements"]
        self.assertEqual([row["role"] for row in rows if not row["routeId"]], ["video", "events"])
        self.assertEqual([row["role"] for row in rows if row["routeId"] == formal["id"]],
                         ["baseline", "generator", "scorer"])
        self.assertEqual([row["role"] for row in rows if row["routeId"] == retrieval["id"]], ["labels"])
        self.assertIn("entity, value and evidence intervals", rows[-1]["detail"])
        self.assertNotIn("alias", rows[0])
        self.assertNotIn("stage", rows[0])
        self.assertEqual(parsed, parse_resource_blocker(blocker))

    def test_structured_rows_keep_unknowns_and_optional_bindings(self):
        document = {
            "requirements": [{"role": "data", "detail": "verified subdivision", "alias": "split.v2.json", "stage": "freeze"},
                             {"role": "custom-index", "detail": "the original search structure", "alias": "../invalid", "stage": "test"}],
            "routes": [{"label": "Route B", "requirements": [{"role": "code", "label": "Main solver", "detail": "stable implementation"},
                                                            {"role": "code", "label": "Reviewer", "detail": "validation implementation"}]}],
        }
        parsed = parse_resource_blocker("Experiment blocked: " + json.dumps(document))
        self.assertEqual([row["role"] for row in parsed["requirements"]], ["data", "unknown", "code", "code"])
        data, unknown, solver, reviewer = parsed["requirements"]
        self.assertEqual((data["alias"], data["stage"], data["routeId"]), ("split.v2.json", "freeze", ""))
        self.assertEqual(unknown["label"], "custom-index")
        self.assertNotIn("alias", unknown)
        self.assertNotIn("stage", unknown)
        self.assertEqual(solver["routeId"], parsed["routes"][0]["id"])
        self.assertEqual(solver["routeId"], reviewer["routeId"])
        self.assertNotEqual(solver["id"], reviewer["id"])

    def test_tags_and_indented_continuations_keep_unrecognized_roles_without_stray_fragments(self):
        blocker = (
            r"Experiment blocked\: signature index [unresolved]\: need released provenance" "\n"
            "  with the original identifier; untagged logging context; "
            "data [missing]: need source archive or a verified mirror; "
            "Route A [unbound]: need exact checkpoint and original custom artifact"
        )
        parsed = parse_resource_blocker(blocker)
        rows = parsed["requirements"]
        self.assertEqual([row["role"] for row in rows], ["unknown", "data", "model", "unknown"])
        self.assertEqual(rows[0]["label"], "signature index")
        self.assertEqual(rows[0]["detail"], "released provenance with the original identifier")
        self.assertEqual(rows[1]["detail"], "source archive or a verified mirror")
        self.assertFalse(rows[1]["routeId"])
        self.assertEqual(rows[2]["routeId"], parsed["routes"][0]["id"])
        self.assertEqual(rows[3]["routeId"], rows[2]["routeId"])
        self.assertEqual(rows[3]["detail"], "original custom artifact")

    def test_plain_legacy_text_is_left_to_existing_discovery_fallback(self):
        blocker = "Experiment blocked: No approved videos. No confirmed exact backbone checkpoint binding."
        self.assertEqual(parse_resource_blocker(blocker), {"requirements": [], "routes": []})

    def test_malformed_structured_payload_remains_an_opaque_blocker(self):
        blocker = '{"requirements": [{"role":"video", "detail": '
        parsed = parse_resource_blocker(blocker)
        self.assertEqual(len(parsed["requirements"]), 1)
        self.assertEqual(parsed["requirements"][0]["role"], "unknown")
        self.assertEqual(parsed["requirements"][0]["detail"], blocker.strip())
        self.assertFalse(parsed["routes"])

    def test_structured_payload_accepts_diagnostic_over_four_thousand_characters(self):
        detail = "x" * (RESOURCE_BLOCKER_LIMIT - 150)
        document = {"requirements": [{"role": "data", "label": "Source", "detail": detail}]}
        parsed = parse_resource_blocker(json.dumps(document))
        self.assertEqual(parsed["requirements"][0]["detail"], detail)
