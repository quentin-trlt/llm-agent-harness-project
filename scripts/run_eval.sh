#!/usr/bin/env bash
# Runs the annotated scenarios for the current LLM_PROVIDER and writes artifacts/<provider>/evaluation_<split>.json.
# With Ollama, every model answer is also recorded to artifacts/replay/ so `LLM_PROVIDER=replay` can rerun it offline.
set -euo pipefail
provider="${LLM_PROVIDER:-mock}"
record=""
if [ "$provider" = "ollama" ]; then
  record="--record artifacts/replay"
fi
for split in dev test; do
  # shellcheck disable=SC2086
  RFQ_ARTIFACTS_DIR="artifacts/${provider}" rfq-agent evaluate --split "$split" --out "artifacts/${provider}/evaluation_${split}.json" $record
done
