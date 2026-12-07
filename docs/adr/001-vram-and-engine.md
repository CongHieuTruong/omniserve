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
- Pin the server image to vLLM 0.34.0, which provides the required
  `--enable-per-request-metrics` flag.
- Require AWQ quantization and prefix caching; enable per-request response
  timings for OpenAI-compatible requests.
- Keep model ID, quantization, GPU memory utilization, data type, and maximum
  context length configurable through environment variables.
- Provide `Qwen/Qwen2.5-3B-Instruct-AWQ`, 0.80 GPU utilization, and a
  2048-token context as the conservative `local-8gb` starting profile.
- Document 0.82 GPU utilization and a 4096-token context as a
  `cloud-24gb` starting profile; the operator must set these values in `.env`.
- Retain a separate, naive Transformers server as an A/B baseline. It is not
  intended for production throughput. Its optional Qwen2.5-VL mode preprocesses
  OpenAI image URLs and base64 data URLs using the Hugging Face processor.

## Consequences

- The same gateway API can front either engine; `UPSTREAM_URL` selects it.
- The gateway forwards OpenAI multimodal message bodies without modifying them;
  the model engine must support the selected vision checkpoint.
- The Compose stack requires NVIDIA Container Toolkit and compatible NVIDIA
  hardware.
- Suggested profiles are not fit guarantees. Operators must validate model
  loading, KV-cache headroom, prompt lengths, and concurrent load on their
  actual GPU.
- Benchmark values must be collected on the target hardware; no performance
  claims are baked into the example documentation.

