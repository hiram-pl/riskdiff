"""Tiny stand-in for `vllm serve` so the extraction client can be tested without a GPU.
Answers /health and /v1/chat/completions with a schema-valid label (and fake logprobs).

python tests/mock_vllm.py 8765
"""
import json
import random
import sys

from aiohttp import web


async def health(_):
    return web.Response(text="ok")


async def chat(req):
    body = await req.json()
    assert body["response_format"]["type"] == "json_schema"
    user = body["messages"][-1]["content"]
    cat = "cybersecurity_privacy" if "cyber" in user.lower() else "competition_demand"
    content = json.dumps({"topic": "test topic", "category": cat, "occurrence": "none",
                          "framing": "hypothetical", "specificity": 2, "quantified": False,
                          "entities": []})
    if random.random() < 0.05:  # sprinkle in a malformed answer to exercise validation
        content = content[:-5]
    toks = [content[i:i + 4] for i in range(0, len(content), 4)]
    lp = {"content": [{"token": t, "logprob": -0.1, "bytes": None,
                       "top_logprobs": [{"token": t, "logprob": -0.1, "bytes": None},
                                        {"token": "xx", "logprob": -2.5, "bytes": None}]} for t in toks]}
    return web.json_response({
        "id": "x", "object": "chat.completion", "created": 0, "model": body["model"],
        "choices": [{"index": 0, "message": {"role": "assistant", "content": content},
                     "finish_reason": "stop", "logprobs": lp}],
        "usage": {"prompt_tokens": 700, "completion_tokens": 60, "total_tokens": 760},
    })


app = web.Application()
app.router.add_get("/health", health)
app.router.add_post("/v1/chat/completions", chat)
web.run_app(app, host="127.0.0.1", port=int(sys.argv[1]) if len(sys.argv) > 1 else 8765, print=None)
