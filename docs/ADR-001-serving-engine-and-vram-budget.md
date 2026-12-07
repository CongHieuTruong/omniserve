# ADR-001: Serving engine and VRAM budget

- Status: Accepted
- Date: 2026-12-07

## Context

OmniServe serves one OpenAI-compatible language model behind a gateway. The
local target includes an 8 GiB GPU, where weights, CUDA workspaces, KV cache,
and other GPU users compete for a fixed memory budget. The project needs
streaming, continuous batching, and observable request latency without
introducing a general multi-model serving platform.

## Decision

Use vLLM as the primary engine and keep a separate Transformers server only as
an A/B benchmark baseline. vLLM provides the OpenAI-compatible API, Paged
Attention/KV-cache management, continuous batching, prefix caching, and
serving metrics required by this project in one serving runtime. Triton is a
capable general-purpose inference platform, but operating a Triton server plus
an LLM backend would add another deployment/configuration layer without
benefiting this single-model, OpenAI-compatible workload. This is a scope and
operability decision, not a claim that Triton cannot serve LLMs.

## 8 GiB VRAM budget

The local profile sets `--gpu-memory-utilization 0.80` and
`--max-model-len 2048`. For a device reporting 8192 MiB, the vLLM target is
approximately:

| Budget item | Approximate amount | Notes |
| --- | ---: | --- |
| Total device memory | 8192 MiB | Confirm the actual capacity with the target GPU. |
| vLLM memory target (80%) | 6554 MiB | Shared by model weights, CUDA/runtime workspaces, activations, and KV cache. |
| Outside the target (20%) | 1638 MiB | Headroom for the OS/display, other GPU clients, and measurement variance; not a hard reservation. |

The engine's working constraint is:

```text
weights + runtime/workspaces + activations + KV cache <= vLLM memory target
```

The KV cache receives only the memory left after loading weights and runtime
allocations. A 2048-token context bounds per-request cache growth; concurrency
must still be constrained by actual KV-cache capacity and measured on the
target card. Prefix caching can reuse matching prefixes, but does not create
additional VRAM. A second model must not be started beside vLLM on the same
8 GiB GPU; use the stack-switch script, which stops the current Compose stack
before starting the selected engine.

The 80% value is a conservative starting point, not a guaranteed OS reserve or
a fit guarantee. Checkpoint size, GPU reporting, CUDA allocations, other
processes, and workload shape vary. The 24 GiB profile's 0.82 utilization and
4096-token context are likewise starting values and require hardware validation.

## Consequences

- The gateway and benchmark client use the same OpenAI-compatible API for both
  engines.
- The baseline is intentionally naive and runs separately so both models do
  not contend for a small GPU.
- Operators must validate model load, KV-cache headroom, context length, and
  concurrency on the actual device before publishing performance claims.
