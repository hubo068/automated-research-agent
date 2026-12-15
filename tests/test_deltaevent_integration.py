"""Black-box HTTP and deployed-launcher regression for a blocked DeltaEvent workspace.

A loopback API fixture supplies repeatable planning and streamed code responses.
Only the external model, SSH machine and large assets are substituted. The installed
workflow consumes real files, computes the test metric and persists the task.
"""
import copy
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

import experiment_protocol as protocol
import guided_runner
import server
import test_guided_research_flow as flow
from dataset_inspection import inspect_prepared_datasets
from runner import _OutputLines
from test_experiment_dependencies import DELTA_ROWS, DELTA_GOAL, DELTA_BOUND, DELTA_MODEL, INPUTS, REPO

# CPU fixture: two observations per clip. The question at t=0 must not see t=1.
PROGRAM = r'''
import argparse, hashlib, json, os, random, runpy
from pathlib import Path
import research_steps as steps

p = argparse.ArgumentParser()
p.add_argument("stage", choices=["freeze","run","report"])
p.add_argument("--data-dir", type=Path, required=True)
p.add_argument("--output-dir", type=Path, required=True)
p.add_argument("--manifest-hash")
a = p.parse_args()
protocol = json.loads(os.environ["RESEARCH_PROTOCOL"])
annotations = json.loads((a.data_dir / "ovo_bench_new.json").read_text())
if a.stage == "freeze":
    ids = sorted(set(r["video"] for r in annotations))
    random.Random(protocol["seed"]).shuffle(ids)
    dev = set(ids[:round(len(ids)*protocol["split"])])
    rows = list(steps.sample(annotations, lambda r:r["video"]))
    def freeze():
        for row in rows:
            assert (a.data_dir / "ovo_source_videos" / row["video"]).is_file()
            yield dict(video=row["video"], t=row["t"], id=row["id"], dev=row["video"] in dev)
    steps.produce("ovo_frozen_manifest",freeze)
else:
    path = a.output_dir / "derived" / "ovo_frozen_manifest.jsonl"
    assert hashlib.sha256(path.read_bytes()).hexdigest() == a.manifest_hash
    if a.stage == "run":
        model = Path(json.loads(os.environ["RESEARCH_MODEL_PATHS"])["deltaevent_vlm"])
        threshold = json.loads((model/"config.json").read_text())["threshold"]
        def describe():
            for row in steps.read("ovo_frozen_manifest"):
                assert "answer" not in row
                frame = (a.data_dir/"ovo_source_videos"/row["video"]).read_bytes()[row["t"]]
                yield dict(row, bright=frame>threshold)
        steps.produce("events",describe)
        def predict():
            histories = {}
            for row in steps.read("events"):
                if row["video"] not in histories:
                    histories[row["video"]] = steps.state("deltaevent_state_memory",dict)
                facts = histories[row["video"]]
                facts[row["t"]] = row["bright"]
                if not row["dev"]:
                    yield dict(id=row["id"],prediction=facts[row["t"]])
        steps.produce("predictions",predict)
    else:
        answers = {r["id"]: r["answer"] for r in annotations}
        scorer = runpy.run_path(str(a.data_dir/"ovo_official_scorer"/"score.py"))["score"]
        def report():
            rows = list(steps.read("predictions"))
            yield dict(count=len(rows), score=scorer(rows,answers))
        path = steps.produce("report_metrics", report)
        value = json.loads(path.read_text())
        print("METRIC "+json.dumps(dict(name="score",value=value["score"])),flush=True)
        print("METRIC "+json.dumps(dict(name="held_out",value=value["count"])),flush=True)
'''

# Map OS features missing on Windows in an isolated subprocess. Do not change
# planning, argument resolution, phase control, output checks or event parsing.
LAUNCH = r'''
import os, sys, signal, types, subprocess, shutil, json, runpy
from pathlib import Path
src, tests = sys.argv[1:3]
path = Path(src)
if os.name == "nt":
    path = Path("\\\\?\\" + str(path.absolute()))
    sys.modules["fcntl"] = types.SimpleNamespace(LOCK_EX=1,LOCK_NB=2,flock=lambda *_:None)
    os.O_NOFOLLOW = 0
    os.killpg = lambda *a: None
    signal.SIGKILL, signal.SIGHUP, signal.SIGALRM, signal.ITIMER_REAL = 9, 1, 14, 0
    signal.setitimer = lambda *a: None
    signal.signal = lambda *a: None
    def link(self, target, target_is_directory=False):
        target = Path(target)
        if target.is_dir():
            shutil.copytree(target,self)
        else:
            shutil.copyfile(target,self)
    Path.symlink_to = link
    sys.path.insert(0, tests)
    from workflow_windows import replace_with_retry
    sys.path.pop(0)
    Path.replace = replace_with_retry
    original = subprocess.Popen
    def popen(args, **opts):
        opts.pop("pass_fds",None)
        opts.pop("start_new_session",None)
        if sys.flags.isolated:
            at = args.index("-u")+1
            args[at:at] = ["-c", "import sys,os,runpy;sys.argv.pop(0);sys.path.insert(0,os.path.dirname(sys.argv[0]));runpy.run_path(sys.argv[0],run_name='__main__')"]
        return original(args,**opts)
    subprocess.Popen = popen
scope = {"__name__":"__main__", "__file__":str(path)}
head,body = path.read_text(encoding="utf8").split("root = Path(__file__).resolve().parent",1)
exec(compile(head,str(path),"exec"),scope)
if os.name == "nt":
    def directory(path, *, create=True):
        if create:
            path.mkdir(exist_ok=True)
        assert path.is_dir() and not path.is_symlink()
        return path
    scope["private_directory"] = directory
    # The copy standing in for a directory symlink must be recognised on
    # later stages. Compare every fixture file, including relative paths.
    original_matches = scope["prepared_dataset_matches"]
    def snapshot(folder):
        return {f.relative_to(folder):f.read_bytes() for f in folder.rglob("*") if f.is_file()}
    def matches(destination, source):
        source = Path(source)
        if destination.is_dir() and source.is_dir():
            return snapshot(destination) == snapshot(source)
        return original_matches(destination,source)
    scope["prepared_dataset_matches"] = matches
sys.argv=[str(path),"75"]
scope["root"]=path.parent
exec(compile(body,str(path),"exec"),scope)
'''


class DeltaEventIntegration(unittest.TestCase):
    setUp = flow.GuidedResearchFlowTests.setUp
    request = flow.GuidedResearchFlowTests.request
    task = flow.GuidedResearchFlowTests.task
    stop_server = flow.GuidedResearchFlowTests.stop_server
    remote_operation = flow.GuidedResearchFlowTests.remote_operation

    def service(self, incomplete=False):
        calls = self.calls = []
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_POST(self):
                assert self.path == "/v1/chat/completions"
                assert self.headers["Authorization"] == "Bearer integration-only"
                req = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                body = json.loads(req["messages"][-1]["content"])
                if "dependencyContext" in body:
                    calls.append("plan")
                    assert body["frozenProtocol"]["models"] == DELTA_MODEL
                    result = {"pilot":True, "requirements":DELTA_ROWS}
                    if incomplete:
                        if calls.count("plan") == 1:
                            result["requirements"] = DELTA_ROWS[1:]
                        else:
                            issues = body["dependencyContext"]["unresolved"]
                            assert "ovo_frozen_manifest" in json.dumps(issues)
                            result["requirements"] = DELTA_ROWS[:1]
                elif "targetFile" in body:
                    calls.append("code")
                    assert len(body["dependencyPlan"]["nodes"])==5
                    assert body["targetFile"]["path"] == "experiment.py"
                    result = dict(path="experiment.py",content=PROGRAM)
                    if incomplete:
                        if calls.count("code") == 1:
                            result["content"] = PROGRAM.replace('steps.state("deltaevent_state_memory",dict)', "dict()")
                        else:
                            assert "deltaevent_state_memory" in body["mismatch"]
                elif "dependencyPlan" in body and "datasetAliases" in body:
                    calls.append("manifest")
                    result = dict(summary="DeltaEvent regression",requirements=[],files=[
                        dict(path="experiment.py",role="entry",contract="freeze run report and score")])
                else:
                    calls.append("unexpected:"+str(list(body.keys())))
                    result = {"plan":["fixture"]}
                content = json.dumps(result,ensure_ascii=False)
                self.send_response(200)
                if req.get("stream"):
                    self.send_header("Content-Type","text/event-stream")
                    data = "".join("data: "+json.dumps({"choices":[{"delta":{"content": content[i:i+145]}}]})+"\n\n"
                                   for i in range(0,len(content),145))+"data: [DONE]\n\n"
                else:
                    self.send_header("Content-Type","application/json")
                    data = json.dumps({"choices":[{"message":{"role":"assistant","content":content}}]})
                self.end_headers()
                self.wfile.write(data.encode())
        http = ThreadingHTTPServer(("127.0.0.1",0),Handler)
        self.addCleanup(http.server_close)
        threading.Thread(target=http.serve_forever,kwargs={"poll_interval":.05},daemon=True).start()
        self.addCleanup(http.shutdown)
        self.request("/api/settings", {"aiBaseUrl":f"http://127.0.0.1:{http.server_port}/v1",
                                       "aiModel":"fixture-model","apiKey":"integration-only"})

    def assets(self):
        self.sftp.mkdir("/assets/ovo_source_videos")
        self.sftp.mkdir("/assets/ovo_official_scorer")
        self.sftp.mkdir("/assets/model")
        self.sftp.path("/assets/model/config.json").write_text('{"threshold":127}')
        records = []
        for i in range(10):
            video = f"clip-{i}.raw"
            values = [10,245] if i%2 else [245,10]
            self.sftp.path("/assets/ovo_source_videos/"+video).write_bytes(bytes(values))
            records.extend(dict(video=video,t=t,id=2*i+t,answer=v>127) for t,v in enumerate(values))
        self.sftp.path(INPUTS[0]["source"]).write_text(json.dumps(records))
        self.sftp.path("/assets/ovo_official_scorer/score.py").write_text(
            'def score(rows,answers):\n    return sum(r["prediction"]==answers[r["id"]] for r in rows)/len(rows)\n')

    def prepare_resources(self,settings,resources,emit,stop,*args,**kwargs):
        rows = []
        for row in resources:
            name = row["id"]
            path = "/assets/"+name
            assert self.sftp.path(path).is_dir()
            rows.append(dict(id=name,path=path,shape="directory",kind=row["kind"],revision=row["revision"],
                             files=[],reusedFiles=1,downloadedFiles=0))
        return rows, []

    def check_models(self,settings,rows,resources,emit,stop,deadline,progress,**kw):
        self.assertEqual([r["repoId"] for r in rows],[REPO])
        row, = rows
        self.assertIn("deltaevent_vlm", row["aliases"])
        self.assertEqual(row["requested"], DELTA_MODEL["deltaevent_vlm"]["revision"])
        self.assertTrue(self.sftp.path("/assets/model/config.json").is_file())
        row.update(status="ready",revision=row["requested"],serverPath="/assets/model",verifiedInterfaces=["image_text"])
        self.model_checks += 1
        return rows

    def remote_run(self, client, command, emit, stop, deadline):
        remote = re.search(r"(/experiments/r-[0-9a-f]+/attempt-[0-9]+-[0-9a-f]+)/\.research-launcher.py",command)[1]
        root = self.sftp.path(remote)
        marker = re.search(r"RESEARCH_GPU_[0-9a-f]+",command)[0]
        emit({"kind":"log","message":marker+' {"kind":"allocation","gpu":null}'})
        config_path = root/".research-config.json"
        config = json.loads(config_path.read_text(encoding="utf8"))
        for item in config["datasets"]:
            item["source"] = str(self.sftp.path(item["source"]))
        env = config["runEnvironment"]
        paths = json.loads(env["RESEARCH_MODEL_PATHS"])
        self.assertEqual(paths["deltaevent_vlm"],paths[REPO])
        env["RESEARCH_MODEL_PATHS"] = json.dumps({k:str(self.sftp.path(v)) for k,v in paths.items()})
        workflow = config["workflow"]
        workflow["modelPaths"] = [str(self.sftp.path(v)) for v in workflow["modelPaths"]]
        config_path.write_text(json.dumps(config),encoding="utf8")
        child = subprocess.run([sys.executable,"-B","-X","utf8","-c",LAUNCH,str(root/".research-launcher.py"),
                                str(Path(__file__).resolve().parent)],
                               capture_output=True,timeout=80,cwd=root)
        self.launched.append(child.returncode)
        for raw,level in [(child.stdout,"info"),(child.stderr,"warning")]:
            lines = _OutputLines(emit,level)
            for line in raw.splitlines():
                text = line.decode("utf8","replace")
                if text.startswith(workflow["eventMarker"]) and '"outputPath"' in text:
                    text = workflow["eventMarker"]+json.dumps(dict(outputPath=remote+"/output"))
                lines.push((text+"\n").encode())
            lines.flush()
        if child.returncode:
            self.fail((child.stdout+child.stderr).decode("utf8","replace")[-1400:])
        self.pilot = json.loads((root/".pilot/output/derived/report_metrics.jsonl").read_text())
        return child.returncode

    def old_task(self):
        task = server.new_task(dict(title="DeltaEvent",goal=DELTA_GOAL,mode="ssh",guided=True,
                                    metric="score",target=1,budgetMinutes=2))
        task.update(attempt=2,plan=["DeltaEvent"],status="decision",gpuRequest=dict(mode="cpu"),
                    decision=dict(question="blocked",options=[dict(id="revise",label="重新规划依赖并继续")]))
        direction = dict(id="1",title="DeltaEvent",experiment=DELTA_GOAL,dataReadiness={"derive":DELTA_GOAL})
        inspection = inspect_prepared_datasets(self.sftp,INPUTS,stop=threading.Event(),deadline=time.monotonic()+10)
        g = task["guided"] = dict(stage="data_error", workflowVersion=1, selectedDirectionId="1",
            datasets=INPUTS, datasetInspection=inspection, directions=[direction],notes="",environmentNotes="",
            target=self.workspace._remote_target(),papers=[], analyses=[],protocolEnabled=True,
            baselineSelection=dict(mode="skip",paperId=""), baselineReproduction=dict(status="skipped"))
        params = dict(seed=31,split=0.2)
        scope = protocol.scope(task)
        g["experimentProtocol"] = dict(status="frozen",parameters=params,scope=scope,models=DELTA_MODEL,rows=[],
                                       hash=protocol.digest([scope,params,DELTA_MODEL]))
        digest = ["selected-inputs-v1",INPUTS,inspection,direction,task["goal"],g["notes"],task["profile"],{},[],
                  g["experimentProtocol"]["hash"],g["baselineSelection"],"candidate-only"]
        missing = [dict(kind=r["kind"],label=r["label"],alias=r["alias"],evidence=r["evidence"],
                        dependencyIssue="plan",status="需核对派生方法、输入别名及数据边界") for r in DELTA_ROWS]
        g.update(missingResources=missing, resourcePlan=dict(
            scope=hashlib.sha256(json.dumps(digest,sort_keys=True).encode("ascii")).hexdigest(),
            manifest=copy.deepcopy(DELTA_BOUND),missing=missing))
        return task

    def until(self,task_id,stage):
        deadline = time.monotonic()+75
        while time.monotonic()<deadline:
            row = self.task(task_id)
            if row["status"] in {"decision","failed","guided_error","completed","stopped","paused"}:
                if row["guided"]["stage"]==stage or row["status"]==stage:
                    return row
                break
            time.sleep(.1)
        self.fail(str((stage,row["status"],row["guided"]["stage"],self.calls,
                       [r["message"] for r in row["logs"][-9:]]))[-2000:])

    def test_blocked_task_through_report(self):
        self.run_case(incomplete=False)

    def test_missing_producer_and_missing_state_are_repaired_before_run(self):
        self.run_case(incomplete=True)

    def run_case(self, incomplete):
        self.service(incomplete)
        self.assets()
        self.launched,self.model_checks = [],0
        old = os.environ.get("DELTA_TEST_READ_TASK")
        task = json.loads(Path(old).read_text("utf8")) if old else self.old_task()
        task["aiServiceId"] = self.workspace.default_ai_service_id
        task_id = task["id"]
        self.workspace.tasks[task_id] = task
        self.workspace._save()
        self.assertTrue(protocol.valid(task))
        self.assertEqual(len(self.task(task_id)["guided"]["missingResources"]),5)
        endpoint = "/api/tasks/"+task_id
        with (patch.object(guided_runner,"_protected_ssh",side_effect=self.remote_operation),
              patch.object(guided_runner,"_select_python",return_value=dict(
                  pythonExecutable="/usr/bin/python3",pythonVersion="3.11",gpus=[])),
              patch.object(guided_runner,"_stream_ssh",side_effect=self.remote_run),
              patch.object(server,"discover_catalog", side_effect=AssertionError("unexpected discovery")),
              patch.object(server,"prepare_guided_resources",side_effect=self.prepare_resources),
              patch.object(server,"prepare_guided_models",side_effect=self.check_models)):
            self.request(endpoint+"/decision",dict(option="revise"))
            if export := os.environ.get("DELTA_TEST_WRITE_TASK"):
                blocked = self.until(task_id,"data_error")
                self.assertEqual(len(blocked["guided"]["missingResources"]),5)
                self.assertFalse(blocked["guided"]["dependencyPlan"]["nodes"])
                Path(export).write_text(json.dumps(self.workspace.tasks[task_id]),encoding="utf8")
                return
            review = self.until(task_id,"candidate_review")
            self.assertFalse(review["metrics"])
            self.assertFalse(review["guided"]["missingResources"])
            self.assertEqual(len(review["guided"]["dependencyPlan"]["nodes"]),5)
            self.assertFalse(self.launched)
            self.assertEqual(review["guided"]["experimentProtocol"]["hash"],task["guided"]["experimentProtocol"]["hash"])
            self.request(endpoint+"/candidate",dict(action="run"))
            completed = self.until(task_id,"completed")
        self.assertEqual(self.launched,[0])
        self.assertGreaterEqual(self.model_checks,2)
        expected = ["plan","plan","manifest","code","code"] if incomplete else ["plan","manifest","code"]
        self.assertEqual(self.calls,expected)
        self.assertEqual(completed["lastRunExitCode"],0)
        self.assertLess(self.pilot["count"],16)
        self.assertEqual(completed["guided"]["dependencyProgress"]["@pilot"]["status"],"passed")
        stored = json.loads(self.workspace.path.read_text("utf8"))["tasks"]
        persisted = next(row for row in stored if row["id"]==task_id)
        self.assertEqual(persisted["metrics"],completed["metrics"])
        self.assertEqual([(m["name"],m["value"]) for m in persisted["metrics"]],[("score",1),("held_out",16)])
