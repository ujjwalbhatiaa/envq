import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import envq  # noqa: E402

# Every value below is an obviously fake fixture, not a real credential.
SAMPLE = """\
# a comment
APP_NAME=demo-app
export DEBUG=true
FAKE_API_KEY=fake-key-for-tests-only
EMPTY_ONE=
QUOTED="hello world"
SINGLE='single quoted'
WITH_COMMENT=value # trailing note
"""

MESSY = """\
APP_NAME=demo-app
APP_NAME=demo-app-2
lower_case=oops
BROKEN LINE WITHOUT EQUALS
9BAD=nope
TODO_KEY=changeme
SPACED=two words here
EMPTY=
"""


def kinds(parsed):
    return [issue["kind"] for issue in parsed.issues]


class TestParse(unittest.TestCase):
    def test_basic_pairs(self):
        parsed = envq.parse_text(SAMPLE)
        self.assertEqual(parsed.values["APP_NAME"], "demo-app")
        self.assertEqual(parsed.values["DEBUG"], "true")

    def test_comments_and_blanks_ignored(self):
        parsed = envq.parse_text("# hi\n\nA=1\n")
        self.assertEqual(list(parsed.values), ["A"])

    def test_export_prefix(self):
        parsed = envq.parse_text("export A=1\n")
        self.assertEqual(parsed.values, {"A": "1"})

    def test_double_quoted_spaces_kept(self):
        parsed = envq.parse_text(SAMPLE)
        self.assertEqual(parsed.values["QUOTED"], "hello world")
        self.assertNotIn("unquoted-spaces", kinds(parsed))

    def test_single_quoted(self):
        parsed = envq.parse_text(SAMPLE)
        self.assertEqual(parsed.values["SINGLE"], "single quoted")

    def test_double_quote_escapes(self):
        parsed = envq.parse_text('A="line1\\nline2"\n')
        self.assertEqual(parsed.values["A"], "line1\nline2")

    def test_inline_comment_stripped(self):
        parsed = envq.parse_text(SAMPLE)
        self.assertEqual(parsed.values["WITH_COMMENT"], "value")

    def test_hash_inside_quotes_kept(self):
        parsed = envq.parse_text('A="not # a comment"\n')
        self.assertEqual(parsed.values["A"], "not # a comment")

    def test_equals_inside_value(self):
        parsed = envq.parse_text("A=b=c=d\n")
        self.assertEqual(parsed.values["A"], "b=c=d")

    def test_empty_value_recorded(self):
        parsed = envq.parse_text(SAMPLE)
        self.assertEqual(parsed.values["EMPTY_ONE"], "")
        self.assertIn("empty", kinds(parsed))


class TestLint(unittest.TestCase):
    def test_duplicate_flagged_last_wins(self):
        parsed = envq.parse_text(MESSY)
        self.assertIn("duplicate", kinds(parsed))
        self.assertEqual(parsed.values["APP_NAME"], "demo-app-2")

    def test_missing_equals_flagged(self):
        self.assertIn("missing-equals", kinds(envq.parse_text(MESSY)))

    def test_invalid_key_flagged_and_skipped(self):
        parsed = envq.parse_text(MESSY)
        self.assertIn("invalid-key", kinds(parsed))
        self.assertNotIn("9BAD", parsed.values)

    def test_placeholder_flagged(self):
        self.assertIn("placeholder", kinds(envq.parse_text(MESSY)))

    def test_unquoted_spaces_flagged(self):
        self.assertIn("unquoted-spaces", kinds(envq.parse_text(MESSY)))

    def test_naming_convention_flagged(self):
        self.assertIn("naming", kinds(envq.parse_text(MESSY)))

    def test_clean_file_has_no_issues(self):
        parsed = envq.parse_text("APP_NAME=demo\nDEBUG=false\n")
        self.assertEqual(parsed.issues, [])


class TestMaskingAndDiff(unittest.TestCase):
    def test_mask_hides_value(self):
        self.assertEqual(envq.mask("fake-key-for-tests-only"), "********")
        self.assertEqual(envq.mask(""), "(empty)")

    def test_diff_categories(self):
        a = envq.parse_text("A=1\nB=2\nC=3\n")
        b = envq.parse_text("A=1\nB=changed\nD=4\n")
        result = envq.diff_parsed(a, b)
        self.assertEqual(result["only_in_a"], ["C"])
        self.assertEqual(result["only_in_b"], ["D"])
        self.assertEqual(result["same"], ["A"])
        self.assertEqual([row["key"] for row in result["differing"]], ["B"])

    def test_diff_masks_values_by_default(self):
        a = envq.parse_text("KEY=fake-value-one\n")
        b = envq.parse_text("KEY=fake-value-two\n")
        result = envq.diff_parsed(a, b)
        blob = json.dumps(result)
        self.assertNotIn("fake-value-one", blob)
        self.assertNotIn("fake-value-two", blob)

    def test_diff_show_values_opt_in(self):
        a = envq.parse_text("KEY=fake-value-one\n")
        b = envq.parse_text("KEY=fake-value-two\n")
        result = envq.diff_parsed(a, b, show=True)
        self.assertEqual(result["differing"][0]["a"], "fake-value-one")


class TestCli(unittest.TestCase):
    def run_cli(self, argv):
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            code = envq.main(argv)
        return code, buffer.getvalue()

    def write_tmp(self, text):
        handle = tempfile.NamedTemporaryFile(
            "w", suffix=".env", delete=False, encoding="utf-8")
        handle.write(text)
        handle.close()
        self.addCleanup(os.unlink, handle.name)
        return handle.name

    def test_check_clean_exit_0(self):
        path = self.write_tmp("APP_NAME=demo\n")
        code, out = self.run_cli(["check", path])
        self.assertEqual(code, 0)
        self.assertIn("0 issue(s)", out)

    def test_check_messy_exit_1(self):
        path = self.write_tmp(MESSY)
        code, _ = self.run_cli(["check", path])
        self.assertEqual(code, 1)

    def test_list_masks_by_default(self):
        path = self.write_tmp(SAMPLE)
        code, out = self.run_cli(["list", path])
        self.assertEqual(code, 0)
        self.assertIn("FAKE_API_KEY=********", out)
        self.assertNotIn("fake-key-for-tests-only", out)

    def test_list_json(self):
        path = self.write_tmp("B=2\nA=1\n")
        code, out = self.run_cli(["list", path, "--json"])
        data = json.loads(out)
        self.assertEqual([row["key"] for row in data["variables"]],
                         ["A", "B"])

    def test_diff_cli_exit_codes(self):
        a = self.write_tmp("A=1\n")
        b = self.write_tmp("A=1\n")
        c = self.write_tmp("A=2\n")
        self.assertEqual(self.run_cli(["diff", a, b])[0], 0)
        self.assertEqual(self.run_cli(["diff", a, c])[0], 1)

    def test_missing_file_exit_2(self):
        code, _ = self.run_cli(["check", "/nonexistent/nope.env"])
        self.assertEqual(code, 2)


if __name__ == "__main__":
    unittest.main()
