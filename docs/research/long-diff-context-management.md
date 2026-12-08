# Research — finishing a review whose diff is larger than the context window

> Not a taxonomy cluster. Filed 2026-12-08 for
> [Q26](../open-questions.md). It widens
> [`claude-code-long-sessions.md`](claude-code-long-sessions.md) (Claude
> Code only) to the provider APIs, other agent harnesses, review
> products, and the measured evidence, then maps all of it onto the
> agentic lens loop. Every external claim was read on 2026-12-08 from the
> page or source file it cites. A claim marked `(verify)` could not be
> checked against a raw source: it came through a summarizing fetch or a
> search snippet, or the address of the file it was read from was not
> recorded and was not found again. The Atlas statements are read from `atlas_reviewer/` at main
> `4fdff541`, not run live. Nothing here was built when it was filed,
> and the Q26 section is a recommendation for the owner, not a
> decision; what was built afterwards is in the two dated sections
> near the end.

## The short version

- **Mask, don't summarize, and batch the masking.** The one controlled
  comparison found that replacing old tool output with a placeholder
  roughly matches an LLM summary on solve rate and cost, with the
  better of the two varying by model, and that summaries made runs
  13-15% longer on the two models where length is reported. A later
  study found deletion is safe only with a delay and a way to get the
  content back, and that every edit to earlier history costs a
  prompt-cache rewrite.
- **Nothing server-side is reachable on today's route.** Anthropic's
  tool-result clearing and compaction are not in OpenRouter's
  chat-completions schema. A client-side version of the same shape is
  the only option that needs no route change.
- **A bigger window is not the fix.** Agent success fell steeply as
  context grew in the one benchmark that scales it, and Claude Code now
  compacts a 1M-window model near 400K by default.
- **In Atlas the context window is not the only limit, and for a wide
  window not the first one measured.** One attempt could be shown at
  most 1 MiB of tool output, so a diff past that could not finish its
  read chain whatever was done to history (changed by D1084; see the
  measurement below). The input-token meter and the prompt cache also
  both assume history only grows.
- **No one has measured any of this on code review.** All the
  quantitative evidence is bug-fixing or generic agent tasks.

## Where the limit bites in Atlas today

The paged path is the only one this question touches. When the diff
fits within `DEFAULT_DIFF_PREFIX_SHARE` (0.5) of the per-call input
room, the whole diff rides one cached prefix (D65) and no page is ever
resent as a tool result.

On the paged path, as the code reads:

1. **History only grows.** `lens_loop.run_attempt` appends each turn's
   `AssistantCalls` and `ToolResults` to `messages` and sends the whole
   list next turn. Nothing removes or rewrites an earlier message.
2. **The bridge session budget is a second, independent limit.**
   `SessionLimits` allows one attempt 64 calls and 1 MiB of shown
   output; a `diff_file` page is at most 32 KiB. A lens that read
   nothing but diff pages gets 32 full pages. Past 1 MiB the next call
   is `OVER_SESSION_LIMIT`, three of those end the attempt's tool work,
   and the files left are `FILES_UNREAD`. Which of the two limits a
   read meets first depends on the window, on how many pages the lens
   reads in one turn, and on whether the last response reported usable
   token usage: the meter counts bytes not yet priced by a response at
   one token each, and with no usable usage it counts the whole request
   that way. As an estimate only, for a 1M-token window read a few
   pages a turn at 2.47 bytes per token (the densest trial prompt
   `InputTokenMeter`'s docstring records), 1 MiB is about 425K tokens,
   so the budget comes first. A single turn of many full pages can meet
   the input cap instead: its bytes are counted at one token each on
   top of the last reported prompt, so 26 full pages (851,968 bytes) do
   it only when that reported prompt and the request's serialization
   overhead exceed what is left of the input cap after 851,968 tokens.
   The measurement below is the
   record of which came first. The parity-gate plan
   already names the budget in one sentence
   ([`2026-11-12-reviewer-parity-gate.md`](../plans/2026-11-12-reviewer-parity-gate.md),
   requirement 2).
3. **The input-token meter would not see a mask.** `InputTokenMeter`
   (D58) bounds the next request as the last response's reported
   `prompt_tokens` plus the bytes of messages added since. If earlier
   messages shrink while the message count stays the same, that bound
   still carries the unmasked count, so the call right after a mask is
   bounded as if nothing was masked. The other path, a reset to the
   byte bound, overcounts by about 2.8x on the trial calls its
   docstring cites. Either way the meter needs to be told.
4. **The prompt cache is a growing prefix.** The paged path sends one
   top-level `cache_control`, which OpenRouter documents as automatic
   caching: the breakpoint "advances … forward as conversations grow".
   Changing any earlier message makes every later block a cache write
   again (see the cache rules below).
5. **Read coverage is already controller-side.** `_DiffPages` records
   which `diff_file` chains completed, from the bridge results, not
   from what the model's history still shows. Masking a page from
   history would not change what D42's gate knows.
6. **Quote checks are already controller-side.** A finding's quote is
   verified against `LensJob.sources`, the controller's own text, with
   one repair turn (D64). A lens that misremembers a masked page is
   caught the same way a lens that misquotes a visible one is.
7. **What a lens concluded about a page lives only in its reasoning.**
   A tool-calling turn is sent back as `content: null` plus the tool
   calls and `reasoning_details`. There is no notes channel. Whether
   masking leaves the lens with enough of its own earlier conclusions
   is not known, and is the main thing to measure.

No live review has been recorded stopping on `INPUT_CAP` since the
agentic cap became the model's own window (a search of the session
logs, decisions and plans finds none). The parity gate's requirement
for "a passing run on a fixture whose diff is larger than the model's
context window" is still red, and no such fixture exists.

## Provider mechanisms

### Anthropic API

**Tool-result clearing**
([context editing](https://platform.claude.com/docs/en/build-with-claude/context-editing),
beta `context-management-2025-06-27`, strategy
`clear_tool_uses_20250919`). Server-side: "Your client application
maintains the full, unmodified conversation history." The API "clears
the oldest tool results in chronological order" and "replaces each
cleared result with placeholder text indicating to Claude that it was
removed". Tool calls stay unless `clear_tool_inputs` is set. Defaults:
`trigger` 100,000 input tokens, `keep` 3 most recent tool uses,
`clear_at_least` unset, `exclude_tools` unset. Clearing "invalidates
cached prompt prefixes", and `clear_at_least` exists for exactly that:
"If the API can't clear at least the specified amount, the strategy
isn't applied. This helps determine whether context clearing is worth
breaking your prompt cache." The page positions this as the
fine-grained tool and server-side compaction as "the primary strategy"
for most uses. The placeholder's exact wording is not given.

**Compaction**
([overview](https://platform.claude.com/docs/en/build-with-claude/compaction),
[threshold](https://platform.claude.com/docs/en/build-with-claude/compaction-threshold),
[on demand](https://platform.claude.com/docs/en/build-with-claude/compaction-on-demand)).
The threshold form (`compact_20260112`, default trigger 150,000 input
tokens, minimum 50,000) writes a `compaction` block, and on later
requests "the API automatically drops all content blocks prior to" it.
`instructions` "completely replaces the default prompt". Three things
matter for a tool-using lens:

- "When your request includes `tools`, the model occasionally calls a
  tool during the internal summarization step instead of writing a
  summary", returning a block with `content: null`.
- "The model specified in your request is used for summarization. There
  is no option to use a different (for example, cheaper) model".
- "Thinking blocks from before a `compaction` block aren't carried
  forward, so the summary is all the model has of that earlier work."

The on-demand form summarizes the whole request and returns the block
alone; "the conversation must still fit the model's context window, so
compact before you outgrow it, not after".

**Memory tool**
([memory tool](https://platform.claude.com/docs/en/agents-and-tools/tool-use/memory-tool)).
Client-side file operations the model requests. Paired with clearing,
"Claude receives an automatic warning to preserve important
information" as the threshold nears, so it can write notes before
results go.

**Overflow.** "If the input alone already exceeds the model's context
window, the API returns a 400 `invalid_request_error`"
([context windows](https://platform.claude.com/docs/en/build-with-claude/context-windows)).

**Cache rules that price any history edit**
([prompt caching](https://platform.claude.com/docs/en/build-with-claude/prompt-caching)).
The cached prefix is `tools`, `system`, then `messages`, and "changing
any block at or before the breakpoint produces a different hash on the
next request". A 5-minute write costs 1.25x base input, a 1-hour write
2x, a read 0.1x. So one mask turns everything after the masked message
from a 0.1x read into a 1.25x write, once.

**Anthropic's own guidance.**
[Effective context engineering for AI agents](https://www.anthropic.com/engineering/effective-context-engineering-for-ai-agents)
calls tool-result clearing "one of the safest lightest touch forms of
compaction", warns that "overly aggressive compaction can result in the
loss of subtle but critical context whose importance only becomes
apparent later", and describes sub-agents returning "a condensed,
distilled summary of its work (often 1,000-2,000 tokens)". The vendor's
reported numbers are from an internal agentic-search evaluation, not
code: "Context editing alone delivered a 29% improvement", and in a
100-turn web-search evaluation it cut token use by 84%
([context management](https://www.anthropic.com/news/context-management)).

### OpenRouter

- **Chat completions** (the route Atlas uses): the published schema has
  no `context_management` field. It has top-level and per-block
  `cache_control`
  ([schema](https://openrouter.ai/docs/api/api-reference/chat/create-a-chat-completion)).
- **Anthropic-format `/messages`**: the schema lists
  `context_management.edits` with `clear_tool_uses_20250919`,
  `clear_thinking_20251015` and `compact_20260112`, and a `compaction`
  content block
  ([schema](https://openrouter.ai/docs/api/api-reference/anthropic-messages/create-a-message)).
  Only the schema was read. Whether the field is forwarded, on which
  upstream providers, and under which beta headers is not confirmed;
  Atlas's pinned route includes Bedrock (`lens_loop.py`'s comment on the
  Converse route), where it is least certain.
- **Context compression** ("middle-out", now a plugin): "removing or
  truncating messages from the middle of the prompt, until the prompt
  fits". No summary and no placeholder is documented. It is on by
  default only for endpoints of 8,192 tokens or less
  ([message transforms](https://openrouter.ai/docs/guides/features/message-transforms)).
  Atlas already sends no plugins. This one must stay off: it would
  remove diff pages with no record.
- **Caching**: the same multipliers as Anthropic's; automatic caching
  "advances [the breakpoint] forward as conversations grow"; at most
  four explicit breakpoints
  ([prompt caching](https://openrouter.ai/docs/guides/best-practices/prompt-caching)).
- **OpenAI-style compaction on `/responses`** is dropped for providers
  translated to another format, so it does not reach Claude.

### OpenAI and Google, for comparison

OpenAI's Responses API compacts server-side into an encrypted item that
"is opaque and not intended to be human-interpretable"
([compaction](https://developers.openai.com/api/docs/guides/compaction));
`truncation: auto` drops "items from the beginning of the
conversation". Gemini's only documented server-side mechanism found was
the Live API's sliding window; the absence for `generateContent` is a
non-finding, not a confirmed negative.

## What other harnesses do

Source read at each repository's head on 2026-12-08 unless a tag is
named. The page or file read is linked after the table.

| Harness | Prunes tool output separately from summarizing? | What stays verbatim, and the way back |
|---|---|---|
| Claude Code | Yes, undocumented in detail (see the companion note) | Up to five recent files re-read; system prompt, memory, plan |
| Anthropic API | Yes: clearing and compaction are separate edits | Last 3 tool uses by default; tool calls stay, so a call can be re-issued |
| SWE-agent | Masking only (`LastNObservations`); the paper's sweep picked the last 5 | Older observations become "Old environment output: (n lines omitted)". Its docstring warns "using this history processor will break prompt caching" and offers a `polling` batch parameter |
| Gemini CLI | Yes: tool-output masking with a protected recent budget, then summary at 0.5 of the window | Last 30% of history; older outputs "truncated to their last 30 lines and saved to a temporary file", which is the way back |
| Goose | Yes: "summarizes older tool call outputs in the background while keeping recent calls in full detail" | Recent calls |
| opencode | Did at v1.0.0 (erase tool output beyond the most recent 40,000 tokens); not at head | About 15,000 recent tokens; its docs say "Compaction is lossy" |
| Cline | Deterministic fallback keeps a record of files read and edited "with line ranges when known" | 20,000 recent tokens. Overflow recovery avoids the LLM summary because "recovery must not depend on another successful LLM request" |
| Codex CLI | Summary ("CONTEXT CHECKPOINT COMPACTION. Create a handoff summary for another LLM") | Recent user messages up to 20,000 tokens |
| OpenHands | Both exist as condensers; the SDK default is the LLM summary | The first `keep_first` events |
| Aider | Not applicable: file contents live outside chat history | The summary prompt forbids fenced code blocks |

Sources for the rows above:
SWE-agent, [`history_processors.py`](https://github.com/SWE-agent/SWE-agent/blob/main/sweagent/agent/history_processors.py)
and its paper ([arXiv 2405.15793](https://arxiv.org/abs/2405.15793));
Gemini CLI, [`configuration.md`](https://github.com/google-gemini/gemini-cli/blob/main/docs/reference/configuration.md);
opencode v1.0.0, [`compaction.ts`](https://raw.githubusercontent.com/sst/opencode/v1.0.0/packages/opencode/src/session/compaction.ts);
OpenHands, [`context-condenser.mdx`](https://raw.githubusercontent.com/OpenHands/docs/main/sdk/guides/context-condenser.mdx);
Codex CLI settings, [config reference](https://developers.openai.com/codex/config-reference),
its summary prompt, [`prompt.md`](https://github.com/openai/codex/blob/main/codex-rs/prompts/templates/compact/prompt.md),
and the 20,000-token constant, [`compact.rs`](https://github.com/openai/codex/blob/main/codex-rs/core/src/compact.rs);
Goose, [`smart-context-management.md`](https://github.com/block/goose/blob/main/documentation/docs/guides/sessions/smart-context-management.md);
Aider, [`prompts.py`](https://github.com/Aider-AI/aider/blob/main/aider/prompts.py);
Cline, [`compaction.ts`](https://github.com/cline/cline/blob/main/sdk/packages/core/src/extensions/context/compaction.ts)
and [`compaction-shared.ts`](https://github.com/cline/cline/blob/main/sdk/packages/core/src/extensions/context/compaction-shared.ts)
(`DEFAULT_PRESERVE_RECENT_TOKENS = 20_000`);
Claude Code and the Anthropic API, the pages cited in the sections
above and in the companion note.

The pattern: pruning tool output is a separate, earlier and cheaper
stage than summarizing; the recent tail is always protected; and the
better designs keep either a deterministic record of what was read or
a way to fetch it again.

## Measured evidence

**Masking versus summary** — Lindenbauer et al., *The Complexity Trap*
([arXiv 2508.21433](https://arxiv.org/abs/2508.21433)). SWE-agent on
SWE-bench Verified, five model configurations. Masking keeps reasoning
and actions and replaces observations older than 10 turns with a
placeholder. "A simple environment Observation Masking strategy halves
cost relative to the Raw Agent while matching, and sometimes slightly
exceeding, the solve rate of LLM-Summary."

| Model | Raw (solve % / $) | Masking | LLM summary |
|---|---|---|---|
| Qwen3-Coder 480B | 53.4 / 1.29 | 54.8 / 0.61 | 53.8 / 0.64 |
| Gemini 2.5 Flash | 32.8 / 0.41 | 35.6 / 0.18 | 36.0 / 0.24 |
| Gemini 2.5 Flash (thinking) | 40.4 / 0.56 | 36.4 / 0.24 | 31.4 / 0.25 |
| Qwen3-32B | 17.0 / 1.12 | 15.0 / 0.55 | 16.0 / 0.50 |
| Qwen3-32B (thinking) | 23.0 / 0.51 | 24.6 / 0.46 | 24.8 / 0.51 |

Not uniformly better: on Gemini 2.5 Flash with thinking, both
strategies lost solve rate against raw history, and the paper marks
both drops significant. Summaries lengthened runs (52 turns against 44
for masking on Gemini 2.5 Flash), which the authors read as summaries
"encouraging the agent to keep going", and cost up to 7.2% of an
instance on their own. The window is "an agent-specific hyperparameter
that requires tuning": the SWE-agent value "degrades drastically" on
OpenHands. A hybrid, masking first and a summary "as a last resort",
was cheapest on the one model tested. Stated limit: masking is
"agnostic to the relevance or staleness of past observations".

**Deletion, re-fetching and cache cost** — *The Hidden Costs of
Forgetting* ([arXiv 2610.35496](https://arxiv.org/abs/2610.35496)).
42 deletion configurations, 9,400 runs, two agents, SWE-bench Verified.

- "With a two-turn delay, 37 of 42 evaluations show no significant
  decrease in tasks solved. However, 21 evaluations have significantly
  longer runs, and the additional re-fetches primarily recover deleted
  tool output."
- Immediate full deletion broke one agent outright: it "solves no
  tasks, and with both deleted, it repeats one directory listing until
  the cap in every run."
- "Under a caching-aware pricing model, none of these 42 evaluations
  yields lower estimated costs, since reducing the trajectory breaks
  the cached prefix."
- Its advice: "retention of these outputs until the agent uses them".

The two papers price differently, and the first's pricing basis was
not checked here beyond its reported dollar figures `(verify)`. The
second's result is about its 42 configurations under its one
cache-aware pricing model; it does not establish what masking would
cost an Atlas review, where a mask is one cache rewrite against lower
cache reads on every later turn. What can be said is narrower: a cost
saving from masking should not be assumed, and the reason to mask is
room in the window. Atlas's cost either way is to be measured.

**Long context degrades agents** — LOCA-bench
([arXiv 2602.07962](https://arxiv.org/abs/2602.07962)) scales an
agent's environment text from 8K to 256K tokens. Reported success at
8K / 64K / 128K / 256K: Claude 4.5 Opus 96.0 / 65.3 / 34.0 / 14.7;
GPT-5.2 Medium 72.0 / 52.0 / 38.7 / 21.3. It reports agents "more prone
to hallucinate under longer contexts, often subtly altering factual
details", and that clearing and compaction help. Chroma's *Context Rot*
report and Liu et al.'s *Lost in the Middle*
([arXiv 2307.03172](https://arxiv.org/abs/2307.03172)) point the same
way `(verify)`.

**Verbatim beats compressed for code** — *Skip the Compressor*
([arXiv 2610.21073](https://arxiv.org/abs/2610.21073), abstract only):
whole-file selection beat compressors at an equal budget, because
"compressors keep them but alter their text, so fewer patches apply."

## Review products on an oversized pull request

- **PR-Agent** drops in a fixed order: non-code files, then
  deletion-only hunks, then files largest-first until the budget, with
  the rest named in an "other modified files" list and, past a hard
  stop, "skip the rest of the patches"
  ([compression strategy](https://github.com/qodo-ai/pr-agent/blob/main/docs/docs/core-abilities/compression_strategy.md)).
  The name-only lists are in the model's prompt; whether the user sees
  them was not confirmed.
- **GitHub Copilot code review** removed its 300-file / 20,000-line
  limit in August 2026, and since November 2026 "skipped and
  content-excluded files share one 'Files not reviewed' section"
  ([changelog](https://github.blog/changelog/2026-11-06-copilot-code-review-api-management-and-review-overview-updates/)).
- **CodeRabbit**: "If more than 500 files are selected for review,
  CodeRabbit skips the review", and "a skipped or rate-limited review
  leaves a required `CodeRabbit` check passing"
  ([which files](https://docs.coderabbit.ai/pr-reviews/which-files.md),
  [missing reviews](https://docs.coderabbit.ai/pr-reviews/missing-reviews.md)).
- **Sourcery** and **Greptile** skip or go partial on large diffs.
- **OpenCodeReview** ([arXiv 2608.09290](https://arxiv.org/abs/2608.09290))
  dispatches per file, saying a single agent over the whole change
  "preserves a holistic view, but its cost grows prohibitively with
  change size and a sprawling context window dilutes the signal". It
  does not trust the agent's line numbers: comments are anchored by
  matching a quoted snippet.

Atlas's D36 and D42 already do what only Copilot documents among these:
name the unread files and refuse to approve. None of the products
documents reading a larger-than-window diff in full within one
conversation.

## Failure modes that matter for review

- **Re-read loops.** Measured above. Atlas has two guards already (the
  duplicate-call detector and the no-progress window, D58/D66), and a
  repeat of a masked page would count against both. That is the right
  outcome for a loop and the wrong one for a legitimate second look, so
  a re-read of a masked page needs its own accounting.
- **Lost exact detail.** A summary is where paths, line numbers and
  identifiers get altered. No study measuring that directly was found.
  Atlas's quote check bounds the damage for findings, not for the
  lens's reasoning.
- **Injection carried by a summary.** A summary of diff text is
  model-written text derived from attacker-controlled input, placed
  where the lens reads it as its own history. *From Untrusted Input to
  Trusted Memory* ([arXiv 2606.04329](https://arxiv.org/abs/2606.04329))
  names the pattern for persistent memory ("Compaction Without Source
  Filtering"). A masking placeholder is controller text with no diff
  content in it, so it carries nothing.
- **A summary step that fails.** Anthropic documents the empty-summary
  case with tools present; Cline keeps a deterministic path because
  recovery cannot depend on another model call.
- **Thrash.** Claude Code stops compacting when one output refills the
  window. No single `diff_file` result can do that to a lens: a page is
  at most 32 KiB, and `_DiffPages` keeps each file's next offset
  outside the history. What cannot be read is a single file whose diff
  exceeds the window under a policy that masks a page only once its
  file's chain is complete, which is the policy recommended below. A
  policy that masks earlier pages of a file still being read could
  read such a file, at the price of the lens never holding it whole.

## What this means for Q26

The three follow-ups Q26 lists, against the evidence:

| Option | For | Against | Reading |
|---|---|---|---|
| 1. Mask already-read diff pages; the D42 record stays controller-side | Matches or beats summaries where measured; deterministic; placeholder is controller text; coverage and quote checks already live outside history; no route change | Costs a cache rewrite per mask, so a dollar saving cannot be assumed; the lens keeps its conclusions only in its own reasoning; measured only on bug-fixing | **First** |
| 2. A summary turn before the input cap refuses | Bounds any history, not only diff pages | Longer runs; a model call that can fail; model-written text derived from untrusted diff; alters exact detail | Last resort only, after 1, if at all |
| 3. A per-lens subagent for a large read | Isolates one huge read; the only answer to a single file larger than the window | More calls and dollars; loses cross-file coherence; its hand-back is a summary | Defer; it is the per-file fan-out Q25 already weighs |
| 4. Server-side clearing through OpenRouter `/messages` (not in Q26) | Same shape as 1, no client bookkeeping | Forwarding unconfirmed, least certain on Bedrock; a second request format to price, pin and test | Probe only if 1 proves awkward |

**Recommended shape for option 1**, each line taken from a source
above:

- Mask a `diff_file` result only once its file's chain is complete in
  the D42 record, and keep the most recent few results whole (the API's
  default keeps 3; both studies say an undelayed mask is the dangerous
  one).
- Mask in batches behind a minimum-freed threshold, not page by page
  (`clear_at_least`, SWE-agent's `polling`).
- Leave the tool call in place and make the placeholder controller text
  that names the path and offsets, says the page was read in full, and
  says `diff_file` will return it again.
- Trigger on a share of the input room, well before the cap refuses,
  the way every harness above protects its tail.
- Tell `InputTokenMeter` what was masked, and record each mask in the
  ledger and the trace with its freed bytes, so a stop still names what
  happened.
- Keep OpenRouter's context-compression plugin off.

**What option 1 does not solve, and needs its own decision:**

- The 1 MiB session budget. Without a change there, masking cannot
  help the wide-window case at all. A budget that scales with the diff,
  or that does not charge a masked page's first read against re-reads,
  are the two obvious forms. (Decided the same day as the first form:
  [D1084](../decisions/d1084.md).)
- Whether the lens needs a place to write down what it concluded before
  a page is masked (the pattern Anthropic pairs with clearing). Unknown
  until measured.
- A single file whose diff exceeds the window (option 3's case).

**Measure before building** (done the same day; see the next
section). The gap this research cannot close is that nothing was
measured on review. The cheapest first step is the fixture the parity
gate already asks for: a diff larger than the pinned
model's window, run offline against a scripted model, recording which
limit stops it first. That settles whether the session budget or the
window is the binding constraint, and gives option 1 a red test to turn
green.

## Measured 2026-12-08, after filing

The fixture the last section asks for now exists
(`atlas_reviewer/tests/oversized.py`, `test_oversized_diff.py`): a pull
request generated to a multiple of a named window, read by a paging
reader behind the production input-token meter, through the real
bridge. Offline; the tokenizer is a fixed 2.47 bytes per token. On the
default review limits:

| Window (tokens) | Diff | Pages a turn | Fixed 1 MiB budget | Budget that follows the diff (D1084) |
|---|---|---|---|---|
| 200,000 | 298 KB (0.6 window) | 4 | input cap, 4 of 8 files unread | the same |
| 200,000 | 298 KB (0.6 window) | 1 | read in full | read in full |
| 200,000 | 742 KB (1.5 windows) | 4 | input cap, nothing read in full | the same |
| 1,000,000 | 1.48 MB (0.6 window) | 4 | session budget at 34 pages, bound 504K of 984K | read in full, 13 turns |
| 1,000,000 | 1.48 MB (0.6 window) | 1 | session budget | read in full, 49 turns |
| 1,000,000 | 3.7 MB (1.5 windows) | 4 | session budget at 32 pages | input cap, 4 of 8 files unread |

What it settles: the session budget was the first limit for a
wide-window model, as predicted, and [D1084](../decisions/d1084.md)
replaces it with one that follows the diff. What it adds to the list
above:

- **An input-cap stop discards the attempt.** The refused attempt ends
  with no findings. The finalize reserve covers the other limits, and
  no finalize turn fits a history that is already over the cap. Masking
  is what would leave room for one.
- **Batching reaches the cap sooner.** The meter bounds a turn's new
  bytes at one token each until a response reports them, about two and
  a half times their cost at this density. Four pages in one turn were
  refused on a diff that a page a turn finished.
- **The turn cap is close behind.** A page-a-turn read of the 1.48 MB
  diff took 49 of the default 50 turns.

## Built 2026-12-08: option 1

Option 1 is built, offline, as [D1085](../decisions/d1085.md), in the
recommended shape above with three differences. The trigger and the
batching threshold are shares of the input room the model names (0.5
and 0.1), not token counts. The placeholder does not name the path or
offsets: the model's own call above it already does, and the note is
controller text outside a fence, so it repeats nothing from the pull
request. And the meter is not told about a mask: `InputTokenMeter.bound`
now takes the smaller of the usage estimate and the request's own
bytes, both upper bounds, and the bytes are what a mask shrinks. Item 3
of "Where the limit bites" describes the meter before that change.

The same fixture, with masking off and on:

| Window (tokens) | Diff | Pages a turn | Masking off | Masking on |
|---|---|---|---|---|
| 200,000 | 742 KB (1.5 windows) | 1 | input cap | read in full, 25 turns |
| 200,000 | 742 KB (1.5 windows) | 4 | input cap | input cap, at the third request |
| 200,000 | 298 KB (0.6 window) | 4 | input cap | read in full, 5 turns |
| 1,000,000 | 3.7 MB (1.5 windows) | 4 | input cap | read in full, 31 turns, bound at most 863,428 of 984,000 |
| 1,000,000 | 3.7 MB (1.5 windows) | 1 | input cap | turn cap at 50 turns |

What the runs add: the batching finding above is now the binding one
on a narrow window (the second row is refused before any file's chain
is complete, so nothing is maskable); files read side by side hold the
bound high until their chains end (the fourth row); and the turn cap,
not the window, stops a very large page-a-turn read. None of this was
run against a model, so the main unknown listed under item 7 — whether
a lens keeps enough of its own conclusions once pages are masked — is
still unmeasured.

## Built 2026-12-08: deferral and read turns

[D1091](../decisions/d1091.md) answers the second and fifth rows of
the table above, offline. A `diff_file` call past the next request's
room is deferred a turn instead of run, so the narrow batched read
finishes in 11 turns; and a turn that reads a new page past a file's
first is not counted against the turn or call cap, so the wide page-a-turn read
finishes in 121. The 0.6-window batched read now also finishes with
masking off. The fixture prices every call at a fixed cent, so the
dollars and minutes a long read costs are still unmeasured.

## Built 2026-12-08: a finalize turn on the input cap

[D1094](../decisions/d1094.md) answers "An input-cap stop discards the
attempt" above, offline. A request bounded past the input room gives
up its oldest read diff pages, as few as make room, and the next turn
is a finalize, so the attempt ends with a judged reply instead of none.
One file of 1.5 windows, which the ordinary mask cannot help because
its chain is open, now ends partial with its finding kept. The file is
still not read in full; that is Q25's per-file fan-out.

## Not confirmed

- Whether OpenRouter's `/messages` endpoint forwards `context_management`
  upstream, and whether chat completions rejects or silently drops the
  field.
- The pinned model's actual `context_length` on the pinned route: it is
  read from OpenRouter's catalog at run time and was not fetched here.
- The exact placeholder Claude sees for a cleared tool result.
- Claude Code's trigger for clearing old tool results.
- Any measurement of masking or summarizing on code review, and any
  direct replication of *The Complexity Trap*.
- The Chroma and *Lost in the Middle* wording, and LOCA-bench's
  averaged column, which did not match a recomputation of its Claude
  row.
- How CodeRabbit, Greptile and Sourcery handle overflow internally.
