# Toy script demo (Mode B)

This demo uses made up data. It is a small bash and awk script that reads an orders CSV and writes `out/orders.csv` and `out/summary.csv`, and a Python port of it. I put six differences into the port on purpose. Each one only shows up on one of the inputs, so each case catches exactly one difference. The old script reads a blank `qty` as 0, so the crash case only breaks the new one.

| Case | Planted difference | What Blindspot reports |
|---|---|---|
| constant | the food tax rate changed | `changed_cells` on `tax` in `out/orders.csv` |
| dropped | a row with qty 0 is skipped | `missing_rows` in `out/orders.csv` |
| rounding | tax is cut off, not rounded | `changed_cells` on `tax` in `out/orders.csv` |
| crash | a blank qty raises an error | `new_crash` on the exit code |
| reordered | the note column moves to the end | cosmetic `schema` in `out/orders.csv` |
| missing | no `summary.csv` for an empty input | `missing_file` for `out/summary.csv` |
| clean | none | `MATCH` |

Run it from this folder.

```bash
bash run-demo.sh
```

Here is what the script does, in order.

1. It deletes any cases recorded here before, then records the seven cases by running the old script on each input.
2. It runs `learn`. The old script prints its process id, so the learned rules get a `pid` mask for stdout.
3. It runs `self-check`, which runs the old script against itself. This passes, which tells you the rules and the sandbox are fine.
4. It runs `verify`, which runs the new script on the same cases. The clean case matches and the other six mismatch, so `verify` exits with code 1. The demo script ends with that exit code on purpose.

Blindspot gives evidence on these outputs, not proof. It is independent and not affiliated with anyone.