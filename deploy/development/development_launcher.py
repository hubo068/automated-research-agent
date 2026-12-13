"""Start a standalone development checkout with persistent, separate research state."""

from __future__ import annotations

import argparse
import json
import os
import runpy
import sys
import tempfile
from pathlib import Path


ROOT = Path(__file__).resolve().parent


def development_home():
    configured = os.environ.get("RESEARCH_DEVELOPMENT_HOME") or os.environ.get("LOCALAPPDATA")
    local = Path(configured).expanduser() if configured else Path.home() / "AppData" / "Local"
    return local.resolve() / "ResearchPlatformDevelopment"


def choose_workspace(explicit, preferences):
    if explicit is not None:
        return explicit.expanduser().resolve()
    try:
        prefs = json.loads(preferences.read_text(encoding="utf-8"))
        location = prefs.get("workspaceDir") if isinstance(prefs, dict) else None
        if isinstance(location, str) and Path(location).is_absolute():
            return Path(location).resolve()
    except (OSError, ValueError):
        pass
    if (ROOT / ".research-data" / "dev").is_dir():
        return ROOT
    return preferences.parent / "workspace"


def save_workspace(preferences, workspace):
    preferences.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix=".workspace-", suffix=".json", dir=preferences.parent)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as output:
            json.dump({"workspaceDir": str(workspace)}, output, ensure_ascii=False)
            output.write("\n")
        os.replace(temporary, preferences)
    finally:
        Path(temporary).unlink(missing_ok=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description="启动独立开发版科研工作台")
    parser.add_argument("--workspace-dir", type=Path, help="关联已有项目根目录，其 .research-data/dev 将被继续使用")
    parser.add_argument("--port", type=int, default=8792, help="本机开发端口，默认 8792")
    parser.add_argument("--no-open", action="store_true", help="不打开浏览器")
    parser.add_argument("--empty", action="store_true", help="新数据目录不加演示任务")
    args = parser.parse_args(argv)
    if not 0 <= args.port <= 65535:
        parser.error("端口须为 0 至 65535。")
    entry = ROOT / "server.py"
    if not entry.is_file():
        parser.error("缺少开发版 server.py，请重新完整解压。")
    preferences = development_home() / "workspace.json"
    try:
        workspace = choose_workspace(args.workspace_dir, preferences)
        research_root = (workspace / ".research-data").resolve()
        data = (research_root / "dev").resolve()
        if data.parent != research_root or data.name.lower() != "dev":
            raise ValueError("开发数据路径必须是 .research-data/dev，请核对符号链接或连接点。")
        save_workspace(preferences, workspace)
    except (OSError, ValueError, RuntimeError) as error:
        parser.exit(1, f"无法使用开发工作区。{error}\n")

    print(f"开发版代码 {ROOT}", flush=True)
    print(f"开发版数据 {data}", flush=True)
    print("按 Ctrl+C 停止当前开发版。", flush=True)
    arguments = [str(entry), "--port", str(args.port), "--data-dir", str(data)]
    if os.name == "nt":
        arguments.append("--remember-secrets")
    if not args.no_open:
        arguments.append("--open")
    if args.empty:
        arguments.append("--empty")

    # Embedded Windows Python omits the app directory from sys.path under its ._pth file.
    sys.path.insert(0, str(ROOT))
    sys.argv[:] = arguments
    runpy.run_path(str(entry), run_name="__main__")
    return 0


if __name__ == "__main__":
    sys.exit(main())
