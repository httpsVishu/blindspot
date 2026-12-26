# Limits and choices

Blindspot gives evidence on the outputs it sees. It never proves equivalence.

## Known limits

- **Outputs only.** Side effects, timing and anything undeclared are not seen.
- **Inputs seen.** Few inputs mean weak evidence. Record cases that cover the paths you care about.
- **No network isolation.** Scripts that call out are out of scope. So are scripts that change external state, such as databases or queues.
- **Trusted scripts only.** Blindspot runs the arbitrary commands you give it.
- **Noise across days or machines.** Back-to-back runs do not show it. Run `learn` or `learn-noise` again on another day.
- **Generous rules.** A learned mask applies wherever its pattern matches. The rules file is the review surface and `self-check` is the safety net.
- **Stale outputs.** `record` runs in your real folder and collects the declared output files afterwards. Delete old outputs before you record.
- **Empty folders** in recorded inputs are not copied.
- **Declared changes can become busywork.** `blindspot expect --from-diff` drafts the file for you.

## Choices where the spec was silent

Output formats and kinds
- CSV findings are one per changed column. JSON findings are one per changed path.
- A binary difference is `binary_diff` with status `UNKNOWN`. An unparseable file is `unparseable` with status `UNKNOWN`.
- CSV row order is never compared. Text order is, unless the rules say otherwise.
- A `text_lines` expectation also covers `whitespace_only` and `order_only` findings.
- `new_crash` cannot be declared in `expected.yaml`.

Matching
- The first expectation that passes every check claims a finding.
- Caps are checked per expectation and per artifact, over the distinct rows of all findings it claims.
- `where` is matched on the current row. For extra rows the candidate row is used.

Noise learning
- The steps run in the spec order and stop when the snapshots match. The order test runs once more after the masks.
- A column becomes volatile when its cells change to non-numbers. Numeric changes go to the jitter test.
- The jitter tolerance is ten times the largest relative gap, capped at `1e-6`. Larger numeric changes make an artifact unstable.
- Unstable artifacts get no rule and show up as differences in `diff`.
- Mask patterns are defined in `src/blindspot/masks.py`.

Mode B
- Rules from all cases are merged. Masks and volatile columns are united, the widest tolerance wins.
- Golden holds the raw outputs of the first of the K runs.
- An unstable case gets an `unstable.json` marker. `verify` skips it and leaves it out of the verdict.
- Without an expected file the verdict is `PASS` or `FAIL`. With one it is `CLEAN`, `EXPECTED_ONLY` or `ATTENTION`.
- A `NEW_TIMEOUT` or `ERROR` case always fails the run.