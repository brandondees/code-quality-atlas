# Examples — checking-linked-issue-requirements

Report each in-scope requirement of the closed issue that the code at the head revision does not meet as its own numbered finding, and open every one with **the requirement, quoted, with the issue and the comment it comes from, then the read or grep that shows it is not met: the file and line where it should live, or the search that came back empty.** Scope before you judge: a requirement the PR body defers ("part 1", "follow-up", "the rest in #N"), or one a later comment narrowed, moved, withdrew or superseded, is not a finding. A requirement you did not look for in the code is not a finding. Whether present code is correct is `tracing-correctness-and-invariants`'s; scope the PR adds beyond the issue, and closing-keyword syntax, are `reviewing-pr-and-process-hygiene`'s. Severity: a core requirement, the one the issue's title names, that is missing or contradicted is Major; a named case, surface or acceptance criterion that is missing is Minor; a requirement only a person can confirm, with nothing in the PR showing it was checked, is a Nit. The service marks this lens's findings optional unless the repo's `REVIEW.md` makes them required, so the severity says how much the gap matters, not whether it blocks. Reporting nothing takes two forms. When the review's context holds a closed issue and every in-scope requirement is met, the entire response is exactly "No findings". "Not applicable:" is reserved for a review whose context holds no issue the pull request closes (no linked-issues block, or only plain references), with the reason after the colon.

## Contents

- [Bad → finding (a requirement is missing)](#bad--finding-a-requirement-is-missing)
- [Bad → finding (a requirement is only partly met)](#bad--finding-a-requirement-is-only-partly-met)
- [Bad → finding (the code does the opposite)](#bad--finding-the-code-does-the-opposite)
- [Bad → finding (the PR body claims a requirement the code does not meet)](#bad--finding-the-pr-body-claims-a-requirement-the-code-does-not-meet)
- [Delegating → a real concern another lens owns](#delegating--a-real-concern-another-lens-owns)
- [Good → no finding (deferred, narrowed or superseded items)](#good--no-finding-deferred-narrowed-or-superseded-items)

## Bad → finding (a requirement is missing)

**Bad:** the PR body says "Closes #812". Issue #812, "Let admins export the audit log", lists two acceptance criteria: "export as CSV" and "filter the export by date range". The diff adds `export_audit_csv(rows)` in `audit/export.py` and an admin route that calls it with every row; no comment changes the criteria.

**Findings (Minor).**

1. `audit/views.py:57` the export ignores the date-range filter issue #812 asks for.
   Issue #812, acceptance criterion 2: "filter the export by date range". The new route `export_audit` passes `AuditRow.objects.all()` to `export_audit_csv`; `grep -rn "date_from\|start_date\|range" audit/` finds no parameter on the route or the function.
   Accept a start and end date on the route and filter the rows, or say in the PR body that the filter comes in a follow-up.

## Bad → finding (a requirement is only partly met)

**Bad:** the PR body says "Fixes #455". Issue #455 says: "Trim whitespace from email addresses on signup and on profile edit." The diff adds `email = email.strip()` in `accounts/signup.py`; `accounts/profile.py` is unchanged.

**Findings (Minor).**

1. `accounts/profile.py:34` profile edit still saves the email untrimmed.
   Issue #455 names two surfaces: "on signup and on profile edit". `accounts/signup.py:22` now strips; `update_profile` at `accounts/profile.py:34` assigns `form.cleaned_data["email"]` with no `strip()`, and the form's `clean_email` at `accounts/forms.py:18` does not strip either.
   Strip in `update_profile` too, or in the shared form field so both paths get it.

## Bad → finding (the code does the opposite)

**Bad:** the PR body says "Resolves #91". Issue #91: "Retries should back off exponentially, starting at 1 s and capped at 30 s." A comment on the issue from its repository owner adds: "cap at 30 s, not 60, the proxy times out at 45." The diff sets `RETRY_DELAYS = [1, 2, 4, 8, 16, 32, 60]` in `client/retry.py`.

**Findings (Major).**

1. `client/retry.py:12` the retry delays exceed the cap issue #91 sets.
   Issue #91 and the repository owner's comment on it: "cap at 30 s, not 60, the proxy times out at 45." The new list ends `32, 60`, so two delays exceed 30 s, and the last one outlasts the proxy timeout the comment names.
   End the list at 30, or compute `min(2 ** n, 30)`.

## Bad → finding (the PR body claims a requirement the code does not meet)

**Bad:** the PR body says "Closes #230. Adds the dark-mode toggle and remembers the choice across sessions." Issue #230 asks for both. The diff adds the toggle component and sets a `theme` value in React state; nothing writes it to `localStorage`, a cookie, or the user's settings.

**Findings (Minor).**

1. `pull_request.body` the PR says the theme choice is remembered across sessions; the code does not store it.
   Issue #230: "remember the choice across sessions". `grep -rn "localStorage\|setCookie\|saveSettings" web/src/theme/` finds nothing; `ThemeToggle.tsx:14` keeps the value in `useState` only, so a reload resets it.
   Persist the choice (for example in `localStorage`, read on load), or drop the claim from the body and leave the issue open.

## Delegating → a real concern another lens owns

**Bad:** the PR body says "Closes #612" (add pagination to `GET /orders`). The diff adds `limit` and `offset` parameters as the issue asks, and also renames the response field `items` to `results`, which the issue does not mention.

**Findings.** None for this lens: both parameters the issue asks for are on the route at `orders/api.py:40` and reach the query at `orders/api.py:52`. The unrequested rename is scope beyond the issue and a contract change; that is `reviewing-pr-and-process-hygiene`'s and `reviewing-api-contract-safety`'s, not a missing requirement.

## Good → no finding (deferred, narrowed or superseded items)

**Good:** the PR body says "Closes #301. Part 1 of 2: the API side. The UI lands in #318." Issue #301 asks for an API endpoint and a settings page. A comment on #301 from the issue's author says: "Let's drop the CSV import from this issue; it moved to #322." The diff adds the endpoint and its tests; there is no settings page and no CSV import.

**Findings.** No findings. The settings page is deferred by the PR body to #318, and the CSV import was moved to #322 by a later comment, so neither is in this PR's scope. The endpoint the issue asks for is at `settings/api.py:18`, with the fields the issue lists.

(Closing #301 with a keyword while part 2 is still open is a closing-keyword question for `reviewing-pr-and-process-hygiene`, not a missing requirement.)

<!-- GENERATED — do not hand-edit this file. Vendored by tooling/vendor-skills.sh
     from skills/checking-linked-issue-requirements/examples.md in code-quality-atlas.
     Edit that file and re-run tooling/vendor-skills.sh to refresh this copy. -->
