"""Structural regression checks for the Solo Stack Colab initializer notebook."""

import ast
import json
import unittest
from pathlib import Path


class TestSoloStackNotebook(unittest.TestCase):
    def test_colab_preflight_keeps_solo_stack_tts_edge_only(self):
        repository_root = Path(__file__).resolve().parents[1]
        notebook_path = repository_root / "docs" / "MoneyPrinterTurbo.ipynb"
        notebook = json.loads(notebook_path.read_text(encoding="utf-8"))
        preflight_source = "".join(notebook["cells"][4]["source"])

        self.assertIn(
            'if not solo_stack_policy.is_free_edge_voice(ui_settings.get("voice_name", "")):',
            preflight_source,
        )
        self.assertIn(
            'ui_settings["tts_server"] = "azure-tts-v1"',
            preflight_source,
        )
        self.assertIn(
            'solo_stack_policy.validate_tts_voice(ui_settings["voice_name"])',
            preflight_source,
        )

    def test_every_code_cell_contains_compilable_python(self):
        repository_root = Path(__file__).resolve().parents[1]
        notebook_path = repository_root / "docs" / "MoneyPrinterTurbo.ipynb"
        notebook = json.loads(notebook_path.read_text(encoding="utf-8"))

        code_cells = [
            (index, cell)
            for index, cell in enumerate(notebook.get("cells", []))
            if isinstance(cell, dict) and cell.get("cell_type") == "code"
        ]
        self.assertTrue(code_cells, "Notebook must contain executable code cells.")

        for index, cell in code_cells:
            source = cell.get("source", "")
            if isinstance(source, list):
                self.assertTrue(
                    all(isinstance(line, str) for line in source),
                    f"Notebook cell {index} contains a non-string source entry.",
                )
                source = "".join(source)
            self.assertIsInstance(source, str)
            self.assertTrue(
                source.strip(),
                f"Notebook code cell {index} must not be empty.",
            )
            try:
                tree = ast.parse(source, filename=f"{notebook_path}:cell-{index}")
                compile(tree, f"{notebook_path}:cell-{index}", "exec")
                # The initializer executes these embedded Python programs in
                # subprocesses; compiling only the outer notebook cell would
                # leave syntax errors inside the strings undetected.
                for node in ast.walk(tree):
                    if not isinstance(node, ast.Assign):
                        continue
                    names = {
                        target.id
                        for target in node.targets
                        if isinstance(target, ast.Name)
                    }
                    if not names.intersection({"preflight_script", "download_code"}):
                        continue
                    if isinstance(node.value, ast.Constant) and isinstance(
                        node.value.value, str
                    ):
                        compile(
                            node.value.value,
                            f"{notebook_path}:cell-{index}:{next(iter(names))}",
                            "exec",
                        )
            except SyntaxError as exc:
                self.fail(
                    f"Notebook code cell or embedded script {index} is not valid Python: "
                    f"{exc.msg} at line {exc.lineno}"
                )


if __name__ == "__main__":
    unittest.main()
