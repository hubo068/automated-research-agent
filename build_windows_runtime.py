"""Build an immutable, offline-capable Windows CPython runtime directory."""

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import sysconfig
from tempfile import NamedTemporaryFile, TemporaryDirectory
from urllib.error import URLError
from urllib.parse import unquote, urlsplit
from urllib.request import HTTPRedirectHandler, build_opener
from zipfile import BadZipFile, ZipFile


VERSION = "3.13.17"
PLATFORM = "win-amd64"
ARCHIVE_NAME = f"python-{VERSION}-embed-amd64.zip"
ARCHIVE_URL = f"https://www.python.org/ftp/python/{VERSION}/{ARCHIVE_NAME}"
ARCHIVE_SHA256 = "9e35319bffedab8b36ad44d8f377cb4f1733bcec257a0b6d04d94f01486ddb38"
PYPI_INDEX = "https://pypi.org/simple"
MARKER = "runtime-provenance.json"
REQUIREMENTS_FILES = ("requirements-ssh.txt", "requirements-submission.txt")
MAX_ARCHIVE_BYTES = 20 * 1024 * 1024
MAX_EXTRACTED_BYTES = 128 * 1024 * 1024
MAX_ARCHIVE_ENTRIES = 500
CHUNK = 1024 * 1024
REQUIRED_RUNTIME_FILES = {"python.exe", "python313.zip", "python313.dll", "python313._pth", "LICENSE.txt"}
REQUIREMENT = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*(?:\[[A-Za-z0-9._,-]+\])?(?:[<>=!~][A-Za-z0-9._<>=!~*+,-]+)?")
WINDOWS_DEVICE = re.compile(r"(?:con|prn|aux|nul|com[1-9¹²³]|lpt[1-9¹²³])(?:\.|$)", re.I)


class BuildError(RuntimeError):
    """A runtime could not be safely staged."""


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _sha256(path):
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def _verified_archive(cache, offline):
    archive = cache / ARCHIVE_NAME
    if archive.is_file():
        if archive.stat().st_size > MAX_ARCHIVE_BYTES or _sha256(archive) != ARCHIVE_SHA256:
            raise BuildError(f"缓存的 {ARCHIVE_NAME} 未通过 Python.org SHA-256 校验。")
        return archive
    if offline:
        raise BuildError(f"离线缓存缺少 {ARCHIVE_NAME}。")
    temporary = None
    try:
        opener = build_opener(_NoRedirect())
        with opener.open(ARCHIVE_URL, timeout=35) as response, NamedTemporaryFile(
                mode="wb", prefix=".python-archive-", suffix=".tmp", dir=cache, delete=False) as output:
            temporary = Path(output.name)
            digest = hashlib.sha256()
            size = 0
            while block := response.read(CHUNK):
                size += len(block)
                if size > MAX_ARCHIVE_BYTES:
                    raise BuildError("Python.org 运行时归档超出读取限制。")
                digest.update(block)
                output.write(block)
            if digest.hexdigest() != ARCHIVE_SHA256:
                raise BuildError("Python.org 运行时归档的 SHA-256 校验失败。")
        os.replace(temporary, archive)
        temporary = None
    except (OSError, URLError):
        raise BuildError("无法读取或保存 Python.org 运行时归档。") from None
    finally:
        if temporary:
            temporary.unlink(missing_ok=True)
    return archive


def _component(name):
    return (
        bool(name) and name not in {".", ".."} and not name.endswith((".", " "))
        and not WINDOWS_DEVICE.match(name) and not any(ord(ch) < 32 or ch in '<>:"\\|?*' for ch in name)
    )


def _extract_archive(archive, target):
    target.mkdir()
    found = set()
    extracted_bytes = 0
    with ZipFile(archive) as source:
        entries = source.infolist()
        if len(entries) > MAX_ARCHIVE_ENTRIES:
            raise BuildError("Python 运行时归档中的文件数量超出限制。")
        for item in entries:
            path = item.filename.removesuffix("/") if item.is_dir() else item.filename
            parts = path.split("/")
            kind = stat.S_IFMT(item.external_attr >> 16)
            if not all(map(_component, parts)) or kind not in (0, stat.S_IFDIR, stat.S_IFREG):
                raise BuildError("Python 运行时归档包含不受支持的路径或文件类型。")
            key = path.casefold()
            extracted_bytes += item.file_size
            if len(path) > 200 or key in found or extracted_bytes > MAX_EXTRACTED_BYTES:
                raise BuildError("Python 运行时归档包含重名文件或超出大小限制。")
            found.add(key)
            output = target.joinpath(*parts)
            if item.is_dir():
                output.mkdir(parents=True, exist_ok=True)
                continue
            output.parent.mkdir(parents=True, exist_ok=True)
            with source.open(item) as reader, output.open("xb") as writer:
                shutil.copyfileobj(reader, writer, CHUNK)
    if any(not (target / filename).is_file() for filename in REQUIRED_RUNTIME_FILES):
        raise BuildError("Python 运行时归档缺少必要组件或许可证。")


def _requirements(project):
    result = []
    for filename in REQUIREMENTS_FILES:
        source = project / filename
        if not source.is_file():
            raise BuildError("缺少项目依赖文件，请通过 --project-dir 指定科研平台目录。")
        lines = source.read_text(encoding="utf-8-sig").splitlines()
        for line in lines:
            spec = line.partition("#")[0].strip()
            if spec:
                if not REQUIREMENT.fullmatch(spec):
                    raise BuildError(f"{filename} 含有非 PyPI 包规格。")
                result.append(spec)
    return [*result, "pypdf"]


def _pip(*args):
    # Get package configuration from the explicit index/cache arguments only.
    env = {key: value for key, value in os.environ.items() if not key.upper().startswith("PIP_")}
    env.update(PIP_CONFIG_FILE=os.devnull)
    try:
        subprocess.run(
            [sys.executable, "-I", "-B", "-m", "pip", "--disable-pip-version-check", "--no-input", "--no-color", *args],
            check=True, env=env, timeout=600,
        )
    except (subprocess.SubprocessError, OSError):
        raise BuildError("pip 未能完成 Windows x64 wheel 操作，请核对构建输出和本地 wheel 缓存。") from None


def _install_wheels(wheels, requirements, target, report):
    _pip("install", "--only-binary=:all:", "--ignore-installed", "--no-compile",
         "--no-index", "--find-links", str(wheels), "--target", str(target), "--report", str(report), *requirements)
    info = json.loads(report.read_text(encoding="utf-8"))
    artifacts = []
    for item in info.get("install", []):
        meta = item["metadata"]
        origin = urlsplit(item["download_info"]["url"])
        name = Path(unquote(origin.path)).name
        wheel = wheels / name
        if origin.scheme != "file" or origin.netloc not in ("", "localhost") or not name.endswith(".whl") or not wheel.is_file():
            raise BuildError("pip 安装报告中包含未识别的本地 wheel 来源。")
        digest = _sha256(wheel)
        expected = item["download_info"].get("archive_info", {}).get("hashes", {}).get("sha256")
        if expected and expected.lower() != digest:
            raise BuildError("缓存中的 wheel 与 pip 安装报告的 SHA-256 不一致。")
        artifacts.append({"name": meta["name"], "version": meta["version"], "wheel": name, "sha256": digest})
    if not artifacts:
        raise BuildError("pip 安装报告未列出可验证的运行时包。")
    return str(info.get("pip_version", "")), sorted(artifacts, key=lambda row: row["name"].casefold())


def _clean_build_scripts(site):
    # pip-generated console entry points embed the builder's path; runtime uses imports.
    for directory in (site / "bin", site / "Scripts"):
        if not directory.is_dir():
            continue
        if directory.is_symlink() or directory.resolve().parent != site.resolve():
            raise BuildError("wheel 写入了无效的脚本目录。")
        for child in directory.iterdir():
            if not child.is_file() or child.is_symlink() or child.resolve().parent != directory.resolve():
                raise BuildError("wheel 写入了无效的脚本文件。")
            child.unlink()
        directory.rmdir()


def _smoke(runtime, scratch):
    smoke_source = (
        "import json, sys, sysconfig, paramiko, matplotlib, docx, PIL, pypdf, huggingface_hub;"
        "import matplotlib.backends.backend_agg;"
        "print(json.dumps({'version':sys.version.split()[0],'platform':sysconfig.get_platform()}))"
    )
    env = dict(os.environ, MPLCONFIGDIR=str(scratch / "matplotlib-cache"), MPLBACKEND="Agg")
    try:
        result = subprocess.run(
            [str(runtime / "python.exe"), "-X", "utf8", "-B", "-c", smoke_source], cwd=runtime,
            env=env, capture_output=True, encoding="utf-8", errors="replace", timeout=90, check=False,
        )
        if result.returncode:
            diagnostic = result.stderr.strip()[-2500:]
            raise BuildError(f"内嵌 Python 的依赖导入失败。\n{diagnostic}")
        details = json.loads(result.stdout.strip().splitlines()[-1])
    except (subprocess.SubprocessError, OSError, ValueError, IndexError):
        raise BuildError("内嵌 Python 无法启动或返回可识别的运行时信息。") from None
    if details.get("version") != VERSION or details.get("platform") != PLATFORM:
        raise BuildError("内嵌 Python 的版本或架构与期望不符。")


def build_runtime(output, cache, project, *, offline=False, refresh=False):
    if sys.implementation.name != "cpython" or sys.version_info[:2] != (3, 13) or sysconfig.get_platform() != PLATFORM:
        raise BuildError("请在 Windows x64 上使用带 pip 的常规 CPython 3.13 执行构建。")
    output = output.resolve()
    cache = cache.resolve()
    if output.exists() or output.is_symlink():
        raise BuildError("目标运行时目录已存在，请使用新的空路径。")
    if cache == output or cache.is_relative_to(output):
        raise BuildError("缓存目录必须在目标运行时目录之外。")
    requirements = _requirements(project)
    output.parent.mkdir(parents=True, exist_ok=True)
    cache.mkdir(parents=True, exist_ok=True)
    archive = _verified_archive(cache, offline)
    wheels = cache / "wheels"
    wheels.mkdir(exist_ok=True)
    have_wheels = any(wheels.glob("*.whl"))
    if offline and (refresh or not have_wheels):
        raise BuildError("离线构建需要事先下载完整的 Windows x64 wheel 缓存。")
    if refresh or not have_wheels:
        _pip("download", "--only-binary=:all:", "--index-url", PYPI_INDEX, "--dest", str(wheels), *requirements)
    with TemporaryDirectory(prefix=".research-runtime-", dir=output.parent) as directory:
        scratch = Path(directory).resolve()
        if scratch.parent != output.parent or not scratch.name.startswith(".research-runtime-"):
            raise BuildError("无法确认构建临时目录。")
        runtime = scratch / "runtime"
        _extract_archive(archive, runtime)
        (runtime / "python313._pth").write_text(
            "python313.zip\n.\nLib\\site-packages\nimport site\n", encoding="ascii", newline="\r\n"
        )
        site = runtime / "Lib" / "site-packages"
        site.mkdir(parents=True)
        pip_version, packages = _install_wheels(wheels, requirements, site, scratch / "install-report.json")
        _clean_build_scripts(site)
        _smoke(runtime, scratch)
        if any(runtime.rglob("*.pyc")) or any(runtime.rglob("__pycache__")):
            raise BuildError("运行时包含意外生成的字节码文件。")
        (runtime / MARKER).write_text(
            json.dumps({
                "schema": 1, "pythonVersion": VERSION, "platform": PLATFORM,
                "archive": ARCHIVE_NAME, "archiveUrl": ARCHIVE_URL, "archiveSha256": ARCHIVE_SHA256,
                "wheelIndex": PYPI_INDEX, "pipVersion": pip_version, "requirements": requirements, "packages": packages,
                "builtAt": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8",
        )
        # On Windows rename fails if another builder has already published this exact path.
        runtime.rename(output)
    return output


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="new runtime folder")
    parser.add_argument("--cache", type=Path, required=True, help="Python ZIP and wheels cache folder")
    parser.add_argument("--project-dir", type=Path, default=Path.cwd(), help="directory containing project requirements")
    flags = parser.add_mutually_exclusive_group()
    flags.add_argument("--offline", action="store_true", help="use only the cached ZIP and wheels")
    flags.add_argument("--refresh-wheels", action="store_true", help="refresh wheel resolution from PyPI")
    args = parser.parse_args(argv)
    try:
        runtime = build_runtime(args.output, args.cache, args.project_dir, offline=args.offline, refresh=args.refresh_wheels)
    except (BuildError, OSError, BadZipFile, ValueError, KeyError, TypeError) as error:
        parser.exit(1, f"Windows 运行时构建失败。{error}\n")
    print(runtime)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
