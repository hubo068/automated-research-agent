"""Platform-owned workflow code sent to the experiment server with the launcher."""

WORKFLOW_LAUNCHER = r'''
import fcntl
import hashlib
import math
import shutil
from collections import deque
from uuid import uuid4


class WorkflowSetupError(Exception):
    pass


def workflow_event(step, state, exit_code=None):
    event = {"step": step, "state": state}
    if exit_code is not None:
        event["exitCode"] = exit_code
    print("\n" + config["workflow"]["eventMarker"] + json.dumps(event, separators=(",", ":")), flush=True)


def read_pointer(value, pointer):
    for segment in pointer.split("/")[1:]:
        name = segment.replace("~1", "/").replace("~0", "~")
        if isinstance(value, dict):
            value = value[name]
        elif isinstance(value, list) and re.fullmatch(r"0|[1-9][0-9]*", name):
            value = value[int(name)]
        else:
            raise KeyError(name)
    return value


def check_input_mappings(plan):
    # All filenames here are validated task aliases, already linked by the launcher.
    documents = {}
    for mapping in plan["inputs"]:
        alias, pointer = mapping["alias"], mapping["pointer"]
        if not pointer:
            continue
        try:
            if alias not in documents:
                with (data_dir / alias).open("rb") as source:
                    documents[alias] = json.load(source)
            read_pointer(documents[alias], pointer)
        except (OSError, ValueError, KeyError, IndexError, RecursionError, OverflowError):
            raise WorkflowSetupError(f"输入 {mapping['parameter']} 在数据别名 {alias} 中找不到指定的 JSON 位置。") from None
    if plan["oasisConfig"] and not (data_dir / plan["oasisConfig"]).is_file():
        raise WorkflowSetupError("OASIS 配置对应的数据别名须为可读取的文件。")


def resolved_arguments(step, inputs_dir, manifest_hash):
    aliases = iter(step["arguments"])
    arguments = []
    for token in aliases:
        arguments.append(token)
        if token == "--oasis-config":
            arguments.append(str(inputs_dir / next(aliases)))
    if manifest_hash and step["id"] in {"run", "report"}:
        arguments = ["--manifest-hash", manifest_hash, *arguments]
    return arguments


def asset_identity(path):
    target = Path(path).resolve(strict=True)
    info = target.stat()
    return [str(target), info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns]


def checkpoint_asset_identity(path):
    """Fingerprint directory contents as well as the link to the directory."""
    target = Path(path).resolve(strict=True)
    if not target.is_dir():
        return asset_identity(target)
    digest = hashlib.sha256()
    digest.update(json.dumps(asset_identity(target), ensure_ascii=True).encode("ascii"))
    pending = [target]
    scanned = 0
    try:
        while pending:
            directory = pending.pop()
            with os.scandir(directory) as stream:
                entries = []
                for entry in stream:
                    scanned += 1
                    if scanned > 20000:
                        return [str(target), uuid4().hex]
                    entries.append(entry)
            for entry in sorted(entries, key=lambda value: value.name):
                child = Path(entry.path)
                identity = asset_identity(child)
                if child.is_dir():
                    # Linked directories can change outside the input tree and form cycles.
                    if child.is_symlink():
                        return [str(target), uuid4().hex]
                    pending.append(child)
                digest.update(json.dumps([str(child.relative_to(target)), identity], ensure_ascii=True).encode("ascii"))
    except (OSError, RuntimeError):
        return [str(target), uuid4().hex]
    return [str(target), digest.hexdigest()]


def private_directory(path, *, create=True):
    if create:
        path.mkdir(mode=0o700, exist_ok=True)
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o077:
        raise WorkflowSetupError("续跑目录须为当前 SSH 账号独占的普通目录。")
    return path


def atomic_workflow_text(path, value):
    staging = path.with_name(".write-" + uuid4().hex)
    try:
        with staging.open("x", encoding="utf-8") as output:
            output.write(value)
            output.flush()
            os.fsync(output.fileno())
        staging.replace(path)
    finally:
        staging.unlink(missing_ok=True)


def read_workflow_text(path, limit):
    if not stat.S_ISREG(path.lstat().st_mode):
        raise WorkflowSetupError("实验续跑记录须为普通文件。可选择从头执行。")
    with path.open(encoding="utf-8") as source:
        text = source.read(limit + 1)
    if len(text) > limit:
        raise WorkflowSetupError("实验续跑记录大小异常。可选择从头执行。")
    return text


def save_workflow_state(work, state):
    atomic_workflow_text(work / "state.json", json.dumps(state, ensure_ascii=True, separators=(",", ":")))


def load_workflow_state(work):
    try:
        state = json.loads(read_workflow_text(work / "state.json", 4 * 1024 * 1024))
        count = state["completed"]
        snapshot = state["snapshot"]
        metrics = state["metrics"]
        context = state["runContext"]
        if (type(count) is not int or not 0 <= count <= 3 or type(state["dirty"]) is not bool
                or not isinstance(state["manifestHash"], str)
                or not isinstance(context, dict) or context.keys() - {"RESEARCH_ATTEMPT", "RESEARCH_VARIANT"}
                or any(not isinstance(value, str) for value in context.values())
                or not isinstance(metrics, list) or len(metrics) > 1000
                or any(not isinstance(line, str) or len(line) > 1024 or "\n" in line or "\r" in line for line in metrics)
                or (0 < count < 3 and not re.fullmatch(r"checkpoint-[a-f0-9]{32}", snapshot or ""))
                or (count in {0, 3} and snapshot is not None)):
            raise ValueError()
        if "stepKeys" in state:
            keys, history = state["stepKeys"], state["checkpoints"]
            if (not isinstance(keys, list) or len(keys) != 3
                    or any(not isinstance(key, str) or not re.fullmatch(r"[a-f0-9]{64}", key) for key in keys)
                    or not isinstance(history, list) or len(history) != min(count, 2)):
                raise ValueError()
            for checkpoint in history:
                if (not isinstance(checkpoint, dict) or not isinstance(checkpoint.get("manifestHash"), str)
                        or not isinstance(checkpoint.get("snapshot"), str)
                        or not re.fullmatch(r"checkpoint-[a-f0-9]{32}", checkpoint["snapshot"])):
                    raise ValueError()
            if 0 < count < 3 and (snapshot != history[-1]["snapshot"]
                                   or state["manifestHash"] != history[-1]["manifestHash"]):
                raise ValueError()
        return state
    except (OSError, ValueError, TypeError, KeyError, RecursionError):
        raise WorkflowSetupError("无法读取上一轮实验续跑记录。可选择从头执行。") from None


def workflow_workspace(group, resume, keys=None):
    if resume:
        try:
            session = read_workflow_text(group / "current", 32)
        except FileNotFoundError:
            session = ""
        if session:
            if not re.fullmatch(r"[a-f0-9]{32}", session):
                raise WorkflowSetupError("上一轮实验续跑目录不正确。可选择从头执行。")
            work = private_directory(group / session, create=False)
            state = load_workflow_state(work)
            if state["completed"] < 3:
                if keys is None:
                    return work, state
                previous = state.get("stepKeys")
                if previous and previous[0] == keys[0]:
                    reusable = 0
                    for old, new in zip(previous[:state["completed"]], keys):
                        if old != new:
                            break
                        reusable += 1
                    if keys != previous:
                        kept, obsolete = state["checkpoints"][:reusable], state["checkpoints"][reusable:]
                        last = kept[-1] if kept else {"snapshot": None, "manifestHash": ""}
                        state = dict(state, **last, completed=reusable, stepKeys=keys, checkpoints=kept,
                                     dirty=state["dirty"] or bool(obsolete), metrics=state["metrics"] if reusable >= 2 else [])
                        save_workflow_state(work, state)
                        for checkpoint in obsolete:
                            try:
                                discard_tree(work / checkpoint["snapshot"])
                            except OSError:
                                pass
                    return work, state
    session = uuid4().hex
    work = private_directory(group / session)
    private_directory(work / "output")
    context = {key: environment[key] for key in ("RESEARCH_ATTEMPT", "RESEARCH_VARIANT") if key in environment}
    state = {"completed": 0, "dirty": False, "snapshot": None, "manifestHash": "", "metrics": [],
             "runContext": context}
    if keys is not None:
        state.update(stepKeys=keys, checkpoints=[])
    save_workflow_state(work, state)
    atomic_workflow_text(group / "current", session)
    return work, state


def discard_tree(path):
    if path.is_symlink():
        path.unlink()
    elif path.is_dir():
        shutil.rmtree(path)
    else:
        path.unlink(missing_ok=True)


def restore_workflow_output(work, state):
    output = work / "output"
    if not state["dirty"]:
        return private_directory(output, create=False)
    staged = work / ("restore-" + uuid4().hex)
    discarded = work / ("discard-" + uuid4().hex)
    try:
        if state["snapshot"]:
            snapshot = private_directory(work / state["snapshot"], create=False)
            shutil.copytree(snapshot, staged, symlinks=True)
        else:
            private_directory(staged)
        if os.path.lexists(output):
            output.replace(discarded)
        staged.replace(output)
    finally:
        discard_tree(staged)
        discard_tree(discarded)
    return output


def workflow_inputs(work):
    inputs_dir = private_directory(work / "data")
    for item in config["datasets"]:
        destination = inputs_dir / item["name"]
        if not os.path.lexists(destination):
            prepare_dataset(item, destination)
        elif not prepared_dataset_matches(destination, item["source"]):
            raise WorkflowSetupError("续跑目录里的数据内容或链接已变化。可选择从头执行。")
    return inputs_dir


def scoped_inputs(work, name, datasets):
    destination = work / name
    if os.path.lexists(destination):
        private_directory(destination, create=False)
        expected = {item["name"] for item in datasets}
        if ({entry.name for entry in destination.iterdir()} == expected
                and all(prepared_dataset_matches(destination / item["name"], item["source"]) for item in datasets)):
            return destination
    staging = private_directory(work / ("inputs-" + uuid4().hex))
    old = work / ("old-inputs-" + uuid4().hex)
    try:
        for item in datasets:
            prepare_dataset(item, staging / item["name"])
        try:
            if os.path.lexists(destination):
                destination.replace(old)
            staging.replace(destination)
        except BaseException:
            if os.path.lexists(old) and not os.path.lexists(destination):
                old.replace(destination)
            raise
    finally:
        discard_tree(staging)
    discard_tree(old)
    return destination


def scoped_steps(workflow):
    names = ("freeze", "run", "report")
    scopes = workflow.get("inputStages") or {}
    aliases = {item["name"] for item in config["datasets"]}
    if (not isinstance(scopes, dict) or scopes.keys() - aliases or any(value not in names for value in scopes.values())
            or tuple(step["id"] for step in workflow["steps"]) != names):
        raise WorkflowSetupError("运行计划的数据输入阶段无效，请重新核对输入映射。")

    plan = workflow["plan"]
    inputs = {item["name"]: checkpoint_asset_identity(item["source"]) for item in config["datasets"]}
    models = [checkpoint_asset_identity(path) for path in workflow["modelPaths"]]
    steps, keys = [], []
    view_names = {}
    for index, step in enumerate(workflow["steps"]):
        datasets = [item for item in config["datasets"] if names.index(scopes.get(item["name"], "freeze")) <= index]
        included = {item["name"] for item in datasets}
        tokens = iter(step["arguments"])
        arguments = []
        for token in tokens:
            if token in {"--input", "--oasis-config"}:
                value = next(tokens)
                alias = value.partition("=")[2].partition("#")[0] if token == "--input" else value
                if alias in included:
                    arguments.extend((token, value))
            else:
                arguments.append(token)
        view = view_names.setdefault(frozenset(included), "data" if index == 0 else "data-" + step["id"])
        steps.append(dict(step, arguments=arguments, datasets=datasets, view=view))
        identity = [workflow["commonIdentity"], models, arguments, view, plan["manifestPath"], plan["manifestHashPointer"],
                    [[item["name"], inputs[item["name"]]] for item in datasets]]
        keys.append(hashlib.sha256(json.dumps(identity, separators=(",", ":"), ensure_ascii=True).encode("ascii")).hexdigest())
    return steps, keys


def frozen_manifest_hash(output, plan):
    if not plan["manifestPath"]:
        return ""
    try:
        manifest = (output / plan["manifestPath"]).resolve(strict=True)
        manifest.relative_to(output.resolve(strict=True))
        if not manifest.is_file():
            raise ValueError()
        with manifest.open("rb") as source:
            pointer = plan["manifestHashPointer"]
            if pointer:
                value = read_pointer(json.load(source), pointer)
                if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}", value):
                    raise ValueError()
                return value
            digest = hashlib.sha256()
            for block in iter(lambda: source.read(1024 * 1024), b""):
                digest.update(block)
            return digest.hexdigest()
    except (OSError, ValueError, KeyError, IndexError, RecursionError, OverflowError):
        raise WorkflowSetupError("冻结清单缺失或哈希位置无效。请核对运行计划中的清单路径和 JSON 指针。") from None


def remember_metric(metrics, line):
    if len(line) > 1024 or not line.endswith((b"\n", b"\r")):
        return
    text = line.decode("utf-8", errors="replace").strip()
    payload = text[7:].lstrip() if text.startswith("METRIC ") else text
    if not payload.startswith("{"):
        return
    try:
        event = json.loads(payload)
        if isinstance(event, dict) and type(event.get("value")) in (int, float):
            name = event.get("name", event.get("metric"))
            if isinstance(name, str) and name.strip():
                metrics.append("METRIC " + payload)
    except (ValueError, RecursionError):
        pass


def commit_workflow_step(work, output, state, step, count, plan, metrics):
    private_directory(output, create=False)
    manifest_hash = frozen_manifest_hash(output, plan)
    if step != "freeze" and manifest_hash != state["manifestHash"]:
        raise WorkflowSetupError("冻结清单在运行期间发生变化。请核对实验代码的输出。")
    if step == "freeze" and not any(output.iterdir()):
        raise WorkflowSetupError("freeze 步骤没有在输出目录写入冻结产物。")
    snapshot = None
    if count < 3:
        snapshot = work / ("checkpoint-" + uuid4().hex)
    committed = dict(state, completed=count, dirty=False, snapshot=snapshot.name if snapshot else None,
                     manifestHash=manifest_hash, metrics=list(metrics) if step == "run" else state["metrics"])
    if snapshot:
        shutil.copytree(output, snapshot, symlinks=True)
    history = state.get("checkpoints")
    if history is not None and snapshot:
        committed["checkpoints"] = [*history, {"snapshot": snapshot.name, "manifestHash": manifest_hash}]
    save_workflow_state(work, committed)
    cleanup = [state["snapshot"]]
    if history is not None:
        cleanup = [checkpoint["snapshot"] for checkpoint in history] if count == 3 else []
    for name in filter(None, cleanup):
        try:
            discard_tree(work / name)
        except OSError:
            pass  # The new checkpoint is already available for a retry.
    return committed


def legacy_workflow_group(store, workflow):
    inputs = [asset_identity(item["source"]) for item in config["datasets"]]
    models = [asset_identity(path) for path in workflow["modelPaths"]]
    identity = json.dumps([workflow["identity"], inputs, models], separators=(",", ":"), sort_keys=True)
    return store / hashlib.sha256(identity.encode("utf-8")).hexdigest()


class DependencyError(Exception):
    pass


def dependency_event(alias, status, count=0, stage=""):
    row = dict(alias=alias, status=status, count=count, stage=stage)
    print("\n" + config["workflow"]["eventMarker"] + json.dumps({"dependency": row}), flush=True)


def setup_dependencies(workflow, output, stage, manifest_hash="", *, pilot=False, scope=None):
    graph = workflow.get("dependencyPlan")
    if not graph:
        return
    cache = ""
    if not pilot:
        if not scope:
            stamps = [checkpoint_asset_identity(d["source"]) for d in config["datasets"]]
            stamps.extend(checkpoint_asset_identity(p) for p in workflow["modelPaths"])
            scope = hashlib.sha256(json.dumps([workflow["identity"], stamps]).encode()).hexdigest()
        parent = private_directory(root.parent / ".research-steps")
        cache = str(private_directory(parent / scope))
    nodes = [{k: n[k] for k in ("alias", "delivery", "stage", "inputs")} for n in graph["nodes"]]
    params = dict(nodes=nodes, stage=stage, first=workflow["steps"][0]["id"], output=str(output),
                  cache=cache, resume=workflow["resume"], pilot=graph["pilot"] if pilot else None,
                  manifestHash=manifest_hash)
    environment["RESEARCH_STEPS"] = json.dumps(params, separators=(",", ":"))


def verify_dependencies(workflow, output, stage, *, pilot=False, reused=False):
    graph = workflow.get("dependencyPlan")
    if not graph:
        if workflow.get("derivedArtifacts"):
            check_derived_outputs(output, workflow, stage)
        return
    receipts = output / ".step-receipts"
    name = "sample"
    count = 0

    def verify_file(path, expected):
        if not stat.S_ISREG(path.lstat().st_mode):
            raise ValueError()
        h = hashlib.sha256()
        with path.open("rb") as stream:
            for block in iter(lambda: stream.read(1024 ** 2), b""):
                h.update(block)
        if h.hexdigest() != expected:
            raise ValueError()

    try:
        if (pilot or any(n["stage"] == stage for n in graph["nodes"])) and not stat.S_ISDIR(receipts.lstat().st_mode):
            raise ValueError()
        if pilot:
            sample = json.loads(read_workflow_text(receipts / "@sample", 512))
            count = sample["count"]
            if not (0 < count <= graph["pilot"]["samples"] and 0 < sample["groups"] <= graph["pilot"]["groups"]):
                raise ValueError()
        check_derived_outputs(output, workflow, stage)
        for node in graph["nodes"]:
            if node["stage"] != stage:
                continue
            name = node["alias"]
            if not re.fullmatch("[a-zA-Z0-9][a-zA-Z0-9_.-]{0,63}", name):
                raise ValueError()
            record = json.loads(read_workflow_text(receipts / name, 16 * 1024 ** 2))
            status = record["status"]
            if node["delivery"] == "state":
                if status != "initialized":
                    raise ValueError()
            else:
                if status not in ("built", "reused") or not record["count"] > 0 or (pilot and status == "reused"):
                    raise ValueError()
                if node.get("manifest") and pilot and record["count"] > count:
                    raise DependencyError("预实验冻结清单超过抽样范围，请核对样本入口。")
                base = output / "derived"
                verify_file(base / (name + ".jsonl"), record["sha256"])
                folder = base / (name + ".files")
                for filename, expected in record["files"].items():
                    if (not re.fullmatch("[a-zA-Z0-9][a-zA-Z0-9_.-]{0,159}", filename)
                            or not stat.S_ISDIR(folder.lstat().st_mode)):
                        raise ValueError()
                    verify_file(folder / filename, expected)
            if not pilot:
                status = "reused" if reused and node["delivery"] != "state" else status
                dependency_event(name, status, record["count"], stage)
                action = {"initialized": "已初始化", "built": "生成并校验通过", "reused": "已复用并核验"}[status]
                print(f"[{stage}] {name} {action}。", flush=True)
    except (OSError, KeyError, TypeError, ValueError, AttributeError, RecursionError, WorkflowSetupError) as error:
        raise DependencyError(f"{stage} 阶段未通过 {name} 产物或步骤记录校验。{error}") from None
    return count


def pilot_workflow(workflow, base_argv):
    """Same code/arguments and data visibility. Never publish pilot metrics or checkpoints."""
    graph = workflow["dependencyPlan"]
    trial = private_directory(root / ".pilot")
    output = private_directory(trial / "output")
    src = shutil.copytree(source_dir, trial / "src")
    argv = [*base_argv[:-1], str(src / "experiment.py")]
    staged = workflow["plan"]["mode"] == "staged"
    steps = scoped_steps(workflow)[0] if staged else workflow["steps"]
    recent, metrics = deque(maxlen=18), deque(maxlen=1)
    manifest_hash, blocked = "", []
    dependency_event("@pilot", "running")
    print("开始隔离预实验，最多 3 组、10 个真实样本，沿用本轮时间预算，指标不计入正式结果。", flush=True)

    def capture(line):
        remember_metric(metrics, line)
        if metrics and not math.isfinite(json.loads(metrics[-1][7:])["value"]):
            metrics.clear()
        value = line.decode("utf8", "replace").strip()
        if value.startswith("Experiment blocked:"):
            blocked[:] = [value]
        elif value and not value.startswith(("METRIC ", "{", "PROGRESS ")):
            recent.append(value[:800])

    try:
        for step in steps:
            stage = step["id"]
            recent.clear()
            blocked.clear()
            data = scoped_inputs(trial, step["view"], step["datasets"]) if staged else data_dir
            args = resolved_arguments(step, data, manifest_hash)
            setup_dependencies(workflow, output, stage, manifest_hash, pilot=True)
            run([*argv, "--data-dir", str(data), "--output-dir", str(output), *args], src,
                consume=capture, quiet=True)
            count = verify_dependencies(workflow, output, stage, pilot=True)
            if stage == "freeze":
                manifest_hash = frozen_manifest_hash(output, workflow["plan"])
            elif manifest_hash and manifest_hash != frozen_manifest_hash(output, workflow["plan"]):
                raise DependencyError("预实验中冻结清单被改写。")
        if not metrics:
            raise DependencyError("未收到预实验评分指标，请检查推理、评分与 METRIC 输出。")
    except (RunDeadline, subprocess.TimeoutExpired):
        dependency_event("@pilot", "failed", stage=stage)
        raise
    except (subprocess.CalledProcessError, DependencyError, WorkflowSetupError, OSError) as error:
        dependency_event("@pilot", "failed", stage=stage)
        for line in recent:
            print("[预实验] " + line, flush=True)
        if getattr(error, "returncode", None) == 69 and blocked:
            print(blocked[0], flush=True)
            raise
        raise DependencyError(f"预实验 {stage} 失败，未启动正式实验。{error}") from None
    finally:
        environment.pop("RESEARCH_STEPS", None)
    dependency_event("@pilot", "passed", count)
    print(f"预实验通过，已验证 {count} 个样本。开始正式实验。", flush=True)


def execute_workflow(workflow, base_argv):
    plan, steps = workflow["plan"], workflow["steps"]
    keys = None
    store = private_directory(root.parent / ".research-workflows")
    if workflow.get("commonIdentity"):
        identity = "scoped:" + workflow["commonIdentity"]
        group = store / hashlib.sha256(identity.encode("utf-8")).hexdigest()
        legacy = None
        if (workflow["resume"] and not workflow.get("inputStages") and not os.path.lexists(group / "current")
                and not any(environment.get(key) for key in ("RESEARCH_EVALUATION_ROUTE", "RESEARCH_RESOURCE_BINDINGS"))):
            candidate = legacy_workflow_group(store, workflow)
            if os.path.lexists(candidate):
                private_directory(candidate, create=False)
                try:
                    current = read_workflow_text(candidate / "current", 32)
                except FileNotFoundError:
                    current = ""
                if re.fullmatch(r"[a-f0-9]{32}", current):
                    state = load_workflow_state(private_directory(candidate / current, create=False))
                    if state["completed"] < 3:
                        legacy = candidate
        if legacy:
            group = legacy
        else:
            steps, keys = scoped_steps(workflow)
    else:
        group = legacy_workflow_group(store, workflow)
    group = private_directory(group)
    lock_fd = os.open(group / ".lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    with os.fdopen(lock_fd, "rb") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise WorkflowSetupError("服务器上已有同一运行计划正在执行。请等该轮退出后继续验证。") from None
        work, state = workflow_workspace(group, workflow["resume"], keys)
        environment.update(state["runContext"])
        output = restore_workflow_output(work, state)
        result_dir.symlink_to(output, target_is_directory=True)
        report_output_directory(result_dir)
        inputs_dir = workflow_inputs(work) if keys is None else None
        prepared_views = {}
        if state["completed"] and frozen_manifest_hash(output, plan) != state["manifestHash"]:
            raise WorkflowSetupError("冻结清单已变化。请核对现有产物或从头执行。")
        for index, command in enumerate(steps, 1):
            step = command["id"]
            if keys is not None:
                view = command["view"]
                if view not in prepared_views:
                    prepared_views[view] = scoped_inputs(work, view, command["datasets"])
                inputs_dir = prepared_views[view]
            if index <= state["completed"]:
                verify_dependencies(workflow, output, step, reused=True)
                workflow_event(step, "reused")
                if step == "run":
                    for metric in state["metrics"]:
                        print(metric, flush=True)
                continue
            state = dict(state, dirty=True)
            save_workflow_state(work, state)
            workflow_event(step, "running")
            if step == "run":
                print("RESEARCH_GUIDED_RUN_BEGIN", flush=True)
            metrics = deque(maxlen=1000)
            try:
                args = resolved_arguments(command, inputs_dir, state["manifestHash"])
                setup_dependencies(workflow, output, step, state["manifestHash"], scope=keys[index-1] if keys else None)
                consume = (lambda line: remember_metric(metrics, line)) if step == "run" else None
                run([*base_argv, "--data-dir", str(inputs_dir), "--output-dir", str(output), *args],
                    source_dir, consume=consume,
                    hold_fds=(lock.fileno(),))
                verify_dependencies(workflow, output, step)
                state = commit_workflow_step(work, output, state, step, index, plan, metrics)
            except subprocess.CalledProcessError as error:
                workflow_event(step, "failed", error.returncode)
                raise
            except (RunDeadline, subprocess.TimeoutExpired):
                workflow_event(step, "failed", 124)
                raise
            except (OSError, WorkflowSetupError, DependencyError):
                workflow_event(step, "failed", 1)
                raise
            workflow_event(step, "completed", 0)
'''
