# Fee table demo (Mode A)

This demo uses made up data. Nothing in it comes from a real system.

The fake fee job writes two files, `fees.csv` with 200 rows and `summary.json`. The candidate run has one change that was declared and two that nobody declared.

- The declared change is that fees for CL and NG go up 10 percent and the summary total follows.
- The first silent change is the rounding rule, which went from half up to half even. Because of that, the `billed` column moves on a lot of rows.
- The second silent change is that the row for HG in 2026-07 is gone.

`current_a` and `current_b` are two runs of the current job taken back to back. The only things that differ between them are noise, which is a run id column in `fees.csv`, a timestamp in `summary.json` and the order of the rows. That is why Blindspot can learn them as noise.

Run the commands below from this folder. Blindspot reads the `blindspot.yaml` that sits here.

```bash
# 1. A plain check with no noise rules, so the real changes are mixed in with the noise
blindspot diff --current current_a --candidate candidate --expected expected.yaml

# 2. Learn the noise from the two runs of the current job
blindspot learn-noise --current current_a --current2 current_b

# 3. The same check with the learned rules (2 expected, 2 unexpected, 0 unused)
blindspot diff --current current_a --candidate candidate \
  --expected expected.yaml --rules blindspot.rules.yaml

# 4. A candidate whose summary was never regenerated, so a declared change did not happen
blindspot diff --current current_a --candidate candidate_stale_summary \
  --expected expected.yaml --rules blindspot.rules.yaml
```

If you want to rebuild the four data folders, run `python generate.py`. It gives the same files every time.

Blindspot gives evidence on these outputs, not proof. It is independent and not affiliated with anyone.