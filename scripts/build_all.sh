#!/usr/bin/env bash
# Rebuild every corpus from its profile. Deterministic: same profile and seed
# produce a byte-identical corpus, which matters because the corpus is the
# cached prompt prefix and a changed byte silently costs every /ask its cache hit.
set -euo pipefail
cd "$(dirname "$0")/../generator"
for p in profiles/*.yaml; do
  python3 build_corpus.py --profile "$p" --out ../corpus "$@"
done
