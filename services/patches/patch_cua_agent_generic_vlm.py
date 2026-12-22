"""Patch cua-agent's generic_vlm loop to also send native OpenAI `tools`.

Why: cua-agent's catch-all `generic_vlm` loop embeds the computer-use function
schema in a Qwen-style text prompt and never passes `tools` to the chat
completion call. Tool-calling models such as deepseek-v4.1-flash then answer
in their own prompt-format text (DeepSeek DSML `<｜DSML｜ calls>`), which the
loop cannot parse and treats as a final answer. Passing the same schemas as a
native `tools` array makes the model return structured `tool_calls` — the
loop's "Priority 2" branch already consumes that format.

Idempotent; safe to run on every image build.
"""

import pathlib
import sys

MARK = "OPENAI_TOOLS_PATCH"
ANCHOR = '''        api_kwargs: Dict[str, Any] = {
            "model": model,
            "messages": completion_messages,
            "max_retries": max_retries,
            "stream": stream,
            **{k: v for k, v in kwargs.items()},
        }
'''

ADDITION = ANCHOR + '''        # OPENAI_TOOLS_PATCH: also pass the function schemas as native OpenAI `tools`
        # so tool-calling models (e.g. deepseek-v4.1-flash) return structured tool_calls
        # instead of prompt-format text (DeepSeek DSML / <tool_call>).
        if function_schemas:
            api_kwargs.setdefault("tools", [{"type": "function", "function": s} for s in function_schemas])
'''


def main() -> int:
    target = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else pathlib.Path(
        "/usr/local/lib/python3.12/site-packages/cua_agent/loops/generic_vlm.py")
    src = target.read_text(encoding="utf-8")
    if MARK in src:
        print("already patched:", target)
        return 0
    if ANCHOR not in src:
        print("ANCHOR NOT FOUND in", target, file=sys.stderr)
        return 1
    target.write_text(src.replace(ANCHOR, ADDITION, 1), encoding="utf-8")
    print("patched:", target)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
