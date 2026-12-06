import ast
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# core/ decides and computes; it never touches sockets, processes, files or clocks at run time.
# `dataset` is the frozen data it reads once at import; jsonschema checks the response shape.
CORE_IMPORTS = {
    "__future__",
    "collections",
    "math",
    "random",
    "re",
    "statistics",
    "json",
    "jsonschema",
    "dataset",
    "core",
    ".",
}
CODE_PACKAGES = ("core", "service", "vehicle", "experiment", "analysis", "demo")


def imports(source: str) -> set:
    """Top-level module names a file imports. Relative imports appear as '.'."""
    found = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            found.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            found.add("." if node.level else (node.module or "").split(".")[0])
    return found


def package_imports(package: str) -> set:
    return set().union(
        *(imports(path.read_text(encoding="utf-8")) for path in (ROOT / package).rglob("*.py"))
    )


class ArchitectureTests(unittest.TestCase):
    def test_core_stays_pure(self):
        self.assertLessEqual(
            package_imports("core"),
            CORE_IMPORTS,
            "core/ must not do I/O; put it in service/, vehicle/ or experiment/.",
        )

    def test_vehicle_never_depends_on_the_llm_service(self):
        # The research premise: vehicle software never waits for the LLM. Keep it true in the code.
        self.assertFalse(package_imports("vehicle") & {"service", "experiment", "analysis"})

    def test_service_never_depends_on_vehicle_or_experiment(self):
        self.assertFalse(package_imports("service") & {"vehicle", "experiment", "analysis"})

    def test_analysis_only_reads_logs(self):
        self.assertFalse(package_imports("analysis") & {"service", "vehicle", "experiment"})

    def test_experiment_does_not_depend_on_demo(self):
        for package in CODE_PACKAGES:
            if package != "demo":
                self.assertNotIn("demo", package_imports(package))

    def test_import_check_sees_violations(self):
        self.assertEqual(
            imports("import socket\nfrom service.backends import x\nfrom . import y"),
            {"socket", "service", "."},
        )

    def test_python38_grammar(self):
        for package in CODE_PACKAGES + ("tests",):
            for path in (ROOT / package).rglob("*.py"):
                ast.parse(
                    path.read_text(encoding="utf-8"), filename=str(path), feature_version=(3, 8)
                )


if __name__ == "__main__":
    unittest.main()
