"""Strict final-output adapters for non-streaming responses. No HTTP or credentials."""
import json
import math


def need(ok):
    if not ok:
        raise ValueError("unsupported or incomplete final response")


def unique(pairs):
    result = {}
    for key, value in pairs:
        need(key not in result)
        result[key] = value
    return result


def number(s):
    value = float(s)
    need(math.isfinite(value))
    return value


def one(items):
    need(isinstance(items, list) and len(items) == 1 and isinstance(items[0], dict))
    return items[0]


def final_output(protocol, payload):
    """Parse only the final JSON proposal, never model thoughts, tool calls or instructions."""
    need(isinstance(payload, dict) and not payload.get("error"))
    need(payload.get("end_turn",True) is True)
    need(not payload.get("tool_calls") and not payload.get("function_call") and not payload.get("refusal"))
    if protocol == "codex":
        # Narrow format produced by the local app-server event collector.
        need(payload.get("status") == "completed" and payload.get("phase") == "final_answer")
        text = payload.get("text")
    elif protocol == "responses":
        need(payload.get("status") == "completed" and payload.get("incomplete_details") is None)
        items = payload.get("output")
        need(isinstance(items,list) and all(isinstance(i,dict) and i.get("type") in
             ("reasoning","message") and i.get("status","completed") in (None,"completed") for i in items))
        msg = one([i for i in items if i["type"]=="message"])
        need(msg.get("role")=="assistant" and msg.get("phase") in (None,"final_answer"))
        part = one(msg.get("content"))
        need(part.get("type")=="output_text")
        text = part.get("text")
    elif protocol == "claude":
        need(payload.get("role") == "assistant" and payload.get("stop_reason") == "end_turn")
        blocks = payload.get("content")
        need(isinstance(blocks, list) and all(isinstance(b, dict) and b.get("type") in
             ("text","thinking","redacted_thinking") for b in blocks))
        text = one([b for b in blocks if b["type"] == "text"]).get("text")
    elif protocol == "gemini":
        choice = one(payload.get("candidates"))
        need(choice.get("finishReason") == "STOP")
        content = choice.get("content")
        need(isinstance(content, dict) and content.get("role") == "model")
        parts = content.get("parts")
        need(isinstance(parts, list) and all(isinstance(p, dict) and
             set(p) <= {"text","thought","thoughtSignature"} and
             type(p.get("thought", False)) is bool for p in parts))
        text = one([p for p in parts if not p.get("thought")]).get("text")
    elif protocol == "deepseek":
        choice = one(payload.get("choices"))
        need(choice.get("finish_reason") == "stop")
        msg = choice.get("message")
        need(isinstance(msg, dict) and msg.get("role") == "assistant"
             and not msg.get("tool_calls") and not msg.get("function_call") and not msg.get("refusal"))
        text = msg.get("content")
    else:
        raise ValueError("unknown protocol")
    need(isinstance(text, str) and 0 < len(text) <= 65536)
    obj = json.loads(text, object_pairs_hook=unique, parse_float=number, parse_constant=number)
    need(isinstance(obj, dict) and (
        (set(obj)=={"candidate"} and isinstance(obj["candidate"], dict)) or
        (set(obj)=={"blocked"} and isinstance(obj["blocked"], str) and obj["blocked"].strip())))
    return obj
