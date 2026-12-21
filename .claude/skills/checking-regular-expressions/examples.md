# Examples — checking-regular-expressions

Report each regular expression's problem as its own numbered finding, at the pattern's line, and open every one with **the engine the pattern runs on and the input that makes it slow or wrong** (a concrete string or an input family with the length that matters). A finding with no triggering input is not reported; run the input when a sandbox is available and quote the timing or the unexpected match. Severity: a validation, allow-list or redaction pattern that lets through what it must stop, a regex built from unescaped untrusted input, or super-linear backtracking on input the change does not bound is Major; a super-linear pattern on bounded input, a per-engine trap that changes matches on inputs the code can see, or a group that may not participate is Minor; a regex where a string method does the job, or a pattern lint that changes nothing observable, is Nit. Reporting nothing takes two forms. When the change adds or edits a regex and every pattern holds up on its engine, the entire response is exactly "No findings". "Not applicable:" is reserved for a change that contains no regular expression at all; a change with a regex in it *applies*, and when the pattern is sound the answer is "No findings".

## Contents

- [Bad → finding (nested quantifier on unbounded input)](#bad--finding-nested-quantifier-on-unbounded-input)
- [Bad → finding (adjacent quantifiers that consume the same characters)](#bad--finding-adjacent-quantifiers-that-consume-the-same-characters)
- [Bad → finding (a validator with no anchors)](#bad--finding-a-validator-with-no-anchors)
- [Bad → finding (an unescaped dot in an allow-list)](#bad--finding-an-unescaped-dot-in-an-allow-list)
- [Bad → finding (an unescaped value built into a pattern)](#bad--finding-an-unescaped-value-built-into-a-pattern)
- [Bad → finding (a flag or anchor trap on this engine)](#bad--finding-a-flag-or-anchor-trap-on-this-engine)
- [Delegating → a real concern another lens owns in depth](#delegating--a-real-concern-another-lens-owns-in-depth)
- [Good → no finding (a linear engine, a bounded input, an anchored pattern)](#good--no-finding-a-linear-engine-a-bounded-input-an-anchored-pattern)

## Bad → finding (nested quantifier on unbounded input)

**Bad:** a diff adds `_TOKEN = re.compile(r"^(\w+\s?)*$")` in `validate.py` and applies it to a request header value with no length limit.

**Findings (Major).**

1. `validate.py:14` `(\w+\s?)*` backtracks exponentially on a value that almost matches.
   Engine: Python `re` (backtracking). Input family: a long run of word characters ending in a character the pattern rejects, e.g. `"a" * 30 + "!"`; each added `a` roughly doubles the time. `read_header` at `validate.py:31` passes the raw header, no length cap.
   Rewrite as `^(?:\w+(?:\s\w+)*\s?)?$` (the same accepted set, with no overlap between the repeated group and what follows), and cap the header length before matching.

## Bad → finding (adjacent quantifiers that consume the same characters)

**Bad:** a diff adds `TRAILING = re.compile(r"\s*,\s*$")` to trim an upload's trailing comma and calls `TRAILING.sub("", body)` on the whole body.

**Findings (Minor).**

1. `trim.py:9` the leading `\s*` is tried from every position, so a body of many spaces with no comma at the end takes quadratic time.
   Engine: Python `re`. Input: `" " * 100_000 + "x"`. The caller at `trim.py:22` uses an unbounded upload body.
   Use `s = body.rstrip(); s[:-1].rstrip() if s.endswith(",") else body`, which keeps the pattern's behaviour (a body without a trailing comma is left alone). Not hot-path cost: this is the pattern's shape.

## Bad → finding (a validator with no anchors)

**Bad:** a diff adds `if re.match(r"[a-z0-9_-]+", slug): save(slug)` in `slugs.py`; `save` writes `slug` into a file path.

**Findings (Major).**

1. `slugs.py:6` `re.match` anchors the start only and the pattern has no `$`, so `ok/../../etc/passwd` passes: it matches the prefix `ok`.
   Engine: Python `re`; `match` is a prefix test. Input: `"ok/../x"`.
   Use `re.fullmatch(r"[a-z0-9_-]+", slug)`. The traversal itself is `sweeping-for-security`'s; this finding is the validator that does not validate.

## Bad → finding (an unescaped dot in an allow-list)

**Bad:** a diff adds `ALLOWED = re.compile(r"^https://api.example.com/")` to gate redirect targets.

**Findings (Major).**

1. `redirects.py:11` the dots in `api.example.com` are unescaped, so `https://apixexample.com/` and `https://api-example.com/` match.
   Engine: Python `re`. Input: `"https://apixexample.com/phish"`, a hostname anyone can register, passes the gate.
   Escape them: `api\.example\.com`. Whether redirect targets should be parsed as URLs instead is the security lens's.

## Bad → finding (an unescaped value built into a pattern)

**Bad:** a diff adds `pattern = re.compile(f"^{user_prefix}-\\d+$")` where `user_prefix` comes from a query parameter.

**Findings (Major).**

1. `search.py:27` `user_prefix` is interpolated into the pattern unescaped.
   Engine: Python `re`. Input: `user_prefix="(a+)+"` makes the pattern super-linear on a long `a` run; `user_prefix=".*"` makes it match everything.
   Build it with `re.escape(user_prefix)`, or avoid a regex: `value.startswith(prefix + "-")` plus `value[len(prefix) + 1:].isdigit()`.

## Bad → finding (a flag or anchor trap on this engine)

**Bad:** a diff adds a Ruby validator `if params[:path] =~ /^\/files\/[a-z]+$/ then serve(params[:path])`.

**Findings (Major).**

1. `files_controller.rb:18` Ruby's `^` and `$` are line anchors, so `"/files/ok\n../../secret"` matches its first line and passes.
   Engine: Ruby (Onigmo). Input: a value with an embedded newline.
   Use `\A` and `\z`.

## Delegating → a real concern another lens owns in depth

**Bad:** a diff adds `m = re.search(r"(\d+)-(\d+)", text)` and then reads `m.group(3)`.

**Findings (Minor).**

1. `ranges.py:15` `m.group(3)` does not exist: the pattern has two groups, so the read raises `IndexError`.
   Engine: Python `re`. Input: any text that matches.
   This is the pattern side: the group count and the read disagree. What the caller does when `search` returns `None` is `tracing-correctness-and-invariants`'s.

## Good → no finding (a linear engine, a bounded input, an anchored pattern)

**Good:** a diff adds a Go `regexp.MustCompile("^(a+)+$")` to a handler for a cache key, and a Python `re.fullmatch(r"[A-Za-z0-9_-]{1,64}", name)` for a route parameter. Go's `regexp` runs in linear time, so the nested quantifier is not a risk there; the Python pattern is a bounded character class with `fullmatch`.

The entire response is exactly: "No findings".

<!-- GENERATED — do not hand-edit this file. Vendored by tooling/vendor-skills.sh
     from skills/checking-regular-expressions/examples.md in code-quality-atlas.
     Edit that file and re-run tooling/vendor-skills.sh to refresh this copy. -->
