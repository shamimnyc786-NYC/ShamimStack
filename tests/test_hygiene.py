"""Tests for scripts/check_hygiene.py. Secret-like strings are assembled from
fragments so this file does not trip the checker it tests."""

import importlib.util
import re
import sys
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from unittest import mock

_SPEC = importlib.util.spec_from_file_location(
    "check_hygiene",
    Path(__file__).resolve().parent.parent / "scripts" / "check_hygiene.py",
)
hy = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = hy
_SPEC.loader.exec_module(hy)

PRIVATE = [re.compile(re.escape("Re" + "Moni"), re.IGNORECASE)]


class ScanTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        patcher = mock.patch.object(hy, "REPO", self.root)
        patcher.start()
        self.addCleanup(patcher.stop)

    def scan(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return hy._scan(path, PRIVATE)

    def rules(self, name, text):
        return {f.rule for f in self.scan(name, text)}

    def test_clean_file(self):
        self.assertEqual(self.rules("a.py", "x = 1\n"), set())

    def test_dashes(self):
        self.assertEqual(self.rules("a.md", "a " + chr(0x2014) + " b\n"), {"dash"})
        self.assertEqual(self.rules("a.md", "a " + chr(0x2013) + " b\n"), {"dash"})

    def test_secret_formats(self):
        samples = [
            "gh" + "p_" + "A" * 30,
            "github" + "_pat_" + "A" * 30,
            "h" + "f_" + "A" * 34,
            "sk" + "-ant-" + "A" * 30,
            "xo" + "xb-" + "1234567890-abc",
            "AI" + "za" + "A" * 35,
            "pass" + 'word = "' + "x" * 14 + '"',
        ]
        for sample in samples:
            self.assertIn("disclosure", self.rules("a.txt", sample + "\n"), sample)

    def test_hostnames_and_tailscale_addresses(self):
        host = "DESK" + "TOP-" + "AB12CD3"
        ip = "100." + "83." + "1." + "2"
        self.assertIn("disclosure", self.rules("a.md", f"host {host}\n"))
        self.assertIn("disclosure", self.rules("a.md", f"peer {ip}\n"))
        self.assertEqual(self.rules("a.md", "server 100.20.1.2\n"), set())

    def test_json_style_token_value(self):
        value = "a1b2c3d4" * 4
        line = '{"host": "x", "tok' + 'en": "' + value + '"}\n'
        self.assertIn("disclosure", self.rules("state.json", line))

    def test_short_or_placeholder_values_are_not_secrets(self):
        self.assertEqual(self.rules("a.py", 'password = "changeme"\n'), set())
        self.assertEqual(self.rules("a.py", "token = os.environ['T']\n"), set())

    def test_absolute_path_in_code_not_docs(self):
        line = 'p = "C:' + chr(92) + 'tools"\n'
        self.assertEqual(self.rules("a.py", line), {"abs-path"})
        self.assertEqual(self.rules("a.md", line), set())
        self.assertEqual(self.rules("a.py", line.rstrip() + "  # hygiene-ok\n"), set())

    def test_home_relative_paths(self):
        cases = {
            "a.py": [
                'p = Path.home() / "Tools"\n',
                'p = HOME / "Tools"\n',
                'p = os.path.join(_USER_HOME, "Tools")\n',
                'p = os.path.expanduser("~/Tools")\n',
            ],
            "a.ps1": [
                '$p = "$HOME' + chr(92) + 'Tools"\n',
                '$p = "$env:USERPROFILE' + chr(92) + 'Tools"\n',
            ],
        }
        for name, lines in cases.items():
            for line in lines:
                self.assertEqual(self.rules(name, line), {"home-path"}, line)

    def test_home_alone_is_fine(self):
        self.assertEqual(self.rules("a.py", "HOME = Path.home()\n"), set())
        self.assertEqual(self.rules("a.py", "p = HOME / config_name\n"), set())

    def test_private_name_case_insensitive_and_skipped_in_tests(self):
        word = "re" + "moni"
        self.assertEqual(self.rules("a.md", f"see {word} app\n"), {"private-name"})
        self.assertEqual(self.rules("tests/test_x.py", f"{word}\n"), set())

    def test_private_terms_from_environment(self):
        with mock.patch.dict("os.environ", {"HYGIENE_PRIVATE_TERMS": "zebra, quokka"}):
            terms = hy._private_terms()
        self.assertTrue(any(t.search("A QUOKKA") for t in terms))

    def test_finding_key_ignores_line_number_and_indent(self):
        a = hy.Finding("home-path", "a.py", 3, "  x = HOME / 'T'", "m")
        b = hy.Finding("home-path", "a.py", 90, "x = HOME / 'T'  ", "m")
        c = hy.Finding("home-path", "a.py", 3, "x = HOME / 'U'", "m")
        self.assertEqual(a.key, b.key)
        self.assertNotEqual(a.key, c.key)


class ArtifactTests(unittest.TestCase):
    def test_flags_tracked_artifacts(self):
        bad = [
            "mcp/tool.py.bak.2026",
            ".idea/misc.xml",
            "logs/app.log",
            "telemetry.db",
            ".env",
            "deploy/key.pem",
            ".claude/settings.local.json",
            "pkg/__pycache__/x.pyc",
        ]
        found = {f.path for f in hy._artifact_findings(bad)}
        self.assertEqual(found, set(bad))

    def test_allows_normal_files(self):
        ok = ["README.md", "scripts/check_hygiene.py", "src/heretic/main.py"]
        self.assertEqual(hy._artifact_findings(ok), [])


class BaselineTests(unittest.TestCase):
    def finding(self, text, rule="home-path"):
        return hy.Finding(rule, "a.py", 1, text, "m")

    def test_only_new_findings_fail(self):
        old, new = self.finding("old"), self.finding("new")
        baseline = Counter([old.key])
        fresh, accepted, stale = hy._split_by_baseline([old, new], baseline)
        self.assertEqual(fresh, [new])
        self.assertEqual(accepted, [old])
        self.assertEqual(stale, [])

    def test_fixed_findings_become_stale(self):
        gone = self.finding("gone")
        _, _, stale = hy._split_by_baseline([], Counter([gone.key]))
        self.assertEqual(stale, [gone.key])

    def test_duplicate_lines_need_duplicate_entries(self):
        dup = self.finding("same")
        fresh, accepted, _ = hy._split_by_baseline([dup, dup], Counter([dup.key]))
        self.assertEqual((len(fresh), len(accepted)), (1, 1))

    def test_hard_rules_ignore_the_baseline(self):
        dash = self.finding("x", rule="dash")
        fresh, _, _ = hy._split_by_baseline([dash], Counter([dash.key]))
        self.assertEqual(fresh, [dash])


if __name__ == "__main__":
    unittest.main()
