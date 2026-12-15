"""Resource access, real PDF intake (optional), synthetic streaming and independent labels."""

import base64
import contextlib
import copy
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

import dataset_inspection
import guided_research as agent
import guided_runner
import resource_discovery as discovery
import server
from test_guided_dataset_preparation import FakeSFTP


OASIS = "https://github.com/Solus-sano/OASIS"
STREAM = "https://huggingface.co/datasets/Barry-12138/StreamBench_v0.3"
OVO = "https://huggingface.co/datasets/JoeLeelyf/OVO-Bench"
IDEA = (
    "增加全局事件描述器，动态维护最新的文字描述，同时保存关键帧图片，以便问答时检索。"
)
OUTPUT = dict(
    kind="events",
    alias="memory",
    label="动态事件记忆",
    delivery="derive",
    inputs=["frames"],
    method="按时间顺序更新描述并保存对应的关键帧索引",
    needsMedia=True,
    evidence="动态维护最新的文字描述",
)
INSPECTION = [
    dict(
        name="frames", kind="directory", status="complete", structure={"mediaFiles": 3}
    )
]
INPUT = dict(name="frames", source="/assets/frames")
TITLES = (
    "OASIS: On-Demand Hierarchical Event Memory for Streaming Video Reasoning",
    "StreamRAG: Enhancing Real-Time Video Understanding with Retrieval Augmentation",
)
QUOTES = (
    "key frames and abstract its content into a new event node",
    "reuses tokens from previous event captions",
)
# A controlled, local model response for the fixture. The samples encode actual
# pixels, labels are checked by the test and are never passed to the experiment.
ENTRY = """import argparse, json, shutil, struct, zlib
from pathlib import Path
parser = argparse.ArgumentParser()
parser.add_argument('--data-dir', type=Path)
parser.add_argument('--output-dir', type=Path)
args = parser.parse_args()
output = args.output_dir / "derived"
output.mkdir(exist_ok=True)
events = []
state = {}
def recall(at):
    return next(event for event in reversed(events) if event["timestamp"] <= at)
for file in sorted((args.data_dir / "frames").glob("*.png")):
    t = int(file.stem)
    frame = file.read_bytes()
    i = frame.index(b"IDAT")
    n = struct.unpack(">I", frame[i-4:i])[0]
    rgb = zlib.decompress(frame[i+4:i+4+n])[1:4]
    current = ("red", "green", "blue")[rgb.index(max(rgb))]
    if current != state.get("color"):
        shutil.copyfile(file, output / file.name)
        state["color"] = current
        events.append(dict(timestamp=t, description="Panel is " + current, keyframe=file.name, state=state.copy()))
    answer = recall(t)
    print(json.dumps([t, answer["state"]["color"], answer["keyframe"]]))
past = recall(2)
(output/"history.json").write_text(json.dumps(past))
with (output / "memory.jsonl").open("w", encoding="utf8") as stream:
    for event in events:
        print(json.dumps(event), file=stream)
"""


def frame(color):
    import struct
    import zlib

    def chunk(name, body):
        return (
            struct.pack(">I", len(body))
            + name
            + body
            + struct.pack(">I", zlib.crc32(name + body))
        )

    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">2I5B", 8, 8, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress((b"\0" + bytes(color) * 8) * 8))
        + chunk(b"IEND", b"")
    )


class ScopeTests(unittest.TestCase):
    def test_citations_do_not_open_repositories(self):
        suggestions = []
        with (
            patch.object(discovery, "_github") as git,
            patch.object(discovery, "_huggingface") as hf,
        ):
            result = discovery.discover_catalog(
                [INPUT],
                [("参考论文", OASIS + " " + STREAM), ("研究想法", STREAM)],
                threading.Event(),
                deadline=time.monotonic() + 20,
                suggestions=suggestions,
            )
            self.assertEqual(result, ([], [], []))
            self.assertEqual([s["source"] for s in suggestions], [STREAM])
            git.assert_not_called()
            hf.assert_not_called()

    def test_selected_repository_readme_is_not_blanket_consent(self):
        for fail in (True, False):
            pin = "f" * 40
            link = (
                f"https://raw.githubusercontent.com/JoeLeelyf/OVO-Bench/{pin}/README.md"
            )
            files = {"README.md": {"source": link, "size": 123}}
            suggestions = []
            readme = (
                OVO + " " + STREAM + " https://huggingface.co/datasets/Other/OVO-Bench"
            ).encode()
            with (
                patch.object(
                    discovery,
                    "_github",
                    side_effect=OSError() if fail else None,
                    return_value=(pin, files, link),
                ),
                patch.object(
                    discovery, "_huggingface", return_value=(pin, {}, OVO)
                ) as hf,
            ):
                discovery.discover_catalog(
                    [
                        dict(
                            name="questions",
                            source=link.replace("README.md", "qa.json"),
                        )
                    ],
                    [("参考论文", OVO)],
                    threading.Event(),
                    deadline=time.monotonic() + 20,
                    read=lambda *a, **k: readme,
                    suggestions=suggestions,
                )
                self.assertEqual(
                    [c.args[0][2] for c in hf.call_args_list], ["JoeLeelyf/OVO-Bench"]
                )
                self.assertEqual(
                    {r["repoId"] for r in suggestions},
                    {"Barry-12138/StreamBench_v0.3", "Other/OVO-Bench"},
                )

    def test_annotation_cannot_be_replaced_by_predictions(self):
        for kind in ("labels", "events", "data"):
            out = []
            _, missing = discovery.resolve_requirements(
                {"requirements": [dict(OUTPUT, kind=kind, label="独立固定人工标注")]},
                [],
                [INPUT],
                cited_material=IDEA,
                inspection=INSPECTION,
                derived=out,
            )
            self.assertEqual(missing[0]["decision"], "annotation")
            self.assertFalse(out)
        for delivery in ("existing", "derive"):
            _, missing = discovery.resolve_requirements(
                {
                    "requirements": [
                        dict(OUTPUT, kind="labels", alias="frames", delivery=delivery)
                    ]
                },
                [],
                [INPUT],
                cited_material=IDEA,
                inspection=INSPECTION,
                derived=[],
            )
            self.assertEqual(missing[0]["decision"], "annotation")

    def test_derived_outputs_require_real_inputs(self):
        for row, inspection in [
            (dict(OUTPUT, inputs=["unapproved"]), INSPECTION),
            (OUTPUT, []),
            (
                OUTPUT,
                [dict(name="frames", status="complete", kind="file", format="json")],
            ),
        ]:
            out = []
            _, missing = discovery.resolve_requirements(
                {"requirements": [row]},
                [],
                [INPUT],
                cited_material=IDEA,
                inspection=inspection,
                derived=out,
            )
            self.assertFalse(out)
            self.assertTrue(missing)

    def test_explicit_labels_cannot_bind_to_frames(self):
        intent = dict(
            id="audit",
            alias="frames",
            role="labels",
            label="独立标注",
            detail="需独立评测标签",
            routeId="",
        )
        row = dict(
            kind="labels", alias="frames", requirementId="audit", delivery="existing"
        )
        for rows in ([], [row]):
            _, missing = discovery.resolve_requirements(
                {"requirements": rows},
                [],
                [INPUT],
                cited_material=IDEA,
                required_rows=[intent],
                inspection=INSPECTION,
                derived=[],
            )
            self.assertEqual(missing[0]["decision"], "annotation")

    def test_restriction_on_labels_does_not_request_human_annotations(self):
        for restriction in (
            "禁止使用问答真值",
            "无需人工标注",
            "without using ground truth",
        ):
            evidence = "保存关键帧图片，" + restriction
            row = dict(
                OUTPUT,
                needsMedia=False,
                evidence=evidence,
                method="从画面动态更新全局事件描述，" + restriction,
            )
            out = []
            _, missing = discovery.resolve_requirements(
                {"requirements": [row]},
                [],
                [INPUT],
                cited_material=evidence,
                inspection=INSPECTION,
                derived=out,
            )
            self.assertFalse(missing)
            self.assertTrue(out[0]["needsMedia"])
            _, missing = discovery.resolve_requirements(
                {"requirements": [row]},
                [],
                [INPUT],
                cited_material=evidence,
                inspection=[
                    dict(name="frames", kind="file", status="complete", format="json")
                ],
                derived=[],
            )
            self.assertEqual(missing[0]["kind"], "video")
            self.assertNotIn("decision", missing[0])

    def test_unrelated_paper_does_not_create_a_requirement(self):
        result = discovery.resolve_requirements(
            {
                "requirements": [
                    dict(
                        kind="data",
                        alias="wrong",
                        evidence="Other paper needs StreamBench",
                    )
                ]
            },
            [],
            [INPUT],
            cited_material=IDEA,
        )
        self.assertEqual(result, ([], []))

    def test_legacy_scope_and_manual_label_recovery(self):
        with tempfile.TemporaryDirectory() as temp:
            ws = server.Workspace(Path(temp), seed_demo=False)
            try:
                t = server.new_task(
                    dict(title="Test", goal=IDEA, mode="ssh", guided=True)
                )
                ws.tasks[t["id"]] = t
                old = dict(
                    kind="labels",
                    label="首轮当前状态字段与历史状态恢复评测的独立固定人工标注",
                )
                g = t["guided"] = dict(
                    datasets=[INPUT],
                    notes="",
                    papers=[],
                    analyses=[],
                    directions=[
                        dict(id="1", title="状态恢复", experiment=old["label"])
                    ],
                    selectedDirectionId="1",
                    missingResources=[old],
                    datasetInspection=INSPECTION,
                    resourcePlan={"scope": "old", "manifest": [dict(id="wrong")]},
                )

                def resolve():
                    return ws._resolve_guided_resources(
                        t["id"],
                        copy.deepcopy(t),
                        {},
                        threading.Event(),
                        time.monotonic() + 10,
                    )

                proposal = dict(
                    requirements=[
                        dict(
                            old, alias="audit", evidence=old["label"], delivery="manual"
                        )
                    ]
                )
                with patch.object(agent, "_ask", return_value=proposal):
                    manifest, missing = resolve()
                    self.assertFalse(manifest)
                    self.assertEqual(missing[0]["decision"], "annotation")
                    self.assertEqual(missing[0]["alias"], "audit")
                    g["datasets"] = [
                        INPUT,
                        dict(name="audit", source="/assets/audit.json"),
                    ]
                    g["datasetInspection"] = [
                        *INSPECTION,
                        dict(name="audit", kind="file", status="complete"),
                    ]
                    self.assertEqual(resolve(), ([], []))
            finally:
                ws.close()

    def test_streaming_integration(self):
        with tempfile.TemporaryDirectory() as temp:
            result = run_scenario(Path(temp))
            self.assertEqual(
                result["answers"],
                [[1, "red", "1.png"], [2, "red", "1.png"], [3, "blue", "3.png"]],
            )


def run_scenario(root, paths=()):
    uploads = [
        dict(
            title=title,
            filename=path.name,
            contentBase64=base64.b64encode(path.read_bytes()).decode(),
        )
        for title, path in zip(TITLES, paths)
    ]
    if not paths:
        uploads = [
            dict(
                title=title,
                excerpt=quote
                + " in the streaming system. "
                + (OASIS if i == 0 else ""),
            )
            for i, (title, quote) in enumerate(zip(TITLES, QUOTES))
        ]
    paper_dir = root / "papers"
    papers = agent.prepare_papers(uploads, paper_dir)
    task = server.new_task(
        dict(
            title="Streaming QA",
            goal=IDEA,
            guided=True,
            mode="ssh",
            evaluationMode="open",
        )
    )
    g = task["guided"] = dict(
        papers=papers,
        notes=IDEA,
        workflowVersion=1,
        baselineReproduction={"status": "skipped"},
    )
    ws = server.Workspace(root / "workspace", seed_demo=False)
    ws.tasks[task["id"]] = task
    calls = []

    def response(task, settings, prompt, payload, **kwargs):
        if "evidenceType" in payload:
            i = TITLES.index(payload["paperTitle"])
            if QUOTES[i] not in " ".join(payload["text"].split()):
                raise AssertionError("PDF evidence not found")
            return dict(
                methods=[
                    dict(
                        value=("hierarchical event memory", "caption reuse")[i],
                        quote=QUOTES[i],
                    )
                ]
            )
        if "analyses" in payload:
            assert len(payload["analyses"]) == 2 and payload["project"]["goal"] == IDEA
            assert "annotationCost" in prompt
            return dict(
                directions=[
                    dict(
                        paperId=papers[0]["id"],
                        paperIds=[p["id"] for p in papers],
                        title=title,
                        paperTitle="Streaming QA " + title,
                        keywords=["memory"],
                        novelty=title,
                        experiment=IDEA,
                        feasibility="本地机制测试",
                        dataReadiness=dict(
                            availability="需已选画面",
                            derive="从序列生成事件索引",
                            annotationCost="仅做机制测试，无需新增标注",
                            fallback="另选正式问答评测需确认",
                        ),
                    )
                    for title in ("动态全局描述", "事件变化触发关键帧", "联合检索")
                ]
            )
        if "catalog" in payload:
            assert (
                payload["catalog"] == []
                and payload["datasetInspection"][0]["structure"]["mediaFiles"] == 3
            )
            assert "referenceAnalyses" not in payload and "delivery=derive" in prompt
            return dict(requirements=[OUTPUT])
        assert payload["derivedArtifacts"][0]["output"] == "derived/memory.jsonl"
        if "targetFile" in payload:
            return dict(path="experiment.py", content=ENTRY)
        return dict(
            summary="Streaming test",
            files=[
                dict(
                    path="experiment.py",
                    role="entry",
                    contract="Generate event records and save keyframes",
                )
            ],
            requirements=[],
        )

    try:
        sftp = FakeSFTP(root)
        sftp.mkdir("/assets")
        sftp.mkdir("/assets/frames")
        frames = sftp.path("/assets/frames")
        for i, rgb in enumerate(((255, 0, 0), (255, 0, 0), (0, 0, 255)), 1):
            (frames / f"{i}.png").write_bytes(frame(rgb))
        with (
            patch.object(agent, "_ask", side_effect=response),
            patch.object(
                discovery, "_github", side_effect=lambda ref, api: calls.append(ref[2])
            ),
            patch.object(
                discovery,
                "_huggingface",
                side_effect=lambda ref, fetch: calls.append(ref[2]),
            ),
        ):
            g["analyses"] = [
                agent.analyse_paper(
                    task, {}, paper, agent.collect_paper(paper, paper_dir)
                )
                for paper in papers
            ]
            assert all(
                QUOTES[i] in row["evidence"][0] for i, row in enumerate(g["analyses"])
            )
            assert OASIS in g["analyses"][0]["resourceLinks"]
            directions = agent.propose_directions(task, {}, g["analyses"], {})
            assert len(directions) == 3 and directions[0]["dataReadiness"]["derive"]
            inspection = dataset_inspection.inspect_prepared_datasets(
                sftp, [INPUT], stop=threading.Event(), deadline=time.monotonic() + 10
            )
            g.update(
                directions=directions,
                selectedDirectionId=directions[0]["id"],
                datasets=[INPUT],
                datasetInspection=inspection,
            )
            assert ws._resolve_guided_resources(
                task["id"],
                copy.deepcopy(task),
                {},
                threading.Event(),
                time.monotonic() + 10,
            ) == ([], [])
            assert not calls and g["derivedArtifacts"][0]["inputs"] == ["frames"]
            design = agent.generate_experiment(task, {}, directions[0], IDEA, {})
        entry = root / "experiment.py"
        entry.write_text(design["files"][0]["content"], encoding="utf8")
        output = root / "result"
        output.mkdir()
        actual = subprocess.check_output(
            [
                sys.executable,
                "-B",
                str(entry),
                "--data-dir",
                str(frames.parent),
                "--output-dir",
                str(output),
            ],
            cwd=root,
            timeout=10,
        )
        answers = [json.loads(line) for line in actual.splitlines()]
        assert answers == [
            [1, "red", "1.png"],
            [2, "red", "1.png"],
            [3, "blue", "3.png"],
        ]
        historical = json.loads((output / "derived" / "history.json").read_text())
        assert (
            historical["state"]["color"] == "red" and historical["keyframe"] == "1.png"
        )
        for _, _, name in answers:
            assert (output / "derived" / name).read_bytes() == (
                frames / name
            ).read_bytes()
        env = {}
        exec(guided_runner._LAUNCHER_SETUP, env)
        exec("class WorkflowSetupError(Exception): pass", env)
        with contextlib.redirect_stdout(io.StringIO()):
            env["check_derived_outputs"](output, g)
        recorded = output / "derived" / "memory.jsonl"
        backup = recorded.read_bytes()
        recorded.unlink()
        for bad in (None, b"", b"{}", b"good-looking but not json"):
            if bad is not None:
                recorded.write_bytes(bad)
            try:
                env["check_derived_outputs"](output, g)
                raise AssertionError("invalid derived output accepted")
            except env["WorkflowSetupError"]:
                pass
        recorded.write_bytes(backup)
        return {
            "papers": [row["sourceType"] for row in g["analyses"]],
            "directions": len(directions),
            "sourcesChecked": calls,
            "artifacts": g["derivedArtifacts"],
            "answers": answers,
            "historyAt2": historical,
        }
    finally:
        ws.close()
