"""Run both airPLS routes through an isolated instance of the workbench HTTP API."""

import json
import secrets
import sys
import threading
import time
from http.cookiejar import CookieJar
from importlib.metadata import version
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import HTTPCookieProcessor, ProxyHandler, Request, build_opener


HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[1]
sys.path.insert(0, str(PROJECT))

from server import Handler, LocalHTTPServer, Workspace


PAPER = "https://pubs.rsc.org/en/content/articlehtml/2010/an/b922045c"
REPOSITORY = "https://github.com/zmzhang/airPLS"
COMMIT = "8a2f69d994745cbbc2d8fad1119c403d2fb2ce57"
AUTHOR_CODE = f"{REPOSITORY}/blob/{COMMIT}/airPLS.py"
MANUSCRIPT = f"https://raw.githubusercontent.com/zmzhang/airPLS/{COMMIT}/airPLS_manuscript.pdf"
DATA = {
    "name": "p1p2.mat",
    "url": f"https://raw.githubusercontent.com/zmzhang/airPLS/{COMMIT}/p1p2.mat",
    "sha256": "2d2b0edf565d956a18420db3ffe6af90b7e7cc63f44399c365f8561be643fe8b",
    "phase": "shared",
}
PLAN = {
    "action": "plan", "seeds": [11, 29, 47], "split": "p1-validation-p2-formal",
    "interactions": [["smoothness", "difference_order"]], "maxRuns": 36,
}


def evidence(kind, locator, description, value=None, scope="target"):
    return {"kind": kind, "locator": locator, "excerpt": description, "value": value, "scope": scope}


def parameter_records(mode):
    common = [
        {
            "id": "smoothness", "label": "平滑系数 λ", "status": "inferred", "impact": "high",
            "evidence": [evidence("paper", PAPER + "，表 2 脚注 c", "原文模拟实验设为 10。",
                                  10, "related")],
            "candidates": [
                {"value": 10, "reason": "表 2 的模拟试验设置，作为本试验的锚点。"},
                {"value": 100, "reason": "依正文调参讨论，在对数尺度增加一个数量级。"},
                {"value": 1000, "reason": "在对数尺度再增加一个数量级，检查更强平滑。"},
            ],
        },
        {
            "id": "difference_order", "label": "差分阶数", "status": "inferred", "impact": "high",
            "evidence": [evidence("paper", PAPER + "，式 (2)、(8) 及式 (2) 后正文",
                                  "公式用一阶差分说明算法，正文也提到二阶差分；表 2 未说明该选择。",
                                  1, "related")],
            "candidates": [
                {"value": 1, "reason": "论文式 (8) 中写出一阶差分。"},
                {"value": 2, "reason": "式 (2) 后正文讨论二阶差分。"},
            ],
        },
        {
            "id": "stop_ratio", "label": "停止阈值系数", "status": "verified", "impact": "high",
            "value": 0.001, "evidence": [evidence("paper", PAPER + "，式 (10)",
                                                  "负残差的绝对和降到信号绝对和乘以该系数时停止。", 0.001)],
        },
    ]
    if mode == "github":
        common[0]["evidence"].append(evidence("repository_code", AUTHOR_CODE + "#L59",
                                              "这一版本的 Python 函数默认值，与表 2 实验设置适用范围不同。",
                                              100, "related"))
        return common + [
            {"id": "iteration_limit", "label": "最大迭代次数", "status": "verified", "impact": "low", "value": 15,
             "evidence": [evidence("repository_code", AUTHOR_CODE + "#L59", "固定版本的函数默认上限。", 15)]},
            {"id": "endpoint_weighting", "label": "端点权重", "status": "verified", "impact": "high",
             "value": "author_override", "evidence": [evidence("repository_code", AUTHOR_CODE + "#L82-L83",
                                                              "函数对两个端点另外赋权。", "author_override")]},
        ]
    return common + [
        {"id": "iteration_limit", "label": "最大迭代次数", "status": "unknown", "impact": "high",
         "evidence": [evidence("paper", PAPER + "，式 (10) 前正文", "正文有最大迭代次数限制，未给表 2 的具体上限。")],
         "candidates": [{"value": 15, "reason": "本验证在执行前约定的上限。"}]},
        {"id": "endpoint_weighting", "label": "端点权重", "status": "inferred", "impact": "high",
         "evidence": [evidence("paper", PAPER + "，式 (9)", "按公式对所有位置应用同一残差规则，正文没有端点例外。")],
         "candidates": [{"value": "paper_equation", "reason": "按纸面公式独立实现。"}]},
    ]


def read_adapter(mode):
    return "\n\n".join((HERE / f"airpls_{name}.py").read_text(encoding="utf-8") for name in ("common", mode))


def wait_for_task(task_state, label, complete):
    deadline = time.monotonic() + 240
    while time.monotonic() < deadline:
        task = task_state()
        reproduction = task["reproduction"]
        if task["status"] in {"stopped", "failed"} or reproduction.get("error"):
            raise RuntimeError(f"{label} failed: {reproduction.get('error') or task['status']}")
        if complete(reproduction) and task["status"] not in {"queued", "planning", "running"}:
            return reproduction
        time.sleep(0.25)
    raise TimeoutError(f"{label} did not complete within four minutes")


def validate_route(request, mode):
    task_id = request("/api/tasks", {
        "workflow": "reproduction", "title": f"airPLS {mode} validation", "budgetMinutes": 3,
        "papers": [{"url": MANUSCRIPT, "title": "Baseline correction using adaptive iteratively reweighted penalized least squares"}],
        "reproduction": {
            "mode": mode, "source": PAPER, "target": "表 2 方法的附加漂移恢复检验（公开示例信号）",
            "repository": REPOSITORY if mode == "github" else "", "revision": COMMIT if mode == "github" else "",
            "metric": "附加漂移 RMSE", "direction": "min", "tolerance": 0, "minEffect": 0,
        },
    }, expected=201)["id"]
    print(f"{mode}: {task_id}", flush=True)

    def state():
        return next(task for task in request(f"/api/state?taskId={task_id}")["tasks"] if task["id"] == task_id)

    def action(body, expected=200):
        return request(f"/api/tasks/{task_id}/reproduction", body, expected=expected)

    repo_files = ["airPLS.py"] if mode == "github" else []
    action({"action": "analyse", "repoFiles": repo_files})
    materials = wait_for_task(state, "material collection", lambda item: bool(item.get("materials")))["materials"]
    upstream_sources = [row for row in materials["sources"] if row["kind"] == "repository_code"]
    manuscript_sources = [row for row in materials["sources"] if row["kind"] == "paper" and row["source"] == MANUSCRIPT]
    if bool(upstream_sources) != (mode == "github") or not manuscript_sources:
        raise RuntimeError(f"Unexpected {mode} evidence sources: {materials}")
    action({"action": "adapter", "source": read_adapter(mode), "assets": [DATA],
            "repoFiles": repo_files})
    action({"action": "evidence", "parameters": parameter_records(mode)})
    action(PLAN, expected=400)
    action({"action": "run", "phase": "formal"}, expected=400)
    decisions = [
        ("smoothness", 10, True, "表 2 给出锚点；该数据上按指定对数阶梯完整比较。"),
        ("difference_order", 1, True, "以式 (8) 为锚点，并同时运行正文说明的二阶差分。"),
    ]
    if mode == "paper":
        decisions += [
            ("iteration_limit", 15, False, "采用示例预定的计算上限，原试验设置仍未核实。"),
            ("endpoint_weighting", "paper_equation", False, "按公开式 (9) 对所有位置作统一处理。"),
        ]
    for parameter, value, vary, reason in decisions:
        action({"action": "decide", "id": parameter, "value": value, "vary": vary, "reason": reason})
    action(PLAN)
    planned = state()["reproduction"]["plan"]
    if len(planned["trials"]) != 18:
        raise RuntimeError("Expected six parameter combinations and three paired seeds")
    action({"action": "freeze"}, expected=400)
    action({"action": "run", "phase": "validation"})
    wait_for_task(state, "validation", lambda item: len(item["validationResults"]) == 18)
    print(f"{mode}: validation completed", flush=True)
    action({"action": "run", "phase": "formal"}, expected=400)
    action({"action": "freeze", "reviewReason": "保留全部六个预定组合做 p2 正式评估。"})
    action({"action": "run", "phase": "formal"})
    completed = wait_for_task(state, "formal", lambda item: len(item["formalResults"]) == 18)
    report = completed["report"]
    if report["status"] != "complete" or report["planned"] != 18 or not completed["frozen"]:
        raise RuntimeError(f"Unexpected {mode} report: {report}")
    binding = completed["frozen"]["binding"]
    paths = {file["path"]: file["sha256"] for file in binding["files"]}
    if paths.get("assets/p1p2.mat") != DATA["sha256"] or ("repo/airPLS.py" in paths) != (mode == "github"):
        raise RuntimeError(f"Unexpected {mode} artifact binding: {paths}")
    print(f"{mode}: formal completed, {report['conclusion']}", flush=True)
    return {"taskId": task_id, "materials": materials, "frozen": completed["frozen"], "report": report,
            "validationResults": completed["validationResults"], "formalResults": completed["formalResults"]}


def main():
    output = PROJECT / ".research-data" / f"airpls-validation-{secrets.token_hex(5)}"
    output.mkdir(parents=True)
    workspace = Workspace(output, seed_demo=False)
    with LocalHTTPServer(("127.0.0.1", 0), Handler) as server:
        server.workspace = workspace
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        opener = build_opener(ProxyHandler({}), HTTPCookieProcessor(CookieJar()))

        def request(path, data=None, expected=200):
            payload = None if data is None else json.dumps(data, ensure_ascii=False).encode("utf-8")
            req = Request(f"http://127.0.0.1:{server.server_port}{path}", payload,
                          headers={"Content-Type": "application/json"})
            try:
                response = opener.open(req, timeout=20)
            except HTTPError as exc:
                response = exc
            with response:
                body = json.load(response)
                if response.status != expected:
                    raise RuntimeError(f"{path} returned HTTP {response.status}, expected {expected}: {body}")
                return body

        try:
            request("/api/auth/setup", {"username": "replay-validation", "password": secrets.token_urlsafe(24)})
            results = {mode: validate_route(request, mode) for mode in ("paper", "github")}
            results["dependencies"] = {name: version(name) for name in ("numpy", "scipy", "pypdf")}
            destination = output / "airpls-results.json"
            destination.write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")
            print(f"Evidence report: {destination}", flush=True)
        finally:
            server.shutdown()
            thread.join(timeout=5)
            workspace.close()


if __name__ == "__main__":
    main()
