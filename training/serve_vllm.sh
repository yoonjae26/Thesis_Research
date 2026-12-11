#!/usr/bin/env bash
# One vLLM server for both models: the base Qwen3-32B (FP8 on the fly) as "qwen3-32b-base" and the
# fine-tuned LoRA adapter as "research-agent-ft". Binds to 127.0.0.1 only by default (set HOST to change).
#   BASE_MODEL=/path/to/Qwen3-32B VLLM_API_KEY=... CUDA_VISIBLE_DEVICES=0 bash training/serve_vllm.sh
set -euo pipefail
cd "$(dirname "$0")/.."
[ -n "${VLLM_ENV:-}" ] && export PATH=$VLLM_ENV/bin:$PATH   # optional: venv that has vllm
export CUDA_VISIBLE_DEVICES=${CUDA_VISIBLE_DEVICES:-0}
API_KEY=${VLLM_API_KEY:?set VLLM_API_KEY}
ADAPTER=${ADAPTER:-training/models/research-agent-qwen3-32b-sft-v2/adapter}
BASE_MODEL=${BASE_MODEL:?set BASE_MODEL to the Qwen3-32B folder}
exec vllm serve "$BASE_MODEL" --quantization fp8 \
  --host "${HOST:-127.0.0.1}" --port "${PORT:-8000}" --api-key "$API_KEY" --served-model-name qwen3-32b-base \
  --enable-lora --max-lora-rank 32 --lora-modules "research-agent-ft=$ADAPTER" \
  --max-model-len 24576 --gpu-memory-utilization "${GPU_UTIL:-0.88}" --enable-prefix-caching --reasoning-parser qwen3
