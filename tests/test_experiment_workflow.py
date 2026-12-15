import ast
import contextlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from experiment_plan import execution_commands, preflight_execution_plan, validate_execution_plan
from experiment_workflow import WORKFLOW_LAUNCHER
from guided_runner import _DATASET_ERRORS, _DATASET_MAPPING, _LAUNCHER, ExecutionPlanError, run_generated


OVO_ENTRY = '''
import argparse
import json
import os
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument("--data-dir", required=True, type=Path)
parser.add_argument("--output-dir", required=True, type=Path)
parser.add_argument("--input", action="append", default=[])
parser.add_argument("--manifest-hash")
parser.add_argument("--oasis-config", type=Path)
parser.add_argument("stage", choices=("freeze", "run", "report"))
args = parser.parse_args()

with open(os.environ["WORKFLOW_TRACE"], "a", encoding="utf-8") as trace:
    trace.write(json.dumps([args.stage, str(args.output_dir), str(args.data_dir), os.environ["RESEARCH_ATTEMPT"]]) + "\\n")
assert json.loads(args.oasis_config.read_text())["model"] == "fixture"
assert args.input == ["samples=ovo.json#/splits/eval"]
manifest = args.output_dir / "manifest.json"
if args.stage == "freeze":
    data = json.loads((args.data_dir / "ovo.json").read_text())
    tasks = [row["task"] for row in data["splits"]["eval"]]
    assert tasks == ["ASI", "HLD"]
    manifest.write_text(json.dumps({"hash": "frozen-split", "tasks": tasks}))
else:
    assert args.manifest_hash == "frozen-split"
    assert json.loads(manifest.read_text())["tasks"] == ["ASI", "HLD"]

    partial = args.output_dir / "partial.json"
    assert not partial.exists()
    if os.environ.get("WORKFLOW_FAIL") == args.stage:
        partial.write_text("interrupted step")
        raise SystemExit(6)

    predictions = args.output_dir / "predictions.json"
    if args.stage == "run":
        predictions.write_text(json.dumps({"ASI": 1, "HLD": 0}))
        print('METRIC {"name":"accuracy","value":0.5}', flush=True)
    else:
        assert json.loads(predictions.read_text()) == {"ASI": 1, "HLD": 0}
        (args.output_dir / "report.json").write_text(json.dumps({"accuracy": 0.5}))
'''

DATASETS = [{"name": "ovo.json", "source": "/assets/ovo.json"},
            {"name": "oasis.json", "source": "/assets/oasis.json"}]
DESIGN = {"files": [{"path": "experiment.py", "content": OVO_ENTRY}], "requirements": []}
PLAN = {"mode": "staged", "inputs": [{"parameter": "samples", "alias": "ovo.json", "pointer": "/splits/eval"}],
        "oasisConfig": "oasis.json", "manifestPath": "manifest.json", "manifestHashPointer": "/hash"}


REPAIR_ENTRY = '''
import argparse
import json
import os
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument("--data-dir", required=True, type=Path)
parser.add_argument("--output-dir", required=True, type=Path)
parser.add_argument("--input", action="append", default=[])
parser.add_argument("--manifest-hash")
parser.add_argument("stage", choices=("freeze", "run", "report"))
args = parser.parse_args()

aliases = sorted(path.name for path in args.data_dir.iterdir())
assert sorted(item.split("=", 1)[1] for item in args.input) == aliases
with open(os.environ["WORKFLOW_TRACE"], "a", encoding="utf-8") as trace:
    trace.write(json.dumps([args.stage, aliases, str(args.output_dir)]) + "\\n")

manifest = args.output_dir / "manifest.json"
partial = args.output_dir / "partial.json"
assert not partial.exists()
if args.stage == "freeze":
    assert aliases == ["annotations.json"]
    manifest.write_text((args.data_dir / "annotations.json").read_text())
elif args.stage == "run":
    assert "scorer.py" not in aliases
    if "model.bin" not in aliases:
        partial.write_text("failed run")
        raise SystemExit(6)
    predicts = args.output_dir / "predictions.txt"
    assert not predicts.exists(), "partial run state leaked into retry"
    predicts.write_text((args.data_dir / "model.bin").read_text())
    print('METRIC {"name":"accuracy","value":0.5}', flush=True)
else:
    assert manifest.is_file()
    if "scorer.py" not in aliases or os.environ.get("WORKFLOW_FAIL") == args.stage:
        partial.write_text("failed report")
        raise SystemExit(6)
    assert (args.output_dir / "predictions.txt").is_file()
'''


@contextlib.contextmanager
def workflow_filesystem(namespace):
    if os.name != "nt":
        exec(WORKFLOW_LAUNCHER, namespace)
        yield
        return

    # Windows lacks flock and normally restricts symlinks. Emulate those OS
    # primitives while the real fixture still receives argv in a subprocess.
    from workflow_windows import replace_with_retry
    links = {}
    resolve = Path.resolve
    is_symlink = Path.is_symlink

    def link(path, target, target_is_directory=False):
        links[path] = target
        if target_is_directory:
            path.mkdir()
        else:
            shutil.copyfile(target, path)

    def resolve_link(path, *args, **kwargs):
        return resolve(links.get(path, path), *args, **kwargs)

    def mkdir(path, *, create=True):
        if create:
            path.mkdir(exist_ok=True)
        if not path.is_dir() or path in links:
            raise namespace["WorkflowSetupError"]("Invalid workflow directory")
        return path

    with patch.dict(sys.modules, {"fcntl": SimpleNamespace(LOCK_EX=1, LOCK_NB=2, flock=lambda *_: None)}):
        exec(WORKFLOW_LAUNCHER, namespace)
    namespace["private_directory"] = mkdir
    with patch.object(os, "O_NOFOLLOW", 0, create=True), patch.object(Path, "symlink_to", link), \
         patch.object(Path, "replace", replace_with_retry), \
         patch.object(Path, "resolve", resolve_link), \
         patch.object(Path, "is_symlink", lambda path: path in links or is_symlink(path)):
        yield


class ExecutionWorkflowTests(unittest.TestCase):
    def test_preflight_rejects_legacy_argv_before_ssh(self):
        with patch("guided_runner._protected_ssh") as ssh:
            with self.assertRaisesRegex(ExecutionPlanError, "stage"):
                run_generated({}, DESIGN, DATASETS, lambda _: None, SimpleNamespace(is_set=lambda: False), 60)
        ssh.assert_not_called()
        plan = validate_execution_plan(PLAN, DATASETS)
        preflight_execution_plan(DESIGN, plan)
        with self.assertRaisesRegex(ValueError, "数据别名"):
            validate_execution_plan(PLAN, DATASETS[1:])
        with self.assertRaisesRegex(ValueError, "JSON 指针"):
            validate_execution_plan(dict(PLAN, manifestHashPointer="/invalid~7"), DATASETS)
        legacy = {"files": [{"path": "experiment.py", "content": """
import argparse
p = argparse.ArgumentParser()
p.add_argument('--data-dir', required=True)
p.add_argument('--output-dir', required=True)
p.parse_args()
"""}]}
        preflight_execution_plan(legacy, validate_execution_plan(None, []))
        ast.parse(_LAUNCHER, feature_version=(3, 8))

    def test_ovo_stages_roll_back_partial_outputs_and_restart(self):
        plan = validate_execution_plan(PLAN, DATASETS)
        with tempfile.TemporaryDirectory(prefix=".workflow-test-", dir=Path.cwd()) as temp:
            project = Path(temp)
            assets = project / "assets"
            assets.mkdir()
            (assets / "ovo.json").write_text('{"splits":{"eval":[{"task":"ASI"},{"task":"HLD"}]}}')
            (assets / "oasis.json").write_text('{"model":"fixture"}')
            entry = project / "experiment.py"
            entry.write_text(OVO_ENTRY, encoding="utf-8")
            trace = project / "trace.jsonl"
            workflow = {"plan": plan, "steps": execution_commands(plan), "resume": True,
                        "identity": "ovo-fixture-v1", "modelPaths": [], "eventMarker": "WORKFLOW_TEST "}
            datasets = [dict(item, source=str(assets / item["name"])) for item in DATASETS]
            namespace = {"Path": Path, "os": os, "json": json, "re": re, "stat": stat,
                         "subprocess": subprocess, "RunDeadline": TimeoutError,
                         "config": {"workflow": workflow, "datasets": datasets}}
            exec(_DATASET_ERRORS + _DATASET_MAPPING, namespace)

            def prepare_dataset(item, destination):
                destination.symlink_to(Path(item["source"]))

            def execute(argv, cwd, *, consume, hold_fds):
                result = subprocess.run(argv, cwd=cwd, env=namespace["environment"],
                                        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, check=True, timeout=10)
                for line in result.stdout.splitlines(keepends=True):
                    if consume:
                        consume(line)
                    print(line.decode(), end="")

            namespace.update(prepare_dataset=prepare_dataset, run=execute, report_output_directory=lambda _: None)

            def launch(attempt, fail="", resume=True):
                root = project / f"attempt-{attempt}"
                root.mkdir()
                inputs_dir = root / "data"
                inputs_dir.mkdir()
                for item in datasets:
                    prepare_dataset(item, inputs_dir / item["name"])
                environment = dict(os.environ, RESEARCH_ATTEMPT=str(attempt), RESEARCH_VARIANT="revise",
                                   WORKFLOW_TRACE=str(trace), WORKFLOW_FAIL=fail)
                namespace.update(root=root, data_dir=inputs_dir, result_dir=root / "output", source_dir=project,
                                 environment=environment)
                workflow.update(resume=resume)
                output = io.StringIO()
                with contextlib.redirect_stdout(output):
                    namespace["check_input_mappings"](plan)
                    if fail:
                        with self.assertRaises(subprocess.CalledProcessError) as error:
                            namespace["execute_workflow"](workflow, [sys.executable, "-B", str(entry)])
                        self.assertEqual(error.exception.returncode, 6)
                    else:
                        namespace["execute_workflow"](workflow, [sys.executable, "-B", str(entry)])
                events = [json.loads(line.removeprefix(workflow["eventMarker"]))
                          for line in output.getvalue().splitlines() if line.startswith(workflow["eventMarker"])]
                return [(row["step"], row["state"]) for row in events], output.getvalue()

            with workflow_filesystem(namespace):
                first, _ = launch(1, fail="run")
                workflow["commonIdentity"] = "ovo-fixture-upgraded"
                second, _ = launch(2, fail="report")
                third, output = launch(3)
                restart, _ = launch(4, resume=False)
                self.assertEqual(first, [("freeze", "running"), ("freeze", "completed"),
                                         ("run", "running"), ("run", "failed")])
                self.assertEqual(second[0], ("freeze", "reused"))
                self.assertEqual(second[-1], ("report", "failed"))
                self.assertEqual(third, [("freeze", "reused"), ("run", "reused"),
                                         ("report", "running"), ("report", "completed")])
                self.assertIn('METRIC {"name":"accuracy","value":0.5}', output)
                self.assertEqual(restart[0], ("freeze", "running"))
                rows = [json.loads(line) for line in trace.read_text().splitlines()]
                self.assertEqual([row[0] for row in rows],
                                 ["freeze", "run", "run", "report", "report", "freeze", "run", "report"])
                self.assertEqual(len({tuple(row[1:]) for row in rows[:5]}), 1)
                self.assertNotEqual(rows[0][1], rows[-1][1])
                self.assertTrue((Path(rows[0][1]) / "report.json").is_file())
                self.assertFalse((Path(rows[0][1]) / "partial.json").exists())

                bad_plan = validate_execution_plan(dict(PLAN, inputs=[dict(PLAN["inputs"][0], pointer="/missing")]), DATASETS)
                with self.assertRaisesRegex(namespace["WorkflowSetupError"], "samples"):
                    namespace["check_input_mappings"](bad_plan)

    def test_scoped_repairs_resume_only_the_affected_step(self):
        with tempfile.TemporaryDirectory(prefix=".workflow-repair-test-", dir=Path.cwd()) as temp:
            project = Path(temp)
            entry = project / "experiment.py"
            entry.write_text(REPAIR_ENTRY, encoding="utf-8")
            trace = project / "trace.jsonl"
            assets = project / "assets"
            assets.mkdir()
            inputs = {"annotations.json": ['freeze', '{"split":"eval"}'],
                      "model.bin": ['run', 'model one'], "scorer.py": ['report', 'scoring fixture']}
            for name, (_, value) in inputs.items():
                (assets / name).write_text(value, encoding="utf-8")
            workflow = {"resume": True, "identity": "legacy-disabled", "commonIdentity": "stable-fixture-code",
                        "modelPaths": [], "eventMarker": "REPAIR_TEST "}
            config = {"workflow": workflow, "datasets": []}
            namespace = {"Path": Path, "os": os, "json": json, "re": re, "stat": stat,
                         "subprocess": subprocess, "RunDeadline": TimeoutError, "config": config}
            exec(_DATASET_ERRORS + _DATASET_MAPPING, namespace)

            def prepare_dataset(item, destination):
                shutil.copyfile(item["source"], destination)

            def execute(argv, cwd, *, consume, hold_fds):
                result = subprocess.run(argv, cwd=cwd, env=namespace["environment"], stdout=subprocess.PIPE,
                                        stderr=subprocess.STDOUT, check=True, timeout=10)
                for line in result.stdout.splitlines(keepends=True):
                    if consume:
                        consume(line)
                    print(line.decode(), end="")

            namespace.update(prepare_dataset=prepare_dataset, run=execute, report_output_directory=lambda _: None)

            def launch(attempt, selected, fail=""):
                root = project / f"attempt-{attempt}"
                root.mkdir()
                rows = [{"name": name, "source": str(assets / name)} for name in selected]
                raw = {"mode": "staged", "manifestPath": "manifest.json",
                       "inputs": [{"parameter": name, "alias": name} for name in selected]}
                plan = validate_execution_plan(raw, rows)
                config["datasets"] = rows
                workflow.update(plan=plan, steps=execution_commands(plan),
                                inputStages={name: inputs[name][0] for name in selected})
                namespace.update(root=root, result_dir=root / "output", source_dir=project,
                                 environment=dict(os.environ, RESEARCH_ATTEMPT=str(attempt),
                                                  WORKFLOW_TRACE=str(trace), WORKFLOW_FAIL=fail))
                output = io.StringIO()
                with contextlib.redirect_stdout(output):
                    if fail:
                        with self.assertRaises(subprocess.CalledProcessError) as error:
                            namespace["execute_workflow"](workflow, [sys.executable, "-B", str(entry)])
                        self.assertEqual(error.exception.returncode, 6, error.exception.output)
                    else:
                        namespace["execute_workflow"](workflow, [sys.executable, "-B", str(entry)])
                events = [json.loads(line.removeprefix(workflow["eventMarker"]))
                          for line in output.getvalue().splitlines() if line.startswith(workflow["eventMarker"])]
                return [(row["step"], row["state"]) for row in events], output.getvalue()

            with workflow_filesystem(namespace):
                first, _ = launch(1, ["annotations.json"], fail="run")
                self.assertEqual(first[-1], ("run", "failed"))
                second, _ = launch(2, ["annotations.json", "model.bin"], fail="report")
                self.assertEqual(second[0], ("freeze", "reused"))
                self.assertEqual(second[-1], ("report", "failed"))
                third, replay = launch(3, list(inputs), fail="report")
                self.assertEqual(third[:2], [("freeze", "reused"), ("run", "reused")])
                self.assertIn('METRIC {"name":"accuracy","value":0.5}', replay)
                (assets / "model.bin").write_text("model changed", encoding="utf-8")
                final, _ = launch(4, list(inputs))
                self.assertEqual(final, [("freeze", "reused"), ("run", "running"), ("run", "completed"),
                                         ("report", "running"), ("report", "completed")])
                history = [json.loads(line) for line in trace.read_text().splitlines()]
                self.assertEqual([row[0] for row in history], ["freeze", "run", "run", "report", "report", "run", "report"])
                self.assertEqual(len({row[2] for row in history}), 1)

    def test_workflow_directory_identity_observes_changed_child(self):
        namespace = {"Path": Path, "os": os, "json": json}
        with workflow_filesystem(namespace):
            with tempfile.TemporaryDirectory(prefix=".workflow-identity-test-", dir=Path.cwd()) as temp:
                asset = Path(temp)
                child = asset / "video.mp4"
                child.write_bytes(b"old")
                # The checkpoint uses file metadata. Two same-size writes can
                # share one filesystem clock tick on a fast Windows runner.
                original = child.stat()
                identity = namespace["checkpoint_asset_identity"](asset)
                self.assertEqual(namespace["checkpoint_asset_identity"](asset), identity)
                child.write_bytes(b"new")
                os.utime(child, ns=(original.st_atime_ns, original.st_mtime_ns + 2_000_000_000))
                self.assertNotEqual(namespace["checkpoint_asset_identity"](asset), identity)


if __name__ == "__main__":
    unittest.main()
