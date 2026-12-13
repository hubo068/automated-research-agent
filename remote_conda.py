"""Read-only Conda inventory embedded in the SSH Python probe."""


CONDA_PROBE = r'''
import importlib.metadata as _conda_metadata
import json as _conda_json_module
import os as _conda_os
import re as _conda_re
import shutil as _conda_shutil
import subprocess as _conda_subprocess
import sys as _conda_sys
import tempfile as _conda_tempfile
import time as _conda_time


_CONDA_NAMES = ("conda", "miniconda3", "anaconda3", "miniforge3", "mambaforge", "micromamba")
_CONDA_PACKAGES = {
    "torch": ("torch", "pytorch"), "torchvision": ("torchvision",), "torchaudio": ("torchaudio",),
    "numpy": ("numpy",), "scipy": ("scipy",), "pandas": ("pandas",), "scikit-learn": ("scikit-learn",),
    "transformers": ("transformers",), "datasets": ("datasets",), "accelerate": ("accelerate",),
    "safetensors": ("safetensors",), "huggingface-hub": ("huggingface-hub", "huggingface_hub"),
    "sentence-transformers": ("sentence-transformers", "sentence_transformers"), "diffusers": ("diffusers",),
    "peft": ("peft",), "deepspeed": ("deepspeed",), "xformers": ("xformers",), "pillow": ("pillow",),
}
_CONDA_GPU_RECORDS = {"pytorch-cuda", "cudatoolkit"}
_CONDA_VERSION = _conda_re.compile(r"[a-zA-Z0-9][a-zA-Z0-9._+!~\-]{0,95}\Z")
_CONDA_PYTHON_VERSION = _conda_re.compile(r"([0-9]{1,2})\.([0-9]{1,2})\.[0-9]{1,3}(?:[a-zA-Z0-9.+-]*)\Z")
_CONDA_CONTROL = _conda_re.compile(r"[\x00-\x1f\x7f\ud800-\udfff]")
_CONDA_PYTHON_INFO = (
    "import json, platform, sys, sysconfig; "
    "print(json.dumps([platform.python_version(), sys.prefix, "
    "sysconfig.get_path('purelib'), sysconfig.get_path('platlib')]))"
)


class _CondaBudgetExpired(Exception):
    pass


def _conda_remaining(deadline):
    remaining = deadline - _conda_time.monotonic()
    if remaining <= 0:
        raise _CondaBudgetExpired()
    return remaining


def _conda_path(path):
    if isinstance(path, str) and 1 < len(path) <= 2200 and _conda_os.path.isabs(path) and not _CONDA_CONTROL.search(path):
        return _conda_os.path.normpath(path)
    return None


def _conda_command(argv, deadline, limit, *, environment=None, output_limit=512 * 1024):
    try:
        with _conda_tempfile.TemporaryFile() as output:
            result = _conda_subprocess.run(
                argv, stdin=_conda_subprocess.DEVNULL, stdout=output, stderr=_conda_subprocess.DEVNULL,
                env=environment, timeout=min(limit, _conda_remaining(deadline)), check=False,
            )
            if not result.returncode and output.tell() <= output_limit:
                output.seek(0)
                return _conda_json_module.load(output)
    except (OSError, ValueError, _conda_subprocess.TimeoutExpired, RecursionError):
        pass
    return None


def _conda_sources(project_dir, deadline):
    os = _conda_os
    env = os.environ
    home = os.path.expanduser("~")
    common = [os.path.join(home, name) for name in (".conda", *_CONDA_NAMES)]
    common.extend(os.path.join(root, name) for root in ("/opt", "/usr/local") for name in _CONDA_NAMES)
    common.extend((env.get("MAMBA_ROOT_PREFIX"), os.path.join(home, ".local", "share", "mamba")))
    project_conda = os.path.join(project_dir, ".conda") if project_dir else None

    executable = next((candidate for path in (
        env.get("CONDA_EXE"), _conda_shutil.which("conda"),
        *(os.path.join(root, "bin", "conda") for root in common if _conda_path(root)),
    ) if (candidate := _conda_path(path)) and os.path.isfile(candidate) and os.access(candidate, os.X_OK)), None)
    if executable:
        binary = os.path.realpath(executable)
        if os.path.basename(os.path.dirname(binary)) in {"bin", "condabin"}:
            common.insert(0, os.path.dirname(os.path.dirname(binary)))

    candidates = {}
    partial = False

    def add(path):
        nonlocal partial
        path = _conda_path(path)
        if path and path not in candidates:
            if len(candidates) >= 128:
                partial = True
                return
            candidates[path] = None

    add(env.get("CONDA_PREFIX"))
    add(_conda_sys.prefix)
    for index in range(1, 9):
        add(env.get("CONDA_PREFIX_" + str(index)))

    if executable:
        offline = dict(env, CONDA_OFFLINE="true", CONDA_NO_PLUGINS="true", CONDA_NUMBER_CHANNEL_NOTICES="0")
        listing = _conda_command([executable, "env", "list", "--json"], deadline, 2.0, environment=offline)
        if isinstance(listing, dict) and isinstance(listing.get("envs"), list):
            for path in listing["envs"][:128]:
                add(path)
            partial |= len(listing["envs"]) > 128
        else:
            partial = True

    try:
        with open(os.path.join(home, ".conda", "environments.txt"), "rb") as handle:
            data = handle.read(256 * 1024 + 1)
        partial |= len(data) > 256 * 1024
        entries = data[:256 * 1024].splitlines()
        for raw in entries[:128]:
            add(os.fsdecode(raw))
        partial |= len(entries) > 128
    except FileNotFoundError:
        pass
    except OSError:
        partial = True

    base_prefixes = set()
    for root in common:
        root = _conda_path(root)
        if root:
            add(root)
            base_prefixes.add(os.path.realpath(root))
    add(project_conda)
    roots = env.get("CONDA_ENVS_PATH", "").split(os.pathsep)
    partial |= len(roots) > 24
    roots = roots[:24] + [os.path.join(root, "envs") for root in (*common, project_conda) if _conda_path(root)]
    for root in dict.fromkeys(filter(None, map(_conda_path, roots))):
        _conda_remaining(deadline)
        try:
            with os.scandir(root) as children:
                for index, child in enumerate(children):
                    _conda_remaining(deadline)
                    if index >= 128 or len(candidates) >= 128:
                        partial = True
                        break
                    if not child.name.startswith(".") and child.is_dir():
                        add(child.path)
        except FileNotFoundError:
            pass
        except OSError:
            partial = True
    return candidates, base_prefixes, partial


def _conda_record_versions(meta_dir, needed, deadline):
    versions = {}
    partial = False
    os = _conda_os
    try:
        with os.scandir(meta_dir) as files:
            for index, entry in enumerate(files):
                _conda_remaining(deadline)
                if index >= 4096:
                    partial = True
                    break
                if not entry.name.endswith(".json"):
                    continue
                parts = entry.name[:-5].rsplit("-", 2)
                if len(parts) != 3 or parts[0] not in needed or not _CONDA_VERSION.fullmatch(parts[1]):
                    continue
                name, version, _ = parts
                try:
                    with open(entry.path, "rb") as handle:
                        data = handle.read(256 * 1024 + 1)
                    if len(data) > 256 * 1024:
                        # Conda's canonical record name also carries the installed version.
                        versions[name] = version
                        continue
                    record = _conda_json_module.loads(data)
                except (OSError, ValueError, RecursionError):
                    partial = True
                    continue
                if isinstance(record, dict) and record.get("name") == name and record.get("version") == version:
                    versions[name] = version
    except OSError:
        partial = True
    return versions, partial


def _conda_packages(prefix, meta_dir, info, deadline):
    os = _conda_os
    match = _CONDA_PYTHON_VERSION.fullmatch(info[0])
    if match is None:
        return {}, True
    minor = ".".join(match.groups())
    paths = []
    path_candidates = list(info[2:]) + [os.path.join(prefix, lib, "python" + minor, "site-packages")
                                       for lib in ("lib", "lib64")]
    for raw in path_candidates:
        path = _conda_path(raw)
        if path:
            path = os.path.realpath(path)
            if os.path.commonpath((prefix, path)) == prefix and os.path.isdir(path) and path not in paths:
                paths.append(path)

    packages = {}
    partial = False
    for name in _CONDA_PACKAGES:
        _conda_remaining(deadline)
        try:
            distribution = next(iter(_conda_metadata.Distribution.discover(name=name, path=paths)), None)
            version = distribution.version if distribution is not None else None
            if isinstance(version, str) and _CONDA_VERSION.fullmatch(version):
                packages[name] = version
        except (OSError, ValueError, UnicodeError):
            partial = True

    needed = {alias for name, aliases in _CONDA_PACKAGES.items() if name not in packages for alias in aliases}
    found, incomplete = _conda_record_versions(meta_dir, needed | _CONDA_GPU_RECORDS, deadline)
    partial |= incomplete
    for name, aliases in _CONDA_PACKAGES.items():
        if name not in packages:
            version = next((found[alias] for alias in aliases if alias in found), None)
            if version:
                packages[name] = version
    packages.update({name: found[name] for name in sorted(_CONDA_GPU_RECORDS) if name in found})
    return packages, partial


def collect_conda_environments(project_dir):
    """Report environments with their original executable paths and installed package metadata."""
    os = _conda_os
    deadline = _conda_time.monotonic() + 8.0
    rows = []
    payload_size = 0
    partial = False
    seen = set()
    try:
        candidates, base_prefixes, partial = _conda_sources(_conda_path(project_dir), deadline)
        for directory in candidates:
            _conda_remaining(deadline)
            prefix = _conda_path(os.path.realpath(directory))
            if not prefix or prefix in seen:
                continue
            seen.add(prefix)
            meta_dir = os.path.join(prefix, "conda-meta")
            if not os.path.isdir(meta_dir) or os.path.islink(meta_dir):
                continue
            binaries = [os.path.join(prefix, "bin", name) for name in ("python", "python3")]
            python = next((path for path in binaries if os.path.isfile(path) and os.access(path, os.X_OK)), None)
            if not python:
                continue
            if len(rows) >= 20:
                partial = True
                break

            info = _conda_command([python, "-I", "-S", "-B", "-c", _CONDA_PYTHON_INFO], deadline, 0.9,
                                  output_limit=32 * 1024)
            if not (isinstance(info, list) and len(info) == 4 and isinstance(info[0], str)
                    and _conda_path(info[1]) and os.path.realpath(info[1]) == prefix
                    and _CONDA_PYTHON_VERSION.fullmatch(info[0])):
                # Python 2 and very old Python 3 do not understand isolated mode.
                versions, incomplete = _conda_record_versions(meta_dir, {"python"}, deadline)
                match = _CONDA_PYTHON_VERSION.fullmatch(versions.get("python", ""))
                if not match or tuple(map(int, match.groups())) >= (3, 8):
                    partial = True
                    continue
                partial |= incomplete
                info = [versions["python"], prefix, None, None]

            python_release = _CONDA_PYTHON_VERSION.fullmatch(info[0])
            compatible = tuple(map(int, python_release.groups())) >= (3, 8)
            packages, incomplete = _conda_packages(prefix, meta_dir, info, deadline)
            partial |= incomplete
            row = {"name": "base" if prefix in base_prefixes else os.path.basename(prefix), "prefix": prefix,
                   "pythonExecutable": python, "pythonVersion": info[0], "packages": packages,
                   "compatible": compatible}
            size = len(_conda_json_module.dumps(row, ensure_ascii=True)) + 2
            if payload_size + size > 10500:
                partial = True
                continue
            payload_size += size
            rows.append(row)
    except _CondaBudgetExpired:
        partial = True
    return {"condaEnvironments": rows, "condaInventoryPartial": partial}
'''
