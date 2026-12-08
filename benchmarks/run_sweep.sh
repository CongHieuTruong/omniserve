#!/usr/bin/env bash
set -euo pipefail

TARGET_URL="${TARGET_URL:-http://localhost:8080}"
DURATION="${DURATION:-30s}"
OUTPUT_DIR="${OUTPUT_DIR:-results}"
ENGINE="${ENGINE:-vllm}"
BENCH_PROMPTS="${BENCH_PROMPTS:-100}"
CONCURRENCY_LEVELS="${CONCURRENCY_LEVELS:-1 10 25 50 75 100}"
SPAWN_RATE="${SPAWN_RATE:-}"
if [[ -z "${MODEL_ID:-}" ]]; then
  MODEL_ID="$(python -c 'import json,sys,urllib.request; print(json.load(urllib.request.urlopen(sys.argv[1].rstrip("/") + "/v1/models", timeout=5))["data"][0]["id"])' "$TARGET_URL")"
fi
export MODEL_ID
read -r -a concurrency_levels <<< "$CONCURRENCY_LEVELS"
if [[ "${#concurrency_levels[@]}" -eq 0 ]]; then
  echo "CONCURRENCY_LEVELS must contain at least one positive integer" >&2
  exit 2
fi
mkdir -p "$OUTPUT_DIR"

for users in "${concurrency_levels[@]}"; do
  if [[ ! "$users" =~ ^[1-9][0-9]*$ ]]; then
    echo "Invalid concurrency level: $users" >&2
    exit 2
  fi
  stage_spawn_rate="${SPAWN_RATE:-$users}"
  result_file="${OUTPUT_DIR}/locust-${ENGINE}-${users}.json"
  echo "Running ${users} concurrent users against ${TARGET_URL} for ${DURATION}"
  BENCHMARK_RESULT_JSON="$result_file" \
  BENCHMARK_ENGINE="$ENGINE" \
  BENCHMARK_CONCURRENCY="$users" \
  DURATION="$DURATION" \
  PROMETHEUS_URL="${PROMETHEUS_URL:-}" \
  locust -f benchmarks/locustfile.py \
    --host "$TARGET_URL" \
    --headless \
    --users "$users" \
    --spawn-rate "$stage_spawn_rate" \
    --run-time "$DURATION" \
    --csv "${OUTPUT_DIR}/sweep-${users}" \
    --only-summary

  completed_requests="$(python -c 'import json,sys; print(json.load(open(sys.argv[1], encoding="utf-8"))["requests"]["total"])' "$result_file")"
  if [[ ! "$completed_requests" =~ ^[1-9][0-9]*$ ]]; then
    echo "No completed chat requests at concurrency ${users}; stopping sweep. Partial-stream metrics are not a completed-request benchmark." >&2
    exit 1
  fi

  if [[ "$ENGINE" == "vllm" && "${RUN_VLLM_BENCH:-1}" == "1" ]]; then
    result_name="vllm-bench-${users}.json"
    docker compose exec -T vllm vllm bench serve \
      --backend openai-chat \
      --base-url http://gateway:8080 \
      --endpoint /v1/chat/completions \
      --model "$MODEL_ID" \
      --dataset-name random \
      --input-len 256 \
      --output-len 128 \
      --num-prompts "$BENCH_PROMPTS" \
      --max-concurrency "$users" \
      --percentile-metrics ttft,itl,tpot,e2el \
      --metric-percentiles 50,90,99 \
      --save-result \
      --result-dir /tmp \
      --result-filename "$result_name"
    docker compose cp "vllm:/tmp/${result_name}" "${OUTPUT_DIR}/${result_name}"
  fi
done

