"""Bounded public discovery and multi-source guided research suggestions."""

import json
import threading
import unittest
from unittest.mock import patch

import guided_research as guided


SEED = {"id": "seed", "title": "AirPLS baseline correction for Raman spectra", "url": "https://doi.org/10.5555/seed",
        "origin": "submitted"}
RELATED = {"id": "related", "title": "Baseline correction for Raman data", "url": "https://doi.org/10.5555/related",
           "origin": "discovered"}


def analysis(paper, *, source_type="doi_abstract"):
    return {"paperId": paper["id"], "title": paper["title"], "source": paper["url"], "sourceType": source_type,
            "origin": paper["origin"], "methods": ["Raman baseline correction"], "evidence": ["A verified quotation"]}


class RelatedLiteratureTests(unittest.TestCase):
    def test_provider_records_keep_provenance_deduplicate_seed_and_filter_unrelated(self):
        article = {"DOI": "10.5555/related", "type": "journal-article", "title": [RELATED["title"]],
                   "abstract": "<jats:p>These Raman spectra use baseline correction and an explicit comparator.</jats:p>",
                   "author": [{"given": "Mei", "family": "Lin"}], "published": {"date-parts": [[2024, 8, 1]]}}
        payload = {"message": {"items": [article, {**article, "DOI": "10.5555/seed", "title": [SEED["title"]]},
                                           {**article, "DOI": "10.5555/unrelated", "title": ["Tennis strategy"],
                                            "abstract": "Players use different serve speeds."}]}}
        duplicate = """<feed xmlns="http://www.w3.org/2005/Atom" xmlns:arxiv="http://arxiv.org/schemas/atom">
          <entry><id>http://arxiv.org/abs/2401.01234v2</id><title>Preprint of baseline correction for Raman data</title>
          <summary>Baseline correction on Raman spectra.</summary><arxiv:doi>10.5555/related</arxiv:doi></entry>
        </feed>"""

        def read(url, deadline, kind, *, stop=None):
            self.assertEqual(stop, cancellation)
            if "crossref" in url:
                return url, json.dumps(payload)
            if "ebi.ac.uk" in url:
                return url, '{"resultList":{"result":[]}}'
            return url, duplicate

        cancellation = threading.Event()
        with patch.object(guided, "_read_public", side_effect=read), patch.object(guided, "_ask") as ask:
            result = guided.discover_related_papers({"guided": {"papers": [SEED]}}, cancellation)
            ask.assert_not_called()
        self.assertEqual(len(result["papers"]), 1)
        found = result["papers"][0]
        self.assertNotEqual(found["id"], SEED["id"])
        self.assertEqual(found["origin"], "discovered")
        self.assertEqual(found["discovery"]["seedPaperIds"], [SEED["id"]])
        self.assertEqual(found["discovery"]["rank"], 1)
        self.assertEqual(set(found["discovery"]["providers"]), {"Crossref", "arXiv"})
        self.assertEqual(found["authors"], ["Mei Lin"])
        self.assertEqual(found["year"], 2024)
        self.assertIn("explicit comparator", found["abstract"])
        self.assertIn("Abstract:", guided.collect_paper(found, None)["text"])
        self.assertEqual(len(result["queries"]), 3)

    def test_global_top_five_ranks_topics_ahead_of_abstract_availability(self):
        second = {"id": "molecule", "title": "Graph neural networks for molecular geometry",
                  "url": "https://doi.org/10.5555/molecular-seed", "origin": "submitted"}

        def record(suffix, title, abstract=""):
            return {"DOI": f"10.5555/{suffix}", "type": "journal-article", "title": [title], "abstract": abstract}

        strongest = record("strong", "AirPLS baseline correction for Raman measurement spectra")
        secondary = record("secondary", "Graph neural networks for molecular geometry optimization")
        weaker = [record(f"weak-{i}", f"Baseline correction in optical instrument group {i}",
                         "Raman measurements use baseline correction in a distinct setup.") for i in range(7)]

        def read(url, deadline, kind, *, stop=None):
            if "crossref" in url:
                items = [secondary] if "molecular" in url else [*weaker, strongest,
                        record("seed", SEED["title"]), record("unrelated", "Tennis serves and their environmental context")]
                return url, json.dumps({"message": {"items": items}})
            if "ebi.ac.uk" in url:
                self.assertIn("neural", url)
                self.assertIn("baseline", url)
                return url, '{"resultList":{"result":[]}}'
            self.assertIn("baseline", url)
            self.assertIn("molecular", url)
            return url, '<feed xmlns="http://www.w3.org/2005/Atom"/>'

        task = {"guided": {"papers": [SEED, second]}}
        with patch.object(guided, "_read_public", side_effect=read):
            result = guided.discover_related_papers(task, threading.Event(), limit=10)
        papers = result["papers"]
        self.assertEqual(result["eligibleCount"], 9)
        self.assertEqual([row["discovery"]["rank"] for row in papers], [1, 2, 3, 4, 5])
        self.assertEqual({p["url"].rsplit("/", 1)[-1] for p in papers[:2]}, {"strong", "secondary"})
        self.assertEqual({seed for row in papers[:2] for seed in row["discovery"]["seedPaperIds"]}, {"seed", "molecule"})
        self.assertEqual([paper["abstract"] for paper in papers[:2]], ["", ""])

    def test_private_filename_and_excerpt_do_not_become_search_terms(self):
        paper = {**SEED, "url": "", "title": "Project code SecretFilename", "excerpt": "Unpublished private note"}
        task = {"guided": {"papers": [paper], "analyses": [analysis(paper)]}}
        with patch.object(guided, "_related_crossref", return_value=[]) as crossref, \
                patch.object(guided, "_related_arxiv", return_value=[]), \
                patch.object(guided, "_related_europe_pmc", return_value=[]):
            guided.discover_related_papers(task, threading.Event())
        self.assertEqual(crossref.call_args.args[0], "raman baseline correction")

    def test_matching_public_abstract_upgrades_metadata_only_discovery(self):
        paper = {**RELATED, "discoveredEvidence": {"type": "doi_metadata", "source": RELATED["url"], "text": "Title"}}
        public = {"type": "web_abstract", "title": RELATED["title"], "text": "A verified public abstract"}
        with patch.object(guided, "_html_abstract", return_value=public):
            self.assertEqual(guided.collect_paper(paper, None), public)
        with patch.object(guided, "_html_abstract", return_value={**public, "title": "A different work"}):
            self.assertEqual(guided.collect_paper(paper, None)["type"], "doi_metadata")

    def test_synthesis_admits_only_usable_sources_and_keeps_up_to_five_distinct_points(self):
        metadata = analysis({**RELATED, "id": "metadata"}, source_type="doi_metadata")
        task = {"guided": {"papers": [SEED, RELATED]}}
        base = {"paperId": "seed", "paperIds": ["seed", "related"], "keywords": ["Raman"],
                "novelty": "A testable comparison", "feasibility": "Use public data", "experiment": "Paired trials"}
        proposals = [{**base, "title": f"Research point {index}", "paperTitle": f"New experiment {index}"}
                     for index in range(6)]
        invalid = {**base, "title": "False reference", "paperTitle": "An omitted record", "paperIds": ["metadata", "unknown"]}
        with patch.object(guided, "_ask", return_value={"directions": [invalid, *proposals]}) as ask:
            points = guided.propose_directions(task, {}, [analysis(SEED), metadata, analysis(RELATED)], {})
        self.assertEqual(len(points), 5)
        self.assertEqual(set(row["paperId"] for row in ask.call_args.args[3]["analyses"]), {"seed", "related"})
        self.assertEqual(points[0]["referencePaperId"], "seed")
        self.assertEqual(points[0]["referencePaperIds"], ["seed", "related"])
        self.assertEqual([row["origin"] for row in points[0]["references"]], ["submitted", "discovered"])

    def test_resource_context_keeps_selected_paper_separate_from_primary_reference(self):
        state = {"analyses": [analysis(SEED), analysis(RELATED)], "papers": [SEED, RELATED],
                 "baselineSelection": {"mode": "reproduce", "paperId": "related"}}
        context = guided._reproduction_reference_context(state, {"referencePaperId": "seed", "referencePaperIds": ["seed", "related"]})
        self.assertEqual(context["referenceAnalysis"]["paperId"], "seed")
        self.assertEqual([row["paperId"] for row in context["referenceAnalyses"]], ["seed", "related"])
        self.assertEqual(context["selectedBaselinePaper"]["paperId"], "related")


if __name__ == "__main__":
    unittest.main()
