"""Offline DeltaEvent migration, code contract and child-process workflow tests."""
import contextlib
import copy
import io
import json
import os
from pathlib import Path
from types import SimpleNamespace
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

import experiment_dependencies as dep
import experiment_plan
import experiment_protocol
import guided_research as agent
import guided_runner
import research_steps as steps
import resource_discovery
import server
try:
    from .test_experiment_workflow import workflow_filesystem
    from .test_guided_dataset_preparation import FakeSFTP
except ImportError:
    from test_experiment_workflow import workflow_filesystem
    from test_guided_dataset_preparation import FakeSFTP


GOAL = "按提问时间冻结清单，从视频生成带时间戳的事件描述并动态维护全局事实和历史索引"
REPO = "Qwen/Qwen2-VL-7B-Instruct"
INPUTS = [{"name": "ovo_bench_new.json", "source": "/assets/ovo_bench_new.json"}]
INSPECTED = [dict(name=INPUTS[0]["name"], status="complete", kind="file", format="json")]
BOUND = [dict(id=name, label=name, kind=kind, revision="a" * 40, repoId=repo, entry="",
              source="https://huggingface.co/" + repo)
         for name, kind, repo in [("videos", "video", "JoeLeelyf/OVO-Bench"),
                                  ("deltaevent_vlm", "model", REPO),
                                  ("score", "scorer", "JoeLeelyf/OVO-Bench")]]
FREEZE = dict(alias="ovo_frozen_manifest", delivery="derive", kind="data", stage="freeze", manifest=True,
              inputs=["ovo_bench_new.json", "videos"], evidence=GOAL, method="核对视频清单并冻结问题时间")
EVENTS = dict(alias="events", delivery="derive", kind="events", stage="run", needsMedia=True,
              inputs=["ovo_frozen_manifest", "deltaevent_vlm"], evidence=GOAL, method="按边界读取画面并生成事件描述")
STATE = dict(alias="delta_state", kind="data", delivery="state", stage="run", inputs=["events"],
             method="按方法维护版本化事实表与消融状态", evidence=GOAL)
ROWS = [STATE, EVENTS, FREEZE]

# Reproduce the five blocked steps from a v2 task. Methods are representative
# because the previous build only persisted evidence and the rejected aliases.
SPLIT = "按视频标识排序后使用固定随机种子打乱，前20%视频作为开发集，剩余视频作为留出集，同一视频的全部问题归入同一集合"
UPDATE = "每个已闭合事件更新一次，查询时对未闭合事件执行临时增量更新"
REPORT = "建议按视频进行配对重采样并报告不确定性。"
DELTA_GOAL = "。".join([GOAL, SPLIT, UPDATE, REPORT])
DELTA_BOUND = [dict(BOUND[0], id="ovo_source_videos"), dict(BOUND[2], id="ovo_official_scorer")]
DELTA_MODEL = {"deltaevent_vlm": dict(repoId=REPO, revision="eed13092ef92e448dd6875b2a00151bd3f7db0ac")}
DELTA_ROWS = [
    dict(FREEZE, label="OVO-Bench双子集统一冻结样本及视频划分主清单", evidence=SPLIT,
         method="按完整视频划分，真值字段仅供评分使用", inputs=["ovo_bench_new.json", "ovo_source_videos"]),
    dict(EVENTS, label="共享因果事件边界与带时间戳的视觉事件描述",
         inputs=["ovo_frozen_manifest", "ovo_source_videos", "deltaevent_vlm"]),
    dict(STATE, alias="deltaevent_state_memory", label="DeltaEvent版本化事实表、全局描述、历史索引及隔离消融状态",
         evidence=UPDATE, method="各组独立维护全局描述，严禁访问真值或未来帧"),
    dict(alias="predictions", kind="data", delivery="derive", stage="run", evidence=GOAL,
         label="候选与消融逐题因果预测及运行开销记录", method="基于事件记忆及问题生成逐题预测与耗时记录",
         inputs=["ovo_frozen_manifest", "deltaevent_state_memory", "deltaevent_vlm"]),
    dict(alias="report_metrics", kind="data", delivery="derive", stage="report", evidence=REPORT,
         label="OVO-Bench官方双子集评分、消融配对统计与运行开销报告", method="依据冻结样本和官方真值对预测评分并进行配对统计",
         inputs=["predictions", "ovo_official_scorer", "ovo_bench_new.json"]),
]


def delta_fixture():
    nodes, external = [], {}
    _, missing = resource_discovery.resolve_requirements(
        {"requirements": DELTA_ROWS}, [], INPUTS, cited_material=DELTA_GOAL, inspection=INSPECTED,
        pinned=DELTA_BOUND, model_aliases=DELTA_MODEL, derived=nodes, external=external)
    assert not missing, missing
    graph = dep.make_plan(nodes, external, {}, dict(requirements=DELTA_ROWS))
    plan = experiment_plan.validate_execution_plan(dep.execution_plan(graph, None), INPUTS)
    return dict(dependencyPlan=graph, executionPlan=plan, derivedArtifacts=[n for n in nodes if n["delivery"] == "derive"])


def resolve(rows, pins=BOUND):
    nodes, external = [], {}
    _, missing = resource_discovery.resolve_requirements(
        {"requirements": rows}, [], INPUTS, cited_material=GOAL, inspection=INSPECTED,
        pinned=pins, derived=nodes, external=external)
    return nodes, missing, external


def fixture():
    nodes, missing, external = resolve(ROWS)
    assert not missing, missing
    graph = dep.make_plan(nodes, external, {}, dict(requirements=ROWS))
    plan = experiment_plan.validate_execution_plan(dep.execution_plan(graph, None), INPUTS)
    return dict(dependencyPlan=graph, executionPlan=plan, derivedArtifacts=nodes[:2])


# A small substitute for the expensive video model. Real files, callbacks, subprocess and stage interfaces.
ENTRY = r'''
import argparse, os, json, hashlib
from pathlib import Path
import research_steps as steps
p = argparse.ArgumentParser()
p.add_argument("--data-dir", type=Path, required=True)
p.add_argument("--output-dir", type=Path, required=True)
p.add_argument("stage", choices=["freeze", "run", "report"])
p.add_argument("--manifest-hash")
a = p.parse_args()
manifest = a.output_dir / "derived" / "ovo_frozen_manifest.jsonl"
if a.stage == "freeze":
    rows = json.loads((a.data_dir / "ovo_bench_new.json").read_text())
    rows = list(steps.sample(rows, lambda r:r["video"]))
    steps.produce("ovo_frozen_manifest", lambda: rows)
else:
    assert hashlib.sha256(manifest.read_bytes()).hexdigest() == a.manifest_hash
    if a.stage == "run":
        model = json.loads(os.environ["RESEARCH_MODEL_PATHS"])["deltaevent_vlm"]
        def describe():
            for row in steps.read("ovo_frozen_manifest"):
                i = row["id"]
                image = steps.attachment("events", str(i)+".png", bytes([i]))
                yield dict(id=i, image=image, video=row["video"])
        steps.produce("events", describe)
        if os.getenv("FAIL_AFTER_EVENTS") and len(manifest.read_text().splitlines()) > 10:
            raise RuntimeError("interrupted before indexing")
        memory = steps.state("delta_state", dict)
        for event in steps.read("events"):
            i=event["id"]
            memory[i] = (a.output_dir/event["image"]).read_bytes()[0]
        assert not steps.state("delta_state",dict)
        (a.output_dir / "result").write_text(str(len(memory)))
    else:
        n=int((a.output_dir/"result").read_text())
        print('METRIC '+json.dumps(dict(name="processed",value=n)))
        if os.getenv("FAIL_PILOT"):
            raise RuntimeError("fixture failure")
'''


class PlannerTests(unittest.TestCase):
    def test_five_blockers_after_upgrade_and_frozen_protocol(self):
        with tempfile.TemporaryDirectory() as temp, contextlib.ExitStack() as stack:
            ws = server.Workspace(Path(temp), seed_demo=False)
            stack.callback(ws.close)
            task = server.new_task(dict(title="DeltaEvent", goal=DELTA_GOAL, mode="ssh", guided=True))
            ws.tasks[task["id"]] = task
            task.update(status="decision", attempt=2, decision={"options": [{"id": "revise"}]})
            protocol = dict(status="frozen", hash="a"*64, parameters={"split":SPLIT}, models=DELTA_MODEL)
            direction = dict(id="1", title="DeltaEvent", experiment=DELTA_GOAL, dataReadiness={"derive":GOAL})
            g = task["guided"] = dict(workflowVersion=1, stage="data_error", selectedDirectionId="1", directions=[direction],
                                      papers=[], analyses=[], notes="", datasets=INPUTS, datasetInspection=INSPECTED,
                                      experimentProtocol=copy.deepcopy(protocol))

            def replan():
                return ws._resolve_guided_resources(task["id"], copy.deepcopy(task), {}, threading.Event(),
                                                    time.monotonic() + 60)

            with patch.object(server, "discover_catalog", return_value=([], [], [])), \
                    patch.object(agent, "_ask", return_value={"requirements": []}):
                replan()
            old = [dict(alias=r["alias"], label=r["label"], kind=r["kind"], evidence=r["evidence"],
                        status="需核对派生方法、输入别名及数据边界" if i in (0,2,4) else "等待补全上游输入或生成步骤",
                        dependencyIssue="plan" if i in (0,2,4) else "unresolved")
                   for i in [0,2,4,1,3] for r in [DELTA_ROWS[i]]]
            g["missingResources"] = old
            g["resourcePlan"].update(manifest=copy.deepcopy(DELTA_BOUND), missing=old)
            g["dependencyPlan"] = dict(version=2, nodes=[], external=delta_fixture()["dependencyPlan"]["external"],
                                       pilot={"samples":10, "groups":3})
            rows = copy.deepcopy(DELTA_ROWS)
            rows[0]["inputs"].append("protocol['split']")
            with patch.object(server, "discover_catalog", side_effect=AssertionError("unexpected discovery")), \
                    patch.object(agent, "_ask", return_value=dict(requirements=rows)) as llm:
                self.assertEqual(replan(), (DELTA_BOUND, []))
                self.assertEqual(len(llm.call_args.args[3]["dependencyContext"]["previousMissing"]), 5)
            nodes = g["dependencyPlan"]["nodes"]
            self.assertEqual([n["alias"] for n in nodes], [n["alias"] for n in DELTA_ROWS])
            self.assertEqual(nodes[0]["protocolKeys"], ["split"])
            self.assertTrue(nodes[3]["usesState"])
            self.assertIn("events", nodes[3]["inputs"])
            self.assertEqual(g["executionPlan"]["mode"], "staged")
            self.assertEqual(g["experimentProtocol"], protocol)
            self.assertFalse(g["missingResources"])
            self.assertEqual(len(g["derivedArtifacts"]), 4)

    def test_scientific_boundaries_and_error_fields(self):
        for row, field in [(dict(FREEZE, method="使用模型预测作为真值"), "method"),
                           (dict(FREEZE, inputs=["../secret"]), "inputs"),
                           (dict(FREEZE, stage="run"), "stage"),
                           (dict(FREEZE, evidence="missing"), "evidence")]:
            nodes, missing, _ = resolve([row])
            self.assertFalse(nodes)
            self.assertEqual(missing[0]["field"], field)
        report = dict(DELTA_ROWS[-1], inputs=["delta_state"], evidence=GOAL)
        self.assertIn("跨进程", resolve([*ROWS, report])[1][0]["status"])
        protected = dict(report, inputs=["score"], method="自行生成真值并进行评分")
        self.assertEqual(resolve([protected])[1][0]["field"], "method")
        self.assertEqual(resolve([dict(protected, kind="labels")])[1][0]["decision"], "annotation")

    def test_multilevel_and_stages(self):
        graph = fixture()
        nodes = graph["dependencyPlan"]["nodes"]
        self.assertEqual([n["level"] for n in nodes], [1, 2, 3])
        self.assertEqual(nodes[1]["inputs"], ["ovo_frozen_manifest", "deltaevent_vlm", "videos"])
        self.assertEqual(nodes[1]["models"], ["deltaevent_vlm"])
        self.assertEqual(nodes[2]["output"], "")
        self.assertEqual(graph["executionPlan"]["manifestPath"], "derived/ovo_frozen_manifest.jsonl")
        with self.assertRaises(ValueError):
            dep.execution_plan(graph["dependencyPlan"], {"mode": "single"})

    def test_cycles_stage_inversion_missing_and_independent_truth(self):
        for rows, issue in [
            ([dict(FREEZE, inputs=["events"]), EVENTS], "cycle"),
            ([dict(FREEZE, inputs=["delta_state"]), dict(STATE, inputs=[])], "plan"),
            ([dict(EVENTS, inputs=["unknown_vlm"])], "unresolved"),
            ([STATE, EVENTS], "upstream"),
            ([dict(FREEZE, alias="videos")], "plan"),
        ]:
            with self.subTest(issue=issue):
                self.assertIn(issue, [m.get("dependencyIssue") for m in resolve(rows)[1]])
        rows = [STATE, EVENTS, dict(FREEZE, inputs=["ovo_bench_new.json"])]
        self.assertIn("media", [m.get("dependencyIssue") for m in resolve(rows, BOUND[1:])[1]])
        for label in [dict(EVENTS, kind="labels"), dict(EVENTS, label="独立人工标注")]:
            nodes, missing, _ = resolve([label])
            self.assertFalse(nodes)
            self.assertEqual(missing[0]["decision"], "annotation")

    def test_legacy_missing_producer_recovered_and_code_checked(self):
        with tempfile.TemporaryDirectory() as temp, contextlib.ExitStack() as stack:
            ws = server.Workspace(Path(temp), seed_demo=False)
            stack.callback(ws.close)
            task = server.new_task(dict(title="DeltaEvent", goal=GOAL, mode="ssh", guided=True))
            ws.tasks[task["id"]] = task
            direction = dict(id="1", title="DeltaEvent", experiment=GOAL, dataReadiness={"derive": GOAL})
            g = task["guided"] = dict(datasets=INPUTS, directions=[direction], selectedDirectionId="1",
                                      notes="", papers=[], analyses=[], datasetInspection=INSPECTED, stage="data_error")
            task.update(status="decision", decision={"options": [{"id": "revise"}]})

            def plan():
                return ws._resolve_guided_resources(task["id"], copy.deepcopy(task), {}, threading.Event(),
                                                    time.monotonic() + 60)

            with patch.object(server, "discover_catalog", return_value=([], [], [])), \
                    patch.object(agent, "_ask", return_value={"requirements": []}):
                plan()
            old = [dict(kind=r["kind"], alias=r["alias"], status="需核对派生方法、输入别名及数据边界", label=r["alias"])
                   for r in ROWS[:2]]
            g["missingResources"] = old
            g["resourcePlan"].update(manifest=copy.deepcopy(BOUND), missing=old)
            g["modelAssets"] = [dict(repoId=REPO, aliases=["deltaevent_vlm"], revision="a"*40, status="ready")]
            self.assertIn("空对象", ws._research_chat_actions(task)["prepare_resources"]["parameters"])
            self.assertEqual(ws._research_chat_parameters(task, "prepare_resources", {}, {}), {})
            with patch.object(server, "discover_catalog", side_effect=AssertionError("unexpected download")), \
                    patch.object(agent, "_ask", side_effect=[dict(requirements=ROWS[:2]), dict(requirements=ROWS)]) as llm:
                self.assertEqual(plan(), (BOUND, []))
                self.assertEqual(llm.call_count, 2)
                ctx = llm.call_args.args[3]["dependencyContext"]
                self.assertIn("ovo_frozen_manifest", str(ctx["unresolved"]))
                self.assertEqual(plan(), (BOUND, []))
                self.assertEqual(llm.call_count, 2)
            self.assertEqual(g["dependencyPlan"], fixture()["dependencyPlan"])
            self.assertNotIn("design", g)
            ws._events(task["id"], {"kind":"dependency", "alias":"@pilot", "status":"passed", "count":10})
            self.assertEqual(g["dependencyProgress"]["@pilot"]["status"], "passed")
            good = dict(path="experiment.py", content=ENTRY)
            bad = dict(good, content=ENTRY.replace('steps.state("delta_state",', 'not_a_step("delta_state",'))
            manifest = dict(summary="DeltaEvent", requirements=[], files=[dict(path="experiment.py", role="entry",
                                                                             contract="freeze run report")])
            with patch.object(agent, "_ask", side_effect=[manifest, bad, good]) as model:
                design = agent.generate_experiment(task, {}, direction, GOAL, {})
                self.assertEqual(model.call_count, 3)
                self.assertIn("delta_state", model.call_args.args[3]["mismatch"])
                self.assertIn("dependencyPlan", model.call_args.args[3])
                self.assertEqual(design["files"][0]["content"].strip(), ENTRY.strip())

    def test_repair_cannot_introduce_external_sources(self):
        def check(plan):
            nodes, missing, ext = resolve(plan["requirements"])
            return [], missing, nodes, ext
        completed = dep.plan_with_repair({"requirements": ROWS[:2]}, check, lambda *_: {"requirements": [FREEZE]})
        self.assertEqual(completed[1], [])
        for proposal in [[dict(FREEZE, delivery="external"), EVENTS, STATE], [STATE], [STATE, dict(EVENTS, inputs=["videos"]), FREEZE]]:
            result = dep.plan_with_repair({"requirements": ROWS[:2]}, check, lambda *_: {"requirements": proposal})
            self.assertTrue(result[1])

    def test_static_contract_and_missing_model(self):
        g = fixture()
        def design(source):
            return {"files": [{"path": "experiment.py", "content": source}]}
        experiment_protocol.check_code(g, design(ENTRY))
        for invalid in [ENTRY.replace("steps.sample", "tuple"), ENTRY.replace("steps.produce", "fake"),
                        ENTRY + '\nbad = dict()\nstop = {"role":"data","alias":"events"}',
                        ENTRY.replace("deltaevent_vlm","other"), ENTRY.replace("--manifest-hash","--other")]:
            with self.assertRaises(ValueError):
                experiment_protocol.check_code(g, design(invalid))
        with self.assertRaisesRegex(ValueError, "deltaevent_vlm"):
            experiment_protocol.verify_run({"guided": g}, design(ENTRY), {})
        experiment_protocol.verify_run({"guided": g}, design(ENTRY), {"preparedModels":{"deltaevent_vlm":"/model"}})


@contextlib.contextmanager
def runtime_directory():
    # The deployed cache has Linux paths. Windows runners can have very long TEMP roots.
    base = tempfile.gettempdir()
    if os.name == "nt" and not base.startswith("\\\\?\\"):
        base = "\\\\?\\" + os.path.abspath(base)
    with tempfile.TemporaryDirectory(prefix="dep-", dir=base) as d:
        yield Path(d)


class RuntimeTests(unittest.TestCase):
    def test_deploy_helper_and_route_dynamic_blockers(self):
        with runtime_directory() as project:
            sftp = FakeSFTP(project)
            sftp.mkdir("/experiments")
            g = fixture()
            settings = dict(g, taskId="2"*32, attempt=0, remoteHost="test.invalid", remoteUser="test",
                            codeDir="/experiments", assetRoot="/assets", preparedModels={"deltaevent_vlm":"/model"})
            design = {"files": [dict(path="experiment.py", content=ENTRY)]}
            events = []
            def ssh(settings, emit, stop, until, operation, label, **kwargs):
                return operation(SimpleNamespace(open_sftp=lambda: sftp), emit, stop, until)

            def remote(client, command, emit, stop, until):
                path = next(sftp.path("/experiments").glob(f"r-*/attempt-{settings['attempt']}-*/.research-config.json"))
                self.assertTrue((path.parent / "src/research_steps.py").is_file())
                config = json.loads(path.read_text(encoding="utf8"))
                self.assertEqual(config["workflow"]["dependencyPlan"], g["dependencyPlan"])
                marker = config["workflow"]["eventMarker"]
                emit(dict(kind="log", message=marker + json.dumps(dict(dependency=dict(
                    alias="@pilot", status="failed", stage="run")))))
                emit(dict(kind="log", message="Experiment blocked: " + json.dumps(
                    dict(requirements=[dict(alias=alias, label=alias, role=role, detail="not available")], routes=[]))))
                return 69

            with patch.object(guided_runner, "_protected_ssh", ssh), patch.object(guided_runner, "_stream_ssh", remote):
                for alias, role in [("events","events"), ("external_labels","labels")]:
                    settings["attempt"] += 1
                    events.clear()
                    code = guided_runner.run_generated(settings, design, INPUTS, events.append, threading.Event(), 30,
                                                       execution_plan=g["executionPlan"], prepared_datasets=INPUTS,
                                                       environment={"pythonExecutable":"/usr/bin/python3"})
                    self.assertEqual(code, 1 if alias == "events" else 69)
                    self.assertEqual(any(e["kind"] == "execution_blocked" for e in events), role == "labels")
                    self.assertEqual(any("DependencyError" in e.get("message","") for e in events), role == "events")
                    self.assertTrue(any(e["kind"] == "dependency" for e in events))

    def test_pilot_and_formal_resume(self):
        g = delta_fixture()
        program = ENTRY[:ENTRY.index("        memory =")] + '''
        def predict():
            memories = {}
            for event in steps.read("events"):
                video = event["video"]
                if video not in memories:
                    memories[video] = steps.state("deltaevent_state_memory", dict)
                memory = memories[video]
                i = event["id"]
                memory[i] = (a.output_dir / event["image"]).read_bytes()[0]
                yield dict(id=i, prediction=memory[i])
        steps.produce("predictions", predict)
    else:
        n = sum(1 for item in steps.read("predictions"))
        steps.produce("report_metrics", lambda: [dict(processed=n)])
        (a.output_dir / "result").write_text(str(n))
''' + ENTRY[ENTRY.index("        print('METRIC "):]
        experiment_protocol.check_code(g, dict(files=[dict(path="experiment.py",content=program)]))
        plan = g["executionPlan"]
        with runtime_directory() as project:
            annotations = project / INPUTS[0]["name"]
            annotations.write_text(json.dumps([dict(id=i, video=i%5) for i in range(22)]))
            data = [dict(name=annotations.name, source=str(annotations))]
            workflow = dict(plan=plan, steps=experiment_plan.execution_commands(plan), resume=True,
                            dependencyPlan=g["dependencyPlan"], derivedArtifacts=g["derivedArtifacts"],
                            identity="fixture", commonIdentity="test", modelPaths=[], eventMarker="STEPS ")
            ns = dict(config=dict(workflow=workflow, datasets=data))
            exec(guided_runner._LAUNCHER_SETUP + guided_runner._DATASET_ERRORS + guided_runner._DATASET_MAPPING, ns)

            def execute(argv, cwd, *, consume=None, hold_fds=(), quiet=False):
                result = subprocess.run(argv, cwd=cwd, env=ns["environment"],
                                        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=10)
                for line in result.stdout.splitlines(keepends=True):
                    if consume:
                        consume(line)
                    if not quiet:
                        print(line.decode(), end="")
                if result.returncode and b"fixture failure" not in result.stdout and b"interrupted before" not in result.stdout:
                    self.fail(result.stdout.decode(errors="replace")[-1200:])
                result.check_returncode()

            def launch(attempt, **options):
                root = project / str(attempt)
                src = root / "src"
                src.mkdir(parents=True)
                entry = src / "experiment.py"
                entry.write_text(program)
                shutil.copyfile(steps.__file__, src / "research_steps.py")
                env = dict(os.environ, RESEARCH_MODEL_PATHS='{"deltaevent_vlm":"/fixture"}', **options)
                ns.update(root=root, source_dir=src, result_dir=root / "output", run=execute, environment=env,
                          prepare_dataset=lambda row, path: path.symlink_to(row["source"]))
                args = [sys.executable, "-B", str(entry)]
                if sys.flags.isolated:
                    args[2:2] = ["-c", "import os,sys,runpy; sys.argv.pop(0); "
                                 "sys.path.insert(0,os.path.dirname(sys.argv[0])); "
                                 "runpy.run_path(sys.argv[0],run_name='__main__')"]
                text = io.StringIO()
                with contextlib.redirect_stdout(text):
                    if "FAIL_PILOT" in options:
                        with self.assertRaisesRegex(ns["DependencyError"], "预实验 report"):
                            ns["pilot_workflow"](workflow, args)
                        self.assertFalse(ns["result_dir"].exists())
                        self.assertFalse((project / ".research-steps").exists())
                        self.assertNotIn("METRIC ", text.getvalue())
                        self.assertIn("fixture failure", text.getvalue())
                        return
                    ns["pilot_workflow"](workflow, args)
                    self.assertNotIn("METRIC ", text.getvalue())
                    self.assertIn('"count": 10', text.getvalue())
                    if "FAIL_AFTER_EVENTS" in options:
                        with self.assertRaises(subprocess.CalledProcessError):
                            ns["execute_workflow"](workflow, args)
                        return
                    ns["execute_workflow"](workflow, args)
                self.assertEqual((ns["result_dir"].resolve() / "result").read_text(), "22")
                self.assertEqual(text.getvalue().count("METRIC "), 1)
                return text.getvalue()
            with workflow_filesystem(ns):
                launch(1, FAIL_PILOT="1")
                launch(2, FAIL_AFTER_EVENTS="1")
                output = launch(3)
                self.assertIn('"step":"freeze","state":"reused"', output)
                self.assertIn('"alias": "events", "status": "reused"', output)
                self.assertIn('"alias": "deltaevent_state_memory", "status": "initialized"', output)
                self.assertIn('"alias": "predictions", "status": "built"', output)
                self.assertIn('"alias": "report_metrics", "status": "built"', output)
                self.assertFalse(list((project / ".research-steps").rglob("predictions.jsonl")))

    def test_corruption_attachment_integrity_and_restart(self):
        g=fixture()
        with runtime_directory() as root, patch.dict(os.environ):
            def invoke(index, resume=True, manifest="a"):
                output = root / str(index)
                output.mkdir()
                cfg = dict(output=str(output), nodes=g["dependencyPlan"]["nodes"], cache=str(root/"cache"),
                           stage="freeze", first="freeze", pilot=None, resume=resume)
                os.environ["RESEARCH_STEPS"] = json.dumps(cfg)
                with self.assertRaises(steps.DependencyError):
                    steps.produce("events", lambda: [])
                steps.produce("ovo_frozen_manifest", lambda: [dict(id=1)])
                os.environ["RESEARCH_STEPS"] = json.dumps(dict(cfg,stage="run",manifestHash=manifest))
                def builder():
                    with self.assertRaises(steps.DependencyError):
                        steps.attachment("events", "../outside", b"x")
                    yield dict(image=steps.attachment("events","image.png",b"rgb"))
                steps.produce("events", builder)
                self.assertEqual((output / next(steps.read("events"))["image"]).read_bytes(), b"rgb")
                return json.loads((output / ".step-receipts/events").read_text())["status"]
            self.assertEqual(invoke(1), "built")
            self.assertEqual(invoke(2), "reused")
            next((root/"cache").rglob("image.png")).write_bytes(b"broken")
            self.assertEqual(invoke(3), "built")
            self.assertEqual(invoke(4, resume=False), "built")
            self.assertEqual(invoke(5, manifest="b"), "built")
