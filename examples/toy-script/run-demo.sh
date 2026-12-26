#!/usr/bin/env bash
# Records the seven toy cases, learns the noise and checks the migrated script against the old one.
# The last step reports six planted differences, so this script ends with exit code 1 on purpose.
set -u
cd "$(dirname "$0")"
rm -rf cases out .blindspot blindspot.rules.yaml
mkdir -p cases .blindspot
for name in clean constant dropped rounding crash reordered missing; do
  rm -rf out
  blindspot record --name "$name" -- bash legacy/report.sh "data/$name.csv"
done
rm -rf out
blindspot learn
blindspot self-check
blindspot verify