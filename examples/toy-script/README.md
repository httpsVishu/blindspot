# Toy script demo (Mode B)

Synthetic data only. An old bash and awk script is ported to Python. The port carries six
planted differences. Each one only shows on one input, so one case catches one difference.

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

It records the seven cases with the old script, runs `learn` (the old script prints its process
id, so the rules file gets a `pid` mask), runs `self-check` (old against old, passes) and runs
`verify` (new against old, `FAIL` with six mismatching cases). The last command exits with code 1.

Blindspot gives evidence on these outputs, not proof.