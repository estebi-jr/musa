"""Cuidados del proyecto: sin ventanas negras, sin archivos perdidos y con el crédito a la vista."""

import ast
import re
import unittest
from pathlib import Path
from unittest import mock

from app.api import Api

ROOT = Path(__file__).parent.parent
WEB = ROOT / "app" / "web"


class TestProject(unittest.TestCase):
    def test_programs_never_open_a_console(self):
        checked = 0
        for path in [*(ROOT / "app").glob("*.py"), ROOT / "musa.py"]:
            source = path.read_text(encoding="utf-8")
            for node in ast.walk(ast.parse(source)):
                if isinstance(node, ast.Call) and re.fullmatch(r"subprocess\.(run|Popen|call|check_output|check_call)", ast.unparse(node.func)):
                    checked += 1
                    self.assertIn("hidden_subprocess_kwargs()", ast.unparse(node), f"{path.name}:{node.lineno}")
        self.assertGreater(checked, 0)

    def test_interface_only_uses_icons_and_files_that_exist(self):
        symbols = set(re.findall(r'<symbol id="([^"]+)"', (WEB / "icons.svg").read_text(encoding="utf-8")))
        script, style = ((WEB / f).read_text(encoding="utf-8") for f in ("app.js", "style.css"))
        used = set(re.findall(r'(?:icon|iconButton)\("([^"]+)"', script)) | set(re.findall(r'ico: "([^"]+)"', script))
        self.assertEqual(used - symbols, set())
        for name in re.findall(r"url\(([\w.-]+)\)", style):
            self.assertTrue((WEB / name).is_file(), name)

    def test_credit_opens_the_author_page(self):
        with mock.patch("app.api.webbrowser.open") as browser:
            Api().do_open("author")
        browser.assert_called_once_with("https://estebi-jr.github.io/")


if __name__ == "__main__":
    unittest.main()
