# The old script. Reads an orders CSV and writes out/orders.csv and out/summary.csv.
# Usage, bash legacy/report.sh data/clean.csv
set -eu
input="$1"
mkdir -p out
awk -F, '
NR == 1 {
  for (i = 1; i <= NF; i++) col[$i] = i
  print $0 ",total,tax" > "out/orders.csv"
  next
}
{
  qty = $(col["qty"]) + 0
  price = $(col["price"]) + 0
  total = qty * price
  rate = ($(col["category"]) == "food") ? 0.05 : 0.08
  printf "%s,%.2f,%.2f\n", $0, total, total * rate > "out/orders.csv"
  rows++
  grand += total
}
END {
  printf "metric,value\nrows,%d\ngrand_total,%.2f\n", rows, grand > "out/summary.csv"
  printf "processed %d rows\n", rows
}' "$input"
echo "worker pid $$"