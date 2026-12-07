import json
import os
from threading import Thread
from typing import Any

import torch
from fastapi import FastAPI
from fastapi.responses import JSONResponse, StreamingResponse
from multimodal import normalize_vision_messages
from transformers import AutoModelForCausalLM, AutoTokenizer, TextIteratorStreamer

MODEL_ID = os.getenv("MODEL_ID", "Qwen/Qwen2.5-3B-Instruct-AWQ")
MODEL_MODE = os.getenv("MODEL_MODE", "text").lower()
MAX_NEW_TOKENS = int(os.getenv("MAX_NEW_TOKENS", "256"))
app = FastAPI(title="OmniServe Naive Baseline")
if MODEL_MODE == "text":
    tokenizer = AutoTokenizer.from_pretrained(MODEL_ID)
    model = AutoModelForCausalLM.from_pretrained(
        MODEL_ID,
        torch_dtype="auto",
        device_map="auto",
    )
elif MODEL_MODE == "vision":
    from qwen_vl_utils import process_vision_info
    from transformers import AutoProcessor, Qwen2_5_VLForConditionalGeneration

    processor = AutoProcessor.from_pretrained(MODEL_ID)
    tokenizer = processor.tokenizer
    model = Qwen2_5_VLForConditionalGeneration.from_pretrained(
        MODEL_ID,
        torch_dtype="auto",
        device_map="auto",
    )
else:
    raise ValueError("MODEL_MODE must be 'text' or 'vision'")


def build_inputs(messages: list[dict[str, Any]]) -> dict[str, Any]:
    if MODEL_MODE == "vision":
        normalized_messages = normalize_vision_messages(messages)
        prompt = processor.apply_chat_template(
            normalized_messages, tokenize=False, add_generation_prompt=True
        )
        image_inputs, video_inputs = process_vision_info(normalized_messages)
        return processor(
            text=[prompt],
            images=image_inputs,
            videos=video_inputs,
            padding=True,
            return_tensors="pt",
        ).to(model.device)

    prompt = tokenizer.apply_chat_template(
        messages, tokenize=False, add_generation_prompt=True
    )
    return tokenizer(prompt, return_tensors="pt").to(model.device)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/v1/models")
def models() -> dict[str, list[dict[str, str]]]:
    return {"object": "list", "data": [{"id": MODEL_ID, "object": "model"}]}


@app.post("/v1/chat/completions")
def chat_completions(payload: dict[str, Any]):
    messages = payload.get("messages")
    if not isinstance(messages, list):
        return JSONResponse({"error": "messages must be a list"}, status_code=400)
    try:
        inputs = build_inputs(messages)
    except (TypeError, ValueError) as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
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
        generation_result: dict[str, Any] = {}

        def generate() -> None:
            generation_result["output"] = model.generate(
                **inputs, **generation, streamer=streamer
            )

        worker = Thread(target=generate, daemon=True)
        worker.start()

        def events():
            for text in streamer:
                data = {
                    "choices": [
                        {"index": 0, "delta": {"content": text}, "finish_reason": None}
                    ]
                }
                yield f"data: {json.dumps(data)}\n\n"
            worker.join()
            stream_options = payload.get("stream_options", {})
            if (
                isinstance(stream_options, dict)
                and stream_options.get("include_usage")
                and "output" in generation_result
            ):
                output = generation_result["output"]
                sequences = getattr(output, "sequences", output)
                prompt_tokens = int(inputs["input_ids"].shape[-1])
                completion_tokens = max(
                    0, int(sequences.shape[-1]) - prompt_tokens
                )
                usage = {
                    "prompt_tokens": prompt_tokens,
                    "completion_tokens": completion_tokens,
                    "total_tokens": prompt_tokens + completion_tokens,
                }
                yield f"data: {json.dumps({'choices': [], 'usage': usage})}\n\n"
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

