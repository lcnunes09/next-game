#!/usr/bin/env bash
# Convert a LoRA adapter + base model to GGUF for Ollama import.
# Requirements: llama.cpp installed (https://github.com/ggerganov/llama.cpp)
#
# Usage:
#   ./convert_to_gguf.sh \
#     --base-model mistralai/Mistral-7B-Instruct-v0.2 \
#     --adapter ./gaming-lora-adapter \
#     --output ./gaming-model-gguf

set -euo pipefail

LLAMA_CPP_DIR="${LLAMA_CPP_DIR:-$HOME/llama.cpp}"
BASE_MODEL=""
ADAPTER=""
OUTPUT_DIR="./gaming-model-gguf"

while [[ $# -gt 0 ]]; do
  case $1 in
    --base-model) BASE_MODEL="$2"; shift 2;;
    --adapter) ADAPTER="$2"; shift 2;;
    --output) OUTPUT_DIR="$2"; shift 2;;
    *) echo "Unknown arg: $1"; exit 1;;
  esac
done

if [[ -z "$BASE_MODEL" || -z "$ADAPTER" ]]; then
  echo "Usage: $0 --base-model <path_or_hf_id> --adapter <path> [--output <path>]"
  exit 1
fi

mkdir -p "$OUTPUT_DIR"

echo "Step 1: Merging LoRA adapter into base model…"
python3 - <<PYEOF
from peft import AutoPeftModelForCausalLM
from transformers import AutoTokenizer
import torch

print("Loading adapter and merging…")
model = AutoPeftModelForCausalLM.from_pretrained(
    "$ADAPTER",
    device_map="auto",
    torch_dtype=torch.float16,
)
model = model.merge_and_unload()

print("Saving merged model…")
model.save_pretrained("$OUTPUT_DIR/merged", safe_serialization=True)

tokenizer = AutoTokenizer.from_pretrained("$ADAPTER")
tokenizer.save_pretrained("$OUTPUT_DIR/merged")
print("Merged model saved.")
PYEOF

echo "Step 2: Converting to GGUF format…"
python3 "$LLAMA_CPP_DIR/convert_hf_to_gguf.py" \
  "$OUTPUT_DIR/merged" \
  --outtype f16 \
  --outfile "$OUTPUT_DIR/gaming-model-f16.gguf"

echo "Step 3: Quantizing to Q4_K_M…"
"$LLAMA_CPP_DIR/build/bin/llama-quantize" \
  "$OUTPUT_DIR/gaming-model-f16.gguf" \
  "$OUTPUT_DIR/gaming-model-q4_k_m.gguf" \
  Q4_K_M

echo ""
echo "GGUF ready: $OUTPUT_DIR/gaming-model-q4_k_m.gguf"
echo "Now run: ollama create nextgame -f $PWD/Modelfile"
