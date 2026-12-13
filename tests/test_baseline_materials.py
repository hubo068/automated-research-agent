import hashlib
import json
from threading import Event
from time import monotonic
import unittest
from unittest.mock import patch

import baseline_materials


TITLE = "Reliable Retrieval from Observed Sequences"
ARTICLE = "https://proceedings.mlr.press/v123/authors26a.html"
PDF = "https://proceedings.mlr.press/v123/authors26a/authors26a.pdf"
SUPPLEMENT = "https://proceedings.mlr.press/v123/authors26a/supp.pdf"
REPO = "https://github.com/team/retrieval"
COMMIT = "a" * 40
TREE = "b" * 40
API = "https://api.github.com/repos/team/retrieval"
RAW = f"https://raw.githubusercontent.com/team/retrieval/{COMMIT}"
SOURCE = b"def retrieve(history):\n    return history[-1]\n"
README = f"# {TITLE}\n\nOfficial implementation of the published method.".encode()


def git_file(path, contents):
    header = f"blob {len(contents)}\0".encode()
    return {"path": path, "mode": "100644", "type": "blob", "size": len(contents),
            "sha": hashlib.sha1(header + contents).hexdigest()}


def publication(extra_links=""):
    return (f'<meta name="citation_title" content="{TITLE}">'
            '<meta name="citation_pdf_url" content="authors26a/authors26a.pdf">'
            '<a href="authors26a/supp.pdf">[supp]</a>'
            f"{extra_links}").encode()


def extracted(data, _deadline):
    if data.endswith(b"supplement"):
        return {"pages": [{"page": 2, "text": "Appendix A\nUse threshold alpha=0.58 in the published evaluation."}],
                "pageCount": 2}
    return {"pages": [{"page": 4, "text": "3. Method\nRetrieve the last item in the observed video sequence."},
                      {"page": 7, "text": "7. References\nOther work's code is available at https://github.com/other/work"}],
            "pageCount": 7}


class MaterialDiscoveryTests(unittest.TestCase):
    def collect(self, landing, **overrides):
        payload = {
            ARTICLE: landing,
            PDF: b"%PDF-1.4 paper",
            SUPPLEMENT: b"%PDF-1.4 supplement",
            API: {"default_branch": "main"},
            f"{API}/commits/main": {"sha": COMMIT, "commit": {"tree": {"sha": TREE}}},
            f"{API}/git/trees/{TREE}?recursive=1": {
                "tree": [git_file("README.md", README), git_file("method.py", SOURCE)],
            },
            f"{RAW}/README.md": README,
            f"{RAW}/method.py": SOURCE,
        }
        payload.update(overrides)
        requested = []

        def read(url, *, max_bytes, allow_query, **_kwargs):
            requested.append(url)
            self.assertEqual(allow_query, "?" in url)
            if url.startswith("https://api.github.com/search/repositories?"):
                return json.dumps({"items": [{"full_name": "team/retrieval", "html_url": REPO}]}).encode()
            value = payload[url]
            if isinstance(value, list):
                value = value.pop(0)
            if isinstance(value, Exception):
                raise value
            if not isinstance(value, bytes):
                value = json.dumps(value).encode()
            self.assertLessEqual(len(value), max_bytes)
            return value

        with patch("baseline_materials._extract_pdf", side_effect=extracted):
            result = baseline_materials.collect_baseline_materials(
                {"title": TITLE, "url": ARTICLE}, {}, stop=Event(), deadline=monotonic() + 20, read=read,
            )
        return result, requested

    def test_reads_main_and_supplement_and_verifies_author_linked_git_blobs(self):
        result, requested = self.collect(publication(f'<a href="{REPO}">Code</a>'))
        self.assertEqual([(document["kind"], document["source"]) for document in result["documents"]],
                         [("paper", PDF), ("supplement", SUPPLEMENT)])
        self.assertEqual(result["documents"][0]["pages"][0]["page"], 4)
        self.assertIn("alpha=0.58", result["documents"][1]["pages"][0]["text"])
        self.assertEqual([(repo["repoId"], repo["revision"]) for repo in result["repositories"]],
                         [("team/retrieval", COMMIT)])
        self.assertEqual(result["code"][1]["content"], SOURCE.decode())
        self.assertNotIn("https://api.github.com/repos/other/work", requested)

    def test_homonym_from_github_search_or_citation_does_not_prove_authorship(self):
        result, requested = self.collect(publication(f'<a href="{REPO}">External baseline paper</a>'))
        self.assertTrue(any("/search/repositories?" in url for url in requested))
        self.assertNotIn(API, requested)
        self.assertEqual(result["repositories"], [])
        self.assertEqual(result["code"], [])

    def test_title_mismatch_cannot_authorize_a_linked_repository(self):
        html = publication(f'<a href="{REPO}">Code</a>').replace(TITLE.encode(), b"Unrelated video benchmark")
        result, requested = self.collect(html)
        self.assertNotIn(API, requested)
        self.assertEqual(result["documents"], [])

    def test_generic_github_link_requires_the_repository_to_identify_the_method(self):
        readme = b"# Source for the publication website"
        result, _ = self.collect(publication(f'<footer><a href="{REPO}">GitHub</a></footer>'), **{
            f"{API}/git/trees/{TREE}?recursive=1": {
                "tree": [git_file("README.md", readme), git_file("method.py", SOURCE)],
            },
            f"{RAW}/README.md": readme,
        })
        self.assertEqual(result["repositories"], [])
        self.assertEqual(result["code"], [])

    def test_retryable_main_document_transfer_keeps_the_supplement(self):
        interrupted = baseline_materials.DatasetTransferError("来源传输中断", retryable=True)
        result, requested = self.collect(publication(), **{PDF: [interrupted, b"%PDF-1.4 paper"]})
        self.assertEqual(requested.count(PDF), 2)
        self.assertEqual([document["kind"] for document in result["documents"]], ["paper", "supplement"])

    def test_modified_source_blob_does_not_become_verified_evidence(self):
        result, _ = self.collect(publication(f'<a href="{REPO}">GitHub</a>'),
                                 **{f"{RAW}/method.py": SOURCE.replace(b"-1", b"-2")})
        self.assertEqual(result["repositories"], [])
        self.assertEqual(result["code"], [])
        self.assertTrue(any("校验未通过" in item for item in result["warnings"]))

    def test_matches_repository_on_a_paper_linked_project_page(self):
        project = "https://team.github.io/retrieval/"
        result, requested = self.collect(publication(f'<a href="{project}">Project Page</a>'), **{
            project: f'<title>{TITLE}</title><a href="{REPO}">Code</a>'.encode(),
        })
        self.assertIn(project, requested)
        self.assertEqual(result["repositories"][0]["revision"], COMMIT)

    def test_selects_method_and_evaluation_pages_across_long_documents(self):
        pages = [{"page": page, "text": "x" * 8000} for page in range(1, 12)]
        pages[4]["text"] = "Implementation of the method and architecture\n" + "x" * 7000
        pages[8]["text"] = "Evaluation metrics and hyperparameters\n" + "x" * 7000
        selected = baseline_materials._select_pages("paper", pages)
        self.assertTrue({1, 5, 9}.issubset({page["page"] for page in selected}))
        self.assertLessEqual(sum(len(page["text"]) for page in selected), baseline_materials.MAX_DOCUMENT_CHARS["paper"])


if __name__ == "__main__":
    unittest.main()
