"""Build an offline Windows x64 ZIP for the standalone development workstation."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import runpy
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from build_integration_bundle import PAYLOAD, release_version


ROOT = Path(__file__).resolve().parent
ASSETS = ROOT / "deploy" / "development"
PACKAGE_FILES = ("development_launcher.py", "start-development.cmd", "开发版使用说明.txt")


def _digest(source):
    digest = hashlib.sha256()
    for chunk in iter(lambda: source.read(1024 * 1024), b""):
        digest.update(chunk)
    return digest.hexdigest()


def build_bundle(version, output, runtime, source=ROOT):
    try:
        display_version = release_version(version, source, display=True)
    except FileNotFoundError:
        if source == ROOT:
            raise
        display_version = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    version = display_version.partition("（")[0]
    if not (runtime / "python.exe").is_file() or not (runtime / "runtime-provenance.json").is_file():
        raise ValueError("请提供已准备好的 Windows x64 嵌入式 Python 及依赖。")

    # The integration builder maintains the shared explicit source allowlist.
    common = PAYLOAD if source == ROOT else runpy.run_path(str(source / "build_integration_bundle.py"))["PAYLOAD"]
    files = {name: (source / name).read_bytes() for name in common if name != "VERSION"}
    files["VERSION"] = (display_version + "\n").encode("utf-8")
    files.update({name: (ASSETS / name).read_bytes() for name in PACKAGE_FILES})
    files["启动开发版.cmd"] = files["start-development.cmd"]
    for name, contents in files.items():
        if name.endswith(".py"):
            compile(contents, name, "exec")
    checksums = {name: hashlib.sha256(contents).hexdigest() for name, contents in files.items()}
    runtime_files = {}
    for path in sorted(runtime.rglob("*")):
        if path.is_symlink():
            raise ValueError(f"运行环境包含符号链接 {path.name}")
        if path.is_file() and "__pycache__" not in path.parts and path.suffix != ".pyc":
            name = "runtime/" + path.relative_to(runtime).as_posix()
            with path.open("rb") as body:
                checksums[name] = _digest(body)
            runtime_files[name] = path
    manifest = {"version": version, "edition": "development", "files": checksums}
    output.mkdir(parents=True, exist_ok=True)
    destination = output / f"research-platform-development-{version}-offline-x64.zip"
    if destination.exists():
        raise ValueError("同版本开发包已存在，请使用新的版本号。")
    temporary = tempfile.NamedTemporaryFile(prefix=".dev-bundle-", suffix=".tmp", dir=output, delete=False)
    staged = Path(temporary.name)
    try:
        with temporary, ZipFile(temporary, "w", compression=ZIP_DEFLATED, compresslevel=6) as archive:
            archive.writestr("release.json", json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
            for name, contents in files.items():
                archive.writestr(name, contents)
            for name, path in runtime_files.items():
                archive.write(path, name)
        with ZipFile(staged) as archive:
            if invalid := archive.testzip():
                raise OSError(f"打包校验失败 {invalid}")
            for name, expected in checksums.items():
                with archive.open(name) as contents:
                    if _digest(contents) != expected:
                        raise OSError(f"打包过程中源文件发生变化 {name}")
        os.replace(staged, destination)
    finally:
        staged.unlink(missing_ok=True)
    return destination


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", help="覆盖源项目 VERSION，可附加全角括号中的累计次数")
    parser.add_argument("--source", type=Path, default=ROOT, help="现有科研工作台项目根目录")
    parser.add_argument("--output", type=Path, default=ROOT / "dist")
    parser.add_argument("--runtime", type=Path, required=True, help="已验证的 Windows x64 嵌入式运行环境")
    args = parser.parse_args()
    try:
        output = build_bundle(args.version, args.output.resolve(), args.runtime.resolve(), args.source.resolve())
    except (OSError, ValueError, SyntaxError) as error:
        parser.exit(1, f"开发包生成失败。{error}\n")
    print(output)


if __name__ == "__main__":
    main()
