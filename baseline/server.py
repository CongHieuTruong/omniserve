import json
import os
from threading import Thread
from typing import Any

import torch
from fastapi import FastAPI
from fastapi.responses import JSONResponse, StreamingResponse
from transformers import AutoModelForCausalLM, AutoTokenizer, TextIteratorStreamer

MODEL_ID = os.getenv("MODEL_ID", "Qwen/Qwen2.5-1.5B-Instruct")
MAX_NEW_TOKENS = int(os.getenv("MAX_NEW_TOKENS", "256"))
app = FastAPI(title="OmniServe Naive Baseline")
tokenizer = AutoTokenizer.from_pretrained(MODEL_ID)
model = AutoModelForCausalLM.from_pretrained(
    MODEL_ID,
    torch_dtype="auto",
    device_map="auto",
)


def build_inputs(messages: list[dict[str, Any]]) -> dict[str, torch.Tensor]:
    prompt = tokenizer.apply_chat_template(
        messages, tokenize=False, add_generation_prompt=True
    )
    return tokenizer(prompt, return_tensors="pt").to(model.device)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/v1/chat/completions")
def chat_completions(payload: dict[str, Any]):
    messages = payload.get("messages")
    if not isinstance(messages, list):
        return JSONResponse({"error": "messages must be a list"}, status_code=400)
    inputs = build_inputs(messages)
    generation = {
        "max_new_tokens": int(payload.get("max_tokens", MAX_NEW_TOKENS)),
        "do_sample": float(payload.get("temperature", 0.7)) > 0,
        "temperature": max(float(payload.get("temperature", 0.7)), 0.01),
        "pad_token_id": tokenizer.eos_token_id,
    }

    if payload.get("stream", False):
        streamer = TextIteratorStreamer(
            tokenizer, skip_prompt=True, skip_special_tokens=True
        )
        worker = Thread(
            target=model.generate,
            kwargs={**inputs, **generation, "streamer": streamer},
            daemon=True,
        )
        worker.start()

        def events():
            for text in streamer:
                data = {
                    "choices": [
                        {"index": 0, "delta": {"content": text}, "finish_reason": None}
                    ]
                }
                yield f"data: {json.dumps(data)}\n\n"
            yield "data: [DONE]\n\n"

        return StreamingResponse(events(), media_type="text/event-stream")

    with torch.inference_mode():
        output = model.generate(**inputs, **generation)
    new_tokens = output[0, inputs["input_ids"].shape[1] :]
    content = tokenizer.decode(new_tokens, skip_special_tokens=True)
    return {
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": content},
                "finish_reason": "stop",
            }
        ]
    }

