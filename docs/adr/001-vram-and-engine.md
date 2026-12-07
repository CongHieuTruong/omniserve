# ADR 001: VRAM profiles and inference engine

- Status: Accepted
- Date: 2026-12-07

## Context

OmniServe is intended to run on both a small local GPU and a larger cloud GPU.
The inference process must expose an OpenAI-compatible API so that the gateway
and benchmark client do not depend on engine-specific request formats.
VRAM availability constrains model size, context length, KV cache capacity, and
concurrency.

## Decision

- Use vLLM's OpenAI-compatible server as the primary inference engine.
- Keep model ID, GPU memory utilization, and maximum context length
  configurable through environment variables.
- Provide `Qwen/Qwen2.5-1.5B-Instruct` with a 4096-token context as the
  conservative `local-8gb` starting profile.
- Document `Qwen/Qwen2.5-7B-Instruct` with an 8192-token context as the
  `cloud-24gb` starting profile; the operator must set these values in `.env`.
- Retain a separate, naive Transformers server as an A/B baseline. It is not
  intended for production throughput.

## Consequences

- The same gateway API can front either engine; `UPSTREAM_URL` selects it.
- The Compose stack requires NVIDIA Container Toolkit and compatible NVIDIA
  hardware.
- Suggested profiles are not fit guarantees. Operators must validate model
  loading, KV-cache headroom, prompt lengths, and concurrent load on their
  actual GPU.
- Benchmark values must be collected on the target hardware; no performance
  claims are baked into the example documentation.

