#!/usr/bin/env bash
set -euo pipefail

TARGET_URL="${TARGET_URL:-http://localhost:8080}"
DURATION="${DURATION:-30s}"
OUTPUT_DIR="${OUTPUT_DIR:-results}"
mkdir -p "$OUTPUT_DIR"

for users in 1 5 10 25 50 75 100; do
  echo "Running ${users} concurrent users against ${TARGET_URL} for ${DURATION}"
  locust -f benchmarks/locustfile.py \
    --host "$TARGET_URL" \
    --headless \
    --users "$users" \
    --spawn-rate "$users" \
    --run-time "$DURATION" \
    --csv "${OUTPUT_DIR}/sweep-${users}" \
    --only-summary
done

