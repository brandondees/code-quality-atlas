# Research — Claude Code on a session longer than one context window

> Not a taxonomy cluster. Filed 2026-11-12 as the benchmark for Atlas's
> agentic per-call limits. **Re-read and corrected 2026-12-08**: every
> claim below was checked that day against the raw markdown of the page
> it cites (`https://code.claude.com/docs/en/<page>.md`), and the
> "Changed since 2026-11-12" list names what moved. Citations are
> Anthropic's Claude Code docs. Nothing here was built into the lens
> loop when it was filed; the first follow-up has since been built
> (see the last section). The wider comparison (provider APIs, other harnesses, the
> measured evidence, and what it means for Q26) is
> [`long-diff-context-management.md`](long-diff-context-management.md).

Hard caps exist to stop a runaway call. They are not a way to make a
review shallower than the change needs. Claude Code's own session
routines are the comparison: how a long agentic session stays inside a
model window, how turn and dollar limits stop it, and how the operator
can tell which limit fired.

## Changed since 2026-11-12

Six statements in the first filing no longer match the pages.

1. **The default compaction point.** The note said native-1M models
   compact at about 967K. The model-config page now says they "compact
   near 400K tokens by default or later in some cases", and that on
   `auto` at 400K "compaction runs at about 367K tokens". About 967K
   applies after `/autocompact 1M`.
2. **Old tool results are cleared separately from compaction.** The
   note said there was no separate mechanism in the pages it read. That
   is still true of those four pages, but the costs page and the
   statusline page name one: a cache miss is counted as an expected
   rebuild when Claude Code "has itself just rewritten the conversation,
   by compaction or by clearing old tool results from context". No page
   read gives its trigger, threshold, or a setting.
3. **An unrecognized model id** is assumed to be a 1M window, not 200K
   ("Before v2.1.323, Claude Code assumed 200K by default").
4. **The window's upper bound.** No 1,000,000 ceiling is stated for
   `CLAUDE_CODE_AUTO_COMPACT_WINDOW` or the subagent
   `autoCompactWindow`; the only stated ceiling is the model's own
   window.
5. **Subagent window precedence.** The variable no longer simply wins:
   the subagent uses the lowest of its `autoCompactWindow`, the model's
   window, and the window the variable sets ("Before v2.1.312, the
   field had no effect while the variable set the window").
6. **The status-line percentage.** `used_percentage` is now measured
   against the auto-compact window in a local session, or against
   `context_window_size` when auto-compact is off ("Before v2.1.336,
   `used_percentage` was a percentage of `context_window_size`").

## What Claude Code does

Pages read 2026-12-08:

- [Explore the context window](https://code.claude.com/docs/en/context-window)
- [Model configuration](https://code.claude.com/docs/en/model-config)
- [Create custom subagents](https://code.claude.com/docs/en/sub-agents)
- [CLI reference](https://code.claude.com/docs/en/cli-reference)
- [Prompt caching](https://code.claude.com/docs/en/prompt-caching)
- [Manage costs](https://code.claude.com/docs/en/costs)
- [How Claude Code works](https://code.claude.com/docs/en/how-claude-code-works)
- [Tools reference](https://code.claude.com/docs/en/tools-reference)
- [Hooks](https://code.claude.com/docs/en/hooks)
- [Status line](https://code.claude.com/docs/en/statusline)

**Context and compaction.** With automatic compaction on, Claude Code
"compacts automatically as you approach the [auto-compact window], so a
long conversation doesn't end your session". That is not true with
auto-compaction off: under `CLAUDE_CODE_DISABLE_1M_CONTEXT=1`, a native
1M model then stops "at the 200K boundary with the context-limit error
instead of compacting". `DISABLE_COMPACT` "disables all compaction";
`DISABLE_AUTO_COMPACT` turns off the automatic and idle passes and
leaves `/compact`. The automatic pass "works the same way as the
`/compact` step". `/compact` can take a focus instruction, `/rewind`
can summarize from a chosen message or up to it, and `/clear` drops the
conversation. `/autocompact`, `autoCompactWindow`, `--autocompact`
(v2.1.221 or later) and `CLAUDE_CODE_AUTO_COMPACT_WINDOW` set the
window; the variable takes precedence over the other three, and
whichever way it is set, Claude Code "caps it at the model's context
window". A value that reads below 100,000 is treated as the smaller of
100,000 and the model's window; a value that is not a usable size is
ignored.

With no window set, compaction runs when the conversation reaches the
model's context limit, except: models with a native 1M window (Fable,
Sonnet 5 and later, Haiku 5.5, Opus 4.7 and later) compact near 400K by
default; Sonnet 4.6 and Opus 4.6 without extended context compact at
the 200K boundary; `CLAUDE_CODE_DISABLE_1M_CONTEXT=1` makes a native 1M
model compact at 200K; and cloud sessions "can compact before these
thresholds". `claude -p` and Agent SDK sessions with no window set use
`auto`, "a size that Anthropic tunes per model"
([headless](https://code.claude.com/docs/en/headless)).

**What survives.** Compaction keeps the system prompt and output style,
re-injects the project-root CLAUDE.md, unscoped rules, auto memory, and
a plan written in plan mode, rebuilds skill descriptions (v2.1.304 or
later), and re-reads up to five files the session read or edited, most
recently modified first. A file over 5,000 tokens comes back as a path
reference without its content. Invoked skill bodies are re-injected,
capped at 5,000 tokens each and 25,000 in all, oldest dropped first.
Hook output added earlier is summarized with the rest. The summary
"keeps your requests and key code snippets, but detailed instructions
from early in the conversation may be lost". A "Compact Instructions"
section in CLAUDE.md, a `/compact` focus, or a `PreCompact` hook's
stdout (under 10,000 characters) steers what the summary keeps.

**The thrash guard.** "If a single file or tool output is so large that
context refills immediately after each summary, Claude Code stops
auto-compacting after a few attempts and shows an error instead of
looping."

**Compaction and the prompt cache.** "Compaction replaces your message
history with a summary. This invalidates the conversation layer". The
summary is produced by a separate request that "repeats your
conversation's system prompt, tools, and the history being summarized",
so "while the cache is warm, that request reads your prefix from the
cache". Rewinding, by contrast, "truncates back to a prefix that is
already cached".

**Large tool output is bounded at the source.** A Bash result is inline
"up to roughly 30,000 characters by default"; past that the model gets
a saved file's path "plus a preview of up to 2,000 characters". One
Read call "returns at most 25,000 tokens" by default and refuses a
whole file over 256 KB, "so Claude reads a larger file in pages with
`offset` and `limit`".

**Subagents.** A subagent "starts with a fresh, isolated context
window", sized by its own model. A delegation for a large read keeps
those file contents in the subagent: "Only the summary and a small
metadata trailer come back." Spend still counts toward the same usage
limits as the parent. `maxTurns` stops the subagent and, on v2.1.246 or
later, marks the returned output partial so it can be resumed.
`autoCompactWindow` in frontmatter (100,000 or more, v2.1.296 or later)
only lowers that subagent's window. A compaction is logged with subtype
`compact_boundary` and a `preTokens` count.

**Turn and cost limits.** In print mode, `--max-turns` limits agentic
turns and has no default. `--max-budget-usd` stops the run when Claude
Code's client-side cost estimate reaches the amount. The doc says that
estimate can differ from the bill, that subagent spend counts, and that
spend can pass the cap, so the operator should leave headroom. The
cap-enforcement behaviors it names (a later subagent fails with `Budget
limit reached`, and background subagents are stopped) require v2.1.217
or later. Totals restored with `--continue` or `--resume` do not count
toward that cap.

**Diagnostics.** `/context` shows a breakdown of the current session.
The status line's `used_percentage` is measured as item 6 above says;
its `expected_rebuilds` field counts "cache rebuilds that followed a
compaction or a clearing of old tool results".

## What Atlas does today

Read from `atlas_reviewer/` at main `4fdff541`, not run live.

| Claude Code | Atlas |
|---|---|
| Window from the model; by default a native-1M model compacts near 400K, well before the window fills. With auto-compaction off under `CLAUDE_CODE_DISABLE_1M_CONTEXT=1`, the session stops at the 200K boundary | The agentic per-call input cap is the pinned model's catalog `context_length` minus the output reserve. The output cap defaults to `max_completion_tokens`. There is no compaction; since D1085 read diff pages are replaced by a note on the paged path (next row). A prompt that does not fit is refused before it is sent. |
| History is summarized; old tool results are also cleared; up to five recent files are re-read | On the paged path, every later turn resends the system prompt and every tool result so far, except that since D1085 the diff pages of files already read in full are replaced by a short controller note once the request reaches half the model's input room. On the shared-prefix path (D65: the diff takes at most `DEFAULT_DIFF_PREFIX_SHARE`, 0.5, of the input room) the whole diff rides the cached prefix and is not paged. |
| A tool result is bounded at the source and the rest is read in pages | The same: a `diff_file` page is at most 32 KiB, and one attempt's bridge session shows at most 1 MiB over at most 64 calls (`SessionLimits`). |
| Subagent keeps a large read out of the parent | Each lens is its own conversation and does not see another lens's tool results; up to `pool_size` lenses run at once (1 to 16). Inside one lens, tool results stay in that lens's history. |
| `--max-turns`, no default; `--max-budget-usd` can be passed by the estimate | 50 turns, 50 calls, a $5 reservation, 20 minutes per lens and 60 minutes per review, all overridable, with the review-wide numbers derived per planned lens (D68). The loop reserves the worst case and refuses before the call, so a call is not sent once the reservation would be exceeded. |
| `/context`, and a status percentage of the auto-compact window | A stop names the limit, the configured value, the observed or needed value, and the flag or `ATLAS_*` variable that changes it. The ledger stores those four fields. The status line's `limit_stop` is that object, or null. |

The one-shot path is unchanged in its ceilings: 3 calls, $3.00, and a
200,000 input cap (D25). Its reservation prices the whole output cap at
the higher of the completion and reasoning rates -- one rate per token,
not their sum (D82 amends D43's Update) -- because OpenRouter's
`reasoning.max_tokens` is a hint. The agentic path sends the same kind
of hint and does not price from it.

## Follow-ups, not built here

The three follow-ups the first filing listed -- drop already-read diff
pages, a summary turn before the input cap refuses, and a per-lens
subagent -- are Q26. They are compared against the provider mechanisms,
other harnesses and the measured evidence in
[`long-diff-context-management.md`](long-diff-context-management.md),
which also records two constraints this note missed: the bridge's
session budget is a second limit on a paged read, independent of the
window (it came first for a wide window in that note's measurement),
and the input-token meter and the prompt cache both assume history
only grows.

The first of the three, dropping already-read diff pages, was built
offline on 2026-12-08 ([D1085](../decisions/d1085.md)). The other two
are not built.
