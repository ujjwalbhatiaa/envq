# envq

A small, dependency-free Python CLI that inspects, lints, and diffs
`.env` files **without ever printing the values** — they are masked in
every report unless you explicitly pass `--show-values`. That makes it
safe to run in CI logs, screenshots, and bug reports: you can prove a
variable is present, empty, duplicated, or different between staging
and production without leaking what it contains.

## What it does

- **`check`** — lints one file and flags:
  - duplicate keys (last value wins, and it says which line shadowed which),
  - empty values and leftover placeholders (`changeme`, `your_...`, …),
  - lines with no `=`, invalid variable names,
  - unquoted values containing spaces, and keys that are not
    `UPPER_SNAKE_CASE`.
- **`list`** — prints every key with its value masked (`********`, or
  `(empty)`), sorted by key.
- **`diff`** — compares two files: keys only in one file, keys whose
  values differ (masked on both sides), and keys that match.
- Parses the usual `.env` dialect: `#` comments, `export ` prefixes,
  single/double quotes (with `\n`, `\t` escapes in double quotes),
  inline ` # comment` after unquoted values, and `=` inside values.
- `--json` on every command for scripting; `-` reads from stdin.
- Exit codes: `0` clean/identical, `1` issues or differences found,
  `2` error — so `envq.py check .env` works as a CI gate.

## Requirements

Python 3.8+. No third-party packages.

## Usage

```bash
python3 envq.py check .env
python3 envq.py list .env
python3 envq.py diff .env.example .env
python3 envq.py diff .env.staging .env.production --json
```

Example — checking a file with a duplicate and an empty value:

```text
$ python3 envq.py check demo.env
demo.env: 3 key(s), 2 issue(s)
  line 3    [empty] EMPTY is set but empty
  line 4    [duplicate] APP_NAME already defined on line 1; last value wins
```

Example — diffing two environments (values stay masked):

```text
$ python3 envq.py diff demo.env demo2.env
- EMPTY (only in demo.env)
+ NEW_KEY (only in demo2.env)
~ APP_NAME: ******** -> ********
~ DEBUG: ******** -> ********
0 same, 2 differing, 1 only in demo.env, 1 only in demo2.env
```

`--show-values` exists for the rare case where you really do need the
raw values on your own terminal. It is off by default on purpose.

## Tests

```bash
python3 -m unittest discover -s tests -v
```

27 tests covering parsing (quotes, escapes, comments, `export`),
every lint rule, masking, diff categories, JSON output, and exit
codes. All fixture values are obviously fake.

## License

MIT — see [LICENSE](LICENSE).
