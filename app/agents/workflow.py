from functools import partial
from typing import NotRequired, TypedDict

from langgraph.graph import END, START, StateGraph

from app.agents.planner import Plan, validate_plan
from app.auth.identity import Actor
from app.tools.registry import execute


class State(TypedDict):
    actor: Actor
    question: str
    trace: str
    previous: dict | None
    plan: NotRequired[Plan]
    order: NotRequired[dict]
    sources: NotRequired[list]
    result: NotRequired[dict]


def route(state):
    plan = state["plan"]
    if plan.intent == "policy":
        return "policy"
    if not plan.order_code or (plan.intent == "ticket" and not plan.issue):
        return "clarify"
    return "order_lookup" if plan.intent == "ticket" else plan.intent


def build_graph(service, planner, trace):
    def plan_node(state: State):
        question = state["question"]
        previous = state["previous"]
        context = (
            f"正在补充 {previous['intent']} 任务的缺失信息。当前输入："
            if previous
            else ""
        )
        return {"plan": validate_plan(planner(context + question), question, previous)}

    graph = StateGraph(State)
    graph.add_node("plan", plan_node)
    graph.add_edge(START, "plan")
    for name in (
        "clarify",
        "status",
        "logistics",
        "policy",
        "order_lookup",
        "policy_lookup",
        "assess",
    ):
        graph.add_node(name, partial(execute, service, trace, name=name))
    graph.add_conditional_edges(
        "plan", route, ["clarify", "status", "logistics", "policy", "order_lookup"]
    )
    # Authorization failure stops before a paid embedding. Evidence gates every draft.
    graph.add_conditional_edges(
        "order_lookup",
        lambda s: "policy_lookup" if s.get("order") else END,
        ["policy_lookup", END],
    )
    graph.add_edge("policy_lookup", "assess")
    for name in ("clarify", "status", "logistics", "policy", "assess"):
        graph.add_edge(name, END)
    return graph.compile()
