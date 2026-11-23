#!/usr/bin/env bash
# Simpan satu folder ke repositori: bash alat/commit_folder.sh <folder> "<pesan commit>"
set -euo pipefail
folder="$1"; pesan="$2"
[ -d "$folder" ] || { echo "folder $folder tidak ada, tidak ada yang disimpan"; exit 0; }
git config user.name "sistem-ihsg-bot"
git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
git add "$folder"
if git diff --cached --quiet; then
  echo "tidak ada perubahan di $folder"; exit 0
fi
git commit -m "$pesan"
for i in 1 2 3; do
  git pull --rebase --autostash && git push && exit 0
  sleep 5
done
exit 1
