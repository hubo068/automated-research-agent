import ast
import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from remote_conda import CONDA_PROBE


class RemoteCondaTests(unittest.TestCase):
    def setUp(self):
        self.namespace = {}
        exec(CONDA_PROBE, self.namespace)
        temporary = tempfile.TemporaryDirectory(prefix=".conda-inventory-", dir=Path.cwd())
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.home = self.root / "home"
        self.home.mkdir()
        self.commands = []
        self.listed = []
        self.py_versions = {}
        self.namespace["_conda_sys"] = SimpleNamespace(prefix=str(self.root / "system"))
        self.namespace["_conda_command"] = self.command

    def make_env(self, prefix, version="3.11.9"):
        python = prefix / "bin" / "python"
        python.parent.mkdir(parents=True)
        python.write_text("fixture", encoding="utf-8")
        python.chmod(0o700)
        (prefix / "conda-meta").mkdir()
        self.py_versions[str(python)] = version
        site_packages = prefix / "lib" / ("python" + version.rsplit(".", 1)[0]) / "site-packages"
        site_packages.mkdir(parents=True)
        return python, site_packages

    def command(self, argv, _deadline, _limit, **options):
        self.commands.append(argv)
        if argv[1:] == ["env", "list", "--json"]:
            self.assertEqual(options["environment"]["CONDA_OFFLINE"], "true")
            return {"envs": self.listed}
        self.assertEqual(argv[1:5], ["-I", "-S", "-B", "-c"])
        version = self.py_versions.get(argv[0])
        return [version, str(Path(argv[0]).parent.parent), None, None] if version else None

    def inventory(self, **environment):
        values = dict(HOME=str(self.home), USERPROFILE=str(self.home), PATH=str(self.root), **environment)
        with patch.dict(os.environ, values, clear=True):
            return self.namespace["collect_conda_environments"](str(self.root / "project"))

    @staticmethod
    def record(prefix, name, version):
        record = {"name": name, "version": version, "build": "fixture_0"}
        (prefix / "conda-meta" / f"{name}-{version}-fixture_0.json").write_text(json.dumps(record), encoding="utf-8")

    def test_inventory_combines_cli_registry_active_and_custom_roots(self):
        ast.parse(CONDA_PROBE, feature_version=(3, 8))
        active = self.root / "active"
        python, site = self.make_env(active)
        distribution = site / "torch-2.5.1+cu124.dist-info"
        distribution.mkdir()
        (distribution / "METADATA").write_text("Name: torch\nVersion: 2.5.1+cu124\n", encoding="utf-8")
        self.record(active, "pytorch", "2.4.0")
        self.record(active, "pytorch-cuda", "12.4")
        self.record(active, "cudatoolkit", "11.8.0")
        self.record(active, "transformers", "4.49.0")
        registered = self.root / "registered"
        self.make_env(registered, "3.7.12")
        custom = self.root / "user-envs" / "custom"
        self.make_env(custom)
        project = self.root / "project" / ".conda"
        self.make_env(project)
        listed = self.root / "cli-env"
        self.make_env(listed)
        self.listed = [str(listed), str(active)]
        registry = self.home / ".conda" / "environments.txt"
        registry.parent.mkdir()
        registry.write_text(f"{active}\n{registered}\n", encoding="utf-8")
        conda = self.root / "conda-cli"
        conda.write_text("fixture", encoding="utf-8")
        conda.chmod(0o700)

        facts = self.inventory(CONDA_EXE=str(conda), CONDA_PREFIX=str(active), CONDA_ENVS_PATH=str(custom.parent))
        rows = {row["prefix"]: row for row in facts["condaEnvironments"]}
        self.assertEqual(set(rows), set(map(str, (active, registered, custom, project, listed))))
        self.assertEqual(rows[str(active)]["pythonExecutable"], str(python))
        self.assertEqual(rows[str(active)]["packages"], {"torch": "2.5.1+cu124", "pytorch-cuda": "12.4",
                                                          "cudatoolkit": "11.8.0", "transformers": "4.49.0"})
        self.assertTrue(rows[str(active)]["compatible"])
        self.assertFalse(rows[str(registered)]["compatible"])
        self.assertEqual(rows[str(project)]["name"], ".conda")
        self.assertFalse(facts["condaInventoryPartial"])

    def test_bounds_inventory_and_rejects_mismatched_interpreter_prefix(self):
        parent = self.root / "envs"
        ignored, _ = self.make_env(self.root / "wrong-prefix")
        ordinary = parent / "not-conda"
        self.make_env(ordinary)
        (ordinary / "conda-meta").rmdir()
        for index in range(21):
            self.make_env(parent / f"env-{index}")
        verify = self.namespace["_conda_command"]

        def command(argv, *args, **options):
            if argv[0] == str(ignored):
                return ["3.11.9", str(self.root / "system"), None, None]
            return verify(argv, *args, **options)

        self.namespace["_conda_command"] = command
        facts = self.inventory(CONDA_PREFIX=str(ignored.parent.parent), CONDA_ENVS_PATH=str(parent))
        self.assertTrue(facts["condaInventoryPartial"])
        self.assertEqual(len(facts["condaEnvironments"]), 20)
        self.assertTrue(all(row["prefix"].startswith(str(parent)) for row in facts["condaEnvironments"]))
        self.assertNotIn(str(ordinary), {row["prefix"] for row in facts["condaEnvironments"]})


if __name__ == "__main__":
    unittest.main()
