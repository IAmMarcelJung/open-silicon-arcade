#!/bin/sh
# check_bitstreams.sh: verify every pinned bitstream package against its SHA256SUMS.
# Package dirs: bitstreams/<chip>/<name>-<hash>/; <chip>/fabric/ holds the shared flow files, not a package.
set -e
cd "$(dirname "$0")/../bitstreams"
n=0
for d in */*/; do
  case $d in */fabric/) continue ;; esac
  [ -f "$d/SHA256SUMS" ] || { echo "no SHA256SUMS in package $d"; exit 1; }
  (cd "$d" && sha256sum -c --quiet SHA256SUMS) || { echo "MISMATCH in $d"; exit 1; }
  n=$((n + 1))
done
echo "bitstream packages OK ($n)"
