#!/usr/bin/env bash
# Simpan folder snapshot/ ke repositori. Dipakai workflow pagi/siang/sore.
set -euo pipefail
git config user.name "sistem-ihsg-bot"
git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
git add snapshot
if git diff --cached --quiet; then
  echo "tidak ada perubahan snapshot"; exit 0
fi
git commit -m "snapshot $1 $(date +%F)"
for i in 1 2 3; do
  git pull --rebase --autostash && git push && exit 0
  sleep 5
done
exit 1
