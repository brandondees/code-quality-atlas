# Protocol reference rows

Built by `atlas_reviewer.eval_harness.reference_row` from the pull, its reviews, and the inline comments whose `pull_request_review_id` matches. `input.reviewed_commit` is the review's `commit_id`, and a finding's `line` and `end_line` are the comment's original ones, in that commit. `metadata.review_state` is the GitHub review state. `metadata.run` is `lens-fan-out`, `coordinator-verified`, or `unrecorded`. `metadata.parse_gap` is true when nothing was parsed and neither a part of the round title that is a none phrase (with at most an `at or above ...` floor after it) nor a sentence in the first paragraph after the heading that opens with `No findings at or above`, `No new findings at or above`, or `Nothing new at or above` says there are none. A title's parts are the text between dashes, spaced hyphens, semicolons and colons, and the none phrases are `no findings`, `no new findings`, `nothing new at or above`, `without findings`, `zero findings` and `0 findings` in any letter case. So `APPROVE — no findings` says there are none, and `3 findings, last round had no findings` does not (issue #671). `reviews/` holds the review bodies the rebuild test reads. The gate scores a candidate against these files, not against a reference copied into the pair. Summaries are redacted and cut to 240 characters. These files have no `candidate`, so `eval --gate` exits 1.

Fetched 2026-11-12. 26 round file(s). Runs: lens-fan-out 24, coordinator-verified 0, unrecorded 2. Parse gaps: none.

Pull 637 has no protocol review in this fetch, and pull 636 has rounds 1 and 2 only, so the coordinator-verified examples named for those pulls (637 round 2 and 636 round 4) are not rows here.

## PRs in #602-#637 with no protocol round in this fetch

- #602: no protocol round by brandondees
- #603: no protocol round by brandondees
- #604: no protocol round by brandondees
- #605: no protocol round by brandondees
- #606: no protocol round by brandondees
- #607: no protocol round by brandondees
- #610: pull not read (gh: Not Found (HTTP 404))
- #611: pull not read (gh: Not Found (HTTP 404))
- #612: no protocol round by brandondees
- #613: no protocol round by brandondees
- #614: no protocol round by brandondees
- #615: pull not read (gh: Not Found (HTTP 404))
- #620: no protocol round by brandondees
- #624: pull not read (gh: Not Found (HTTP 404))
- #626: no protocol round by brandondees
- #627: no protocol round by brandondees
- #628: pull not read (gh: Not Found (HTTP 404))
- #629: no protocol round by brandondees
- #633: pull not read (gh: Not Found (HTTP 404))
- #637: no protocol round by brandondees
