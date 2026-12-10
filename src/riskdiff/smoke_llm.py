"""Send three fake risk factors to a running vLLM server and check the structured output.

python -m riskdiff.smoke_llm --base-url http://127.0.0.1:8000/v1
"""
from __future__ import annotations

import argparse
import json

from openai import OpenAI

from . import schema

EXAMPLES = [
    ("We depend on a small number of customers.", "Acme Corp. accounted for 42% of our 2025 revenue. "
     "Losing Acme would materially reduce our sales."),
    ("A cyberattack could harm our business.", "In March 2025 we experienced a ransomware incident that "
     "disrupted operations for nine days. Future attacks could expose customer data."),
    ("Our stock price may be volatile.", "The market price of our common stock may fluctuate widely "
     "for reasons outside our control."),
]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base-url", required=True)
    a = ap.parse_args()
    c = OpenAI(base_url=a.base_url, api_key="EMPTY")
    bad = 0
    for h, b in EXAMPLES:
        user, _ = schema.user_prompt(h, b, "", 6000)
        r = c.chat.completions.create(
            model="riskdiff",
            messages=[{"role": "system", "content": schema.SYSTEM_PROMPT}, {"role": "user", "content": user}],
            temperature=0, max_tokens=200,
            response_format={"type": "json_schema", "json_schema": {"name": "risk_factor_label", "schema": schema.SCHEMA}},
            extra_body={"chat_template_kwargs": {"enable_thinking": False}},
        )
        raw = r.choices[0].message.content
        try:
            err = schema.validate(json.loads(raw))
        except json.JSONDecodeError:
            err = "json_decode"
        bad += err is not None
        print(f"{'OK ' if err is None else 'BAD'} {h[:45]:45s} -> {raw}  [{r.usage.prompt_tokens} in / "
              f"{r.usage.completion_tokens} out]")
    if bad:
        raise SystemExit(f"{bad}/3 outputs failed the schema. Structured output is not being enforced; "
                         "check the vLLM log.")


if __name__ == "__main__":
    main()
