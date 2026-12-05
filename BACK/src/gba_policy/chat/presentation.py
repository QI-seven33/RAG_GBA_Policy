"""问答的展示记录；与检索决策分开，作为普通 JSON 保存进现有 checkpoint。"""
# 这个文件是“运行时展示记录”的工具箱：
# 把工具调用（检索、读附件）的开始/结束、来源、耗时、状态，记成一个前端能显示的 runtime 结构，最后存进 checkpoint 给历史回放用。
from copy import deepcopy
from gba_policy.chat.message_utils import content_to_text


def artifact_value(artifact, key, default=None):
    return artifact.get(key, default) if isinstance(artifact, dict) else getattr(artifact, key, default)


def source_data(artifact):
    return [source.model_dump(mode="json") if hasattr(source, "model_dump") else dict(source)
            for source in (artifact_value(artifact, "sources", []) or [])
            if isinstance(source, dict) or hasattr(source, "model_dump")]


def new_runtime(started_at):
    return {"status": "running", "phase": "thinking", "startedAt": started_at,
            "elapsedMs": None, "steps": [], "answerStart": 0}


def tool_started(runtime, call_id, name, args):
    query = args.get("query") or args.get("attachment_id", "") if isinstance(args, dict) else str(args or "")
    runtime["phase"] = "searching"
    runtime["steps"].append({"id": str(call_id), "name": name, "query": query,
                             "status": "running", "sources": [], "evidence": "unknown", "latencyMs": None})


def tool_finished(runtime, call_id, name, output):
    step = next((step for step in reversed(runtime["steps"]) if step["id"] == str(call_id)), None)
    if step is None:
        tool_started(runtime, call_id, name, {})
        step = runtime["steps"][-1]
    artifact = getattr(output, "artifact", None)
    step.update({"status": "error" if artifact_value(artifact, "execution_status") == "failed"
                 or getattr(output, "status", None) == "error" else "done",
                 "query": artifact_value(artifact, "query", step["query"]),
                 "sources": source_data(artifact),
                 "evidence": artifact_value(artifact, "evidence_status", "unknown"),
                 "latencyMs": artifact_value(artifact, "latency_ms"),
                 "detail": artifact_value(artifact, "detail", "")})
    runtime["phase"] = "thinking"


def finish_runtime(runtime, status, elapsed_ms):
    finish_reasoning(runtime, "done" if status == "done" else status)
    runtime.update(status=status, phase=status, elapsedMs=elapsed_ms)
    for step in runtime["steps"]:
        if step["status"] == "running":
            step["status"] = "stopped" if status == "stopped" else "error"


def snapshot(runtime):
    return deepcopy(runtime)


def runtime_sources(runtime):
    sources, seen = [], set()
    for step in runtime["steps"]:
        for source in step.get("sources", []):
            key = (source.get("chunk_id"), source.get("url"), source.get("title"), source.get("section_title"))
            if key not in seen:
                seen.add(key)
                sources.append(source)
    return sources


def historical_runtime(messages):
    """旧会话从工具消息还原链路；没有整轮计时则不推算总耗时。"""
    runtime = new_runtime(None)
    text_length = 0
    for message in messages:
        if message.type == "ai":
            text_length += len(content_to_text(message.content))
            for call in getattr(message, "tool_calls", []):
                runtime["answerStart"] = text_length
                tool_started(runtime, call["id"], call["name"], call.get("args", {}))
        elif message.type == "tool":
            runtime["answerStart"] = text_length
            tool_finished(runtime, message.tool_call_id, getattr(message, "name", None) or "search_policy", message)
    if not runtime["steps"]:
        return None
    finish_runtime(runtime, "done", None)
    return runtime


def add_reasoning(runtime, run_id, text):
    steps = runtime.setdefault("reasoningSteps", [])
    step = next((item for item in steps if item["id"] == str(run_id)), None)
    if step is None:
        step = {"id": str(run_id), "afterTools": len(runtime["steps"]), "text": "", "status": "running"}
        steps.append(step)
    step["text"] += text
    runtime["phase"] = "thinking"
    return step


def finish_reasoning(runtime, status="done", run_id=None):
    changed = False
    for step in runtime.get("reasoningSteps", []):
        if step["status"] == "running" and (run_id is None or step["id"] == str(run_id)):
            step["status"] = status
            changed = True
    return changed


def stored_runtime(runtime, reasoning_limit):
    saved = snapshot(runtime)
    remaining = reasoning_limit
    for step in saved.get("reasoningSteps", []):
        text = step["text"]
        step["text"] = text[:remaining]
        step["truncated"] = len(text) > remaining
        remaining -= len(step["text"])
    return saved
