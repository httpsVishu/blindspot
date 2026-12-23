# Fee table demo (Mode A)

Synthetic data only. Nothing here comes from any real firm or system.

A fee job produces `fees.csv` (200 rows) and `summary.json`. The candidate run has one
declared change and two silent ones.

- Declared. Fees for CL and NG go up 10 percent and the summary total follows.
- Silent. The rounding rule changed from half up to half even, so `billed` moves on many rows.
- Silent. One row (HG, 2026-07) is gone.

`current_a` and `current_b` are two back-to-back runs of the current job. They differ only by
noise, a run id column, a timestamp in the summary and the row order.

Run these from this folder. Blindspot reads `blindspot.yaml` here.

```bash
# 1. Without noise rules the report drowns in noise
blindspot diff --current current_a --candidate candidate --expected expected.yaml

# 2. Learn the noise from the two current runs
blindspot learn-noise --current current_a --current2 current_b

# 3. Same check with the learned rules. 2 expected, 2 attention, 0 unused
blindspot diff --current current_a --candidate candidate \
  --expected expected.yaml --rules blindspot.rules.yaml

# 4. The summary was not regenerated, so a declared change did not happen
blindspot diff --current current_a --candidate candidate_stale_summary \
  --expected expected.yaml --rules blindspot.rules.yaml
```

`python generate.py` rebuilds the four data folders. The output is deterministic.

Blindspot gives evidence on these outputs, not proof. It is independent and not affiliated
with anyone.