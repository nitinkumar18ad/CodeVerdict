"""One bounded, read-only review graph. Only the job ID flows through graph tracing."""

import hashlib
import json
import random
import re
import time
import uuid
from typing import TypedDict

import httpx
from langchain_core.tools import StructuredTool
from langgraph.graph import END, START, StateGraph
from langsmith import tracing_context

from codeverdict.journal import Conflict, Journal
from codeverdict.provider import Decision, Provider, Retryable


class Run(TypedDict):
    job: str


def payload(state):
    return json.dumps(
        {
            "focus": state["focus"],
            "searches_remaining": 2 - state["searches"],
            "evidence": {k: v["excerpt"] for k, v in state["evidence"].items()},
        },
        ensure_ascii=False,
    )


def finish(state, status, reason=""):
    state.update(status=status, reason=reason, stage="end", query="", evidence={})


def collect(state, rows):
    evidence = state["evidence"]
    before = len(evidence)
    for item in rows:
        if len(evidence) >= 8:
            break
        record = {k: item[k] for k in ("path", "start_line", "end_line", "excerpt")}
        record["sha256"] = item.get("sha256")
        if record in evidence.values():
            continue
        key = f"E{len(evidence) + 1}"
        evidence[key] = record
        if len(payload(state).encode()) > 9000:
            del evidence[key]
    if before == len(evidence) == 0:
        finish(state, "partial", "no_indexed_evidence")
    else:
        state["stage"] = "review"


def accept(state, decision, model):
    if decision.action == "search_code":
        if state["searches"] >= 2 or not re.fullmatch(
            r"[A-Za-z_]\w*(?: +\w+){0,5}", decision.query, re.ASCII
        ):
            finish(state, "partial", "tool_denied")
            return
        state.update(query=decision.query, stage="tool", searches=state["searches"] + 1)
        return
    results = []
    for claim in decision.findings:
        if claim.evidence_id not in state["evidence"]:
            raise ValueError("Unknown evidence")
        item = state["evidence"][claim.evidence_id]
        location = {k: item[k] for k in ("path", "start_line", "end_line")}
        results.append(
            dict(
                claim.model_dump(),
                **location,
                sha=state["sha"],
                id=str(uuid.uuid4()),
                status="suspected",
                provider=model,
                rule="model-interpretation",
                verification_reason="Citation located. Interpretation has no independent proof.",
                evidence={"sha256":item.get("sha256"),"excerpt":"[REDACTED]",
                          "excerpt_sha256":hashlib.sha256(item["excerpt"].encode()).hexdigest()},
                provenance=[{"tool":"model","version":model,"rule":"interpretation"}],
                context=[],
                fix_status="untested",
            )
        )
    unique = {}
    for result in results:
        key=(result["path"],result["start_line"],result["end_line"],
             result["category"]," ".join(result["description"].casefold().split()))
        unique.setdefault(key,result)
    state["findings"] = list(unique.values())
    finish(
        state,
        "completed" if state["static"]["status"] == "complete" else "partial",
        "" if state["static"]["status"] == "complete" else "incomplete_static",
    )


def execute(
    journal: Journal,
    job: str,
    provider: Provider | None,
    retrieve,
    *,
    consent=False,
    wait=time.sleep,
):
    def search_code(query: str) -> list:
        """Look up a symbol in the current owner's pinned index only."""
        return retrieve(query)

    tool = StructuredTool.from_function(search_code)

    def route(run):
        return journal.load(run["job"])["stage"]

    def context(run):
        state = journal.load(run["job"])
        if state["stage"] not in ("retrieve", "tool"):
            return run
        try:
            if state["stage"] == "tool":
                rows = tool.invoke({"query": state["query"]})
            else:
                rows = retrieve(state["focus"])
            collect(state, rows)
        except Exception:
            finish(state, "partial", "retrieval_failed")
        journal.save(state)
        return run

    def review(run):
        state = journal.load(run["job"])
        if state["stage"] != "review":
            return run
        try:
            journal.save(state, reserve=True)
        except PermissionError:
            finish(state, "partial", "budget_exhausted")
            journal.save(state)
            return run
        if journal.load(job)["revision"] != state["revision"]:
            raise Conflict
        start = time.monotonic()
        delay = 0
        try:
            raw, incoming, outgoing = provider.generate(payload(state))
            state["input_tokens"] += incoming
            state["output_tokens"] += outgoing
            state["usage"].append(
                dict(
                    input=incoming,
                    output=outgoing,
                    estimated_micro_usd=(incoming + 6 * outgoing + 3) // 4,
                    latency_ms=round((time.monotonic() - start) * 1000),
                )
            )
            accept(state, Decision.model_validate_json(raw), provider.model)
        except (Retryable, httpx.TransportError) as exc:
            state["transient"] += 1
            delay = max(getattr(exc, "delay", 0), 2 ** (state["transient"] - 1) + random.random())
            if state["transient"] > 2 or delay > 30:
                finish(state, "partial", "provider_unavailable")
                delay = 0
        except (ValueError, KeyError, IndexError, TypeError):
            state["malformed"] += 1
            if state["malformed"] > 1:
                finish(state, "partial", "invalid_response")
        except Exception:
            finish(state, "partial", "provider_failed")
        journal.save(state)
        if delay:
            wait(delay)
        return run

    current = journal.load(job)
    if current["status"] != "running":
        return current
    if not consent or provider is None:
        finish(current, "partial", "no_consent" if not consent else "provider_disabled")
        journal.save(current)
        return current
    graph = StateGraph(Run)
    graph.add_node("retrieve", context)
    graph.add_node("tool", context)
    graph.add_node("review", review)
    for node in (START, "retrieve", "review", "tool"):
        graph.add_conditional_edges(
            node, route, {"retrieve": "retrieve", "tool": "tool", "review": "review", "end": END}
        )
    with tracing_context(enabled=False):
        try:
            graph.compile().invoke({"job": job})
        except Conflict:
            pass
    return journal.load(job)
