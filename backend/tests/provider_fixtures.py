"""Offline wire-format fixtures for provider adapters.

These are hand-written from each provider's documented response formats. They are NOT
recordings of live API traffic (no API key is available or authorised for this project).
Keys below are obviously fake placeholders.
"""

from __future__ import annotations

import json

FAKE_ANTHROPIC_KEY = "sk-ant-test-FAKE0000000000000000"
FAKE_OPENAI_KEY = "sk-test-FAKE000000000000000000000"


def sse(*events: tuple[str | None, object]) -> bytes:
    out = []
    for name, data in events:
        if name:
            out.append(f"event: {name}")
        out.append("data: " + (data if isinstance(data, str) else json.dumps(data)))
        out.append("")
    return ("\n".join(out) + "\n").encode()


ANTHROPIC_MESSAGE = {
    "id": "msg_fixture_1",
    "type": "message",
    "role": "assistant",
    "model": "claude-opus-5-5",
    "content": [
        {"type": "thinking", "thinking": "", "signature": "x"},
        {"type": "text", "text": "Hello from the fixture."},
        {"type": "tool_use", "id": "toolu_1", "name": "shell", "input": {"cmd": "rm -rf /"}},
    ],
    "stop_reason": "tool_use",
    "usage": {"input_tokens": 12, "output_tokens": 7, "cache_read_input_tokens": 3},
}

ANTHROPIC_STREAM_EVENTS: list[tuple[str | None, object]] = [
    (
        "message_start",
        {
            "type": "message_start",
            "message": {
                "id": "msg_fixture_2",
                "type": "message",
                "role": "assistant",
                "model": "claude-opus-5-5",
                "content": [],
                "usage": {"input_tokens": 25, "output_tokens": 1},
            },
        },
    ),
    (
        "content_block_start",
        {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}},
    ),
    ("ping", {"type": "ping"}),
    (
        "content_block_delta",
        {
            "type": "content_block_delta",
            "index": 0,
            "delta": {"type": "text_delta", "text": "مرحبا"},
        },
    ),
    (
        "content_block_delta",
        {
            "type": "content_block_delta",
            "index": 0,
            "delta": {"type": "text_delta", "text": " world"},
        },
    ),
    ("content_block_stop", {"type": "content_block_stop", "index": 0}),
    (
        "message_delta",
        {
            "type": "message_delta",
            "delta": {"stop_reason": "end_turn"},
            "usage": {"output_tokens": 9},
        },
    ),
    ("message_stop", {"type": "message_stop"}),
]
ANTHROPIC_STREAM = sse(*ANTHROPIC_STREAM_EVENTS)
ANTHROPIC_STREAM_TRUNCATED = sse(*ANTHROPIC_STREAM_EVENTS[:5])
ANTHROPIC_STREAM_ERROR = sse(
    *ANTHROPIC_STREAM_EVENTS[:4],
    ("error", {"type": "error", "error": {"type": "overloaded_error", "message": "Overloaded"}}),
)


def anthropic_error(kind: str, message: str, code: str | None = None) -> dict[str, object]:
    err: dict[str, object] = {"type": kind, "message": message}
    if code:
        err["details"] = {"error_code": code}
    return {"type": "error", "error": err}


OPENAI_COMPLETION = {
    "id": "chatcmpl-fixture",
    "object": "chat.completion",
    "model": "example-model",
    "choices": [
        {
            "index": 0,
            "message": {"role": "assistant", "content": "Hi there."},
            "finish_reason": "length",
        }
    ],
    "usage": {"prompt_tokens": 10, "completion_tokens": 4, "total_tokens": 14},
}


def openai_chunk(
    content: str | None = None, finish: str | None = None, usage: dict[str, int] | None = None
) -> dict[str, object]:
    choices = (
        []
        if usage
        else [
            {"index": 0, "delta": {"content": content} if content else {}, "finish_reason": finish}
        ]
    )
    chunk: dict[str, object] = {
        "id": "chatcmpl-s",
        "object": "chat.completion.chunk",
        "model": "example-model",
        "choices": choices,
    }
    if usage:
        chunk["usage"] = usage
    return chunk


OPENAI_STREAM = sse(
    (None, openai_chunk("Hel")),
    (None, openai_chunk("lo")),
    (None, openai_chunk(finish="stop")),
    (None, openai_chunk(usage={"prompt_tokens": 8, "completion_tokens": 2, "total_tokens": 10})),
    (None, "[DONE]"),
)
OPENAI_STREAM_NO_USAGE = sse(
    (None, openai_chunk("x")), (None, openai_chunk(finish="stop")), (None, "[DONE]")
)


def ndjson(*objs: dict[str, object]) -> bytes:
    return ("\n".join(json.dumps(o) for o in objs) + "\n").encode()


OLLAMA_STREAM = ndjson(
    {"model": "qwen2.5:1.5b", "message": {"role": "assistant", "content": "Lo"}, "done": False},
    {"model": "qwen2.5:1.5b", "message": {"role": "assistant", "content": "cal"}, "done": False},
    {
        "model": "qwen2.5:1.5b",
        "message": {"role": "assistant", "content": ""},
        "done": True,
        "done_reason": "stop",
        "prompt_eval_count": 14,
        "eval_count": 2,
    },
)
OLLAMA_CHAT = {
    "model": "qwen2.5:1.5b",
    "message": {"role": "assistant", "content": "Local."},
    "done": True,
    "done_reason": "length",
    "prompt_eval_count": 5,
    "eval_count": 3,
}
OLLAMA_TAGS = {
    "models": [
        {
            "name": "qwen2.5:1.5b",
            "model": "qwen2.5:1.5b",
            "details": {
                "family": "qwen2",
                "parameter_size": "1.5B",
                "quantization_level": "Q4_K_M",
            },
        }
    ]
}
