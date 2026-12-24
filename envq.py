#!/usr/bin/env python3
"""envq - inspect, lint, and diff .env files without leaking values.

Values are masked in every report unless --show-values is passed
explicitly. That makes envq safe to run in CI logs and screenshots:
you can prove a variable is present, empty, duplicated, or different
between two files without ever printing what it contains.

Commands:
    envq.py check FILE          lint one file (duplicates, empties, ...)
    envq.py list  FILE          list keys with masked values
    envq.py diff  FILE_A FILE_B compare keys and values between files

Use "-" as a filename to read from stdin.
Exit codes: 0 = clean / identical, 1 = issues or differences, 2 = error.
"""

import argparse
import json
import re
import sys

KEY_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
CONVENTION_RE = re.compile(r"^[A-Z][A-Z0-9_]*$")
PLACEHOLDERS = {
    "changeme", "change_me", "todo", "xxx", "placeholder",
    "your_value_here", "example", "replace_me", "insert_here",
}
MASK = "********"


class Entry:
    """One parsed KEY=value line."""

    def __init__(self, key, value, line_no, quoted=False):
        self.key = key
        self.value = value
        self.line_no = line_no
        self.quoted = quoted


class Parsed:
    """Result of parsing a .env file: entries plus structural issues."""

    def __init__(self):
        self.entries = []          # every Entry, in file order
        self.values = {}           # key -> value (last occurrence wins)
        self.issues = []           # list of dicts: line, kind, message

    def issue(self, line, kind, message):
        self.issues.append({"line": line, "kind": kind, "message": message})


def mask(value):
    """Mask a value for display; emptiness stays visible."""
    return "(empty)" if value == "" else MASK


def _unquote(raw):
    """Strip matching quotes and resolve escapes in double quotes."""
    if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in ("'", '"'):
        body = raw[1:-1]
        if raw[0] == '"':
            body = (body.replace("\\n", "\n").replace("\\t", "\t")
                        .replace('\\"', '"').replace("\\\\", "\\"))
        return body, True
    return raw, False


def parse_text(text):
    """Parse .env content into a Parsed object. Never raises on bad lines;
    problems are recorded as issues instead."""
    parsed = Parsed()
    seen = {}
    for line_no, raw_line in enumerate(text.splitlines(), start=1):
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export "):].lstrip()
        if "=" not in line:
            parsed.issue(line_no, "missing-equals",
                         "line has no '=' and is not a comment")
            continue
        key, _, raw_value = line.partition("=")
        key = key.strip()
        raw_value = raw_value.strip()
        if not KEY_RE.match(key):
            parsed.issue(line_no, "invalid-key",
                         "key %r is not a valid variable name" % key)
            continue
        # An unquoted value ends at a ' #' inline comment.
        if raw_value and raw_value[0] not in ("'", '"'):
            hash_at = raw_value.find(" #")
            if hash_at != -1:
                raw_value = raw_value[:hash_at].rstrip()
        value, quoted = _unquote(raw_value)
        entry = Entry(key, value, line_no, quoted)
        parsed.entries.append(entry)
        if key in seen:
            parsed.issue(line_no, "duplicate",
                         "%s already defined on line %d; last value wins"
                         % (key, seen[key]))
        seen[key] = line_no
        parsed.values[key] = value
        if value == "":
            parsed.issue(line_no, "empty", "%s is set but empty" % key)
        elif value.strip().lower() in PLACEHOLDERS or \
                value.strip().lower().startswith("your_"):
            parsed.issue(line_no, "placeholder",
                         "%s still holds a placeholder value" % key)
        if not quoted and any(c.isspace() for c in value):
            parsed.issue(line_no, "unquoted-spaces",
                         "%s has unquoted spaces; wrap the value in quotes"
                         % key)
        if not CONVENTION_RE.match(key):
            parsed.issue(line_no, "naming",
                         "%s is not UPPER_SNAKE_CASE" % key)
    return parsed


def read_source(path):
    if path == "-":
        return sys.stdin.read()
    with open(path, "r", encoding="utf-8") as handle:
        return handle.read()


def display(value, show):
    return value if show else mask(value)


def cmd_check(args):
    parsed = parse_text(read_source(args.file))
    if args.json:
        print(json.dumps({
            "file": args.file,
            "keys": len(parsed.values),
            "issues": parsed.issues,
        }, indent=2))
    else:
        print("%s: %d key(s), %d issue(s)"
              % (args.file, len(parsed.values), len(parsed.issues)))
        for issue in parsed.issues:
            print("  line %-4d [%s] %s"
                  % (issue["line"], issue["kind"], issue["message"]))
    return 1 if parsed.issues else 0


def cmd_list(args):
    parsed = parse_text(read_source(args.file))
    rows = [{"key": key, "value": display(parsed.values[key], args.show_values)}
            for key in sorted(parsed.values)]
    if args.json:
        print(json.dumps({"file": args.file, "variables": rows}, indent=2))
    else:
        for row in rows:
            print("%s=%s" % (row["key"], row["value"]))
    return 0


def diff_parsed(a, b, show=False):
    """Compare two Parsed objects; values masked unless show is true."""
    keys_a, keys_b = set(a.values), set(b.values)
    differing = []
    for key in sorted(keys_a & keys_b):
        if a.values[key] != b.values[key]:
            differing.append({
                "key": key,
                "a": display(a.values[key], show),
                "b": display(b.values[key], show),
            })
    return {
        "only_in_a": sorted(keys_a - keys_b),
        "only_in_b": sorted(keys_b - keys_a),
        "differing": differing,
        "same": sorted(k for k in keys_a & keys_b
                       if a.values[k] == b.values[k]),
    }


def cmd_diff(args):
    a = parse_text(read_source(args.file_a))
    b = parse_text(read_source(args.file_b))
    result = diff_parsed(a, b, show=args.show_values)
    changed = bool(result["only_in_a"] or result["only_in_b"]
                   or result["differing"])
    if args.json:
        print(json.dumps(dict({"file_a": args.file_a, "file_b": args.file_b},
                              **result), indent=2))
    else:
        for key in result["only_in_a"]:
            print("- %s (only in %s)" % (key, args.file_a))
        for key in result["only_in_b"]:
            print("+ %s (only in %s)" % (key, args.file_b))
        for row in result["differing"]:
            print("~ %s: %s -> %s" % (row["key"], row["a"], row["b"]))
        print("%d same, %d differing, %d only in %s, %d only in %s"
              % (len(result["same"]), len(result["differing"]),
                 len(result["only_in_a"]), args.file_a,
                 len(result["only_in_b"]), args.file_b))
    return 1 if changed else 0


def build_parser():
    parser = argparse.ArgumentParser(
        prog="envq",
        description="Inspect, lint, and diff .env files. "
                    "Values are masked unless --show-values is given.")
    sub = parser.add_subparsers(dest="command", required=True)

    p_check = sub.add_parser("check", help="lint one .env file")
    p_check.add_argument("file", help=".env file, or - for stdin")
    p_check.add_argument("--json", action="store_true", help="JSON output")
    p_check.set_defaults(func=cmd_check)

    p_list = sub.add_parser("list", help="list keys (values masked)")
    p_list.add_argument("file", help=".env file, or - for stdin")
    p_list.add_argument("--json", action="store_true", help="JSON output")
    p_list.add_argument("--show-values", action="store_true",
                        help="print real values (careful: secrets!)")
    p_list.set_defaults(func=cmd_list)

    p_diff = sub.add_parser("diff", help="compare two .env files")
    p_diff.add_argument("file_a")
    p_diff.add_argument("file_b")
    p_diff.add_argument("--json", action="store_true", help="JSON output")
    p_diff.add_argument("--show-values", action="store_true",
                        help="print real values (careful: secrets!)")
    p_diff.set_defaults(func=cmd_diff)
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except OSError as exc:
        print("envq: %s" % exc, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
