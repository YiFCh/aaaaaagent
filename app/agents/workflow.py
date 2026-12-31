from typing import TypedDict, NotRequired
from langgraph.graph import StateGraph, START, END
from app.auth.identity import Actor
from app.agents.planner import Plan,validate_plan
from app.tools.registry import execute

class State(TypedDict):
    actor:Actor
    question:str
    trace:str
    plan:NotRequired[Plan]
    result:NotRequired[dict]

def build_graph(service,planner,trace):
    def plan_node(state:State):
        return {"plan":validate_plan(planner(state["question"]),state["question"])}
    def tool_node(state:State):
        intent=state["plan"].intent
        with trace.span(intent,"tool") as obs:
            service.store.audit(state["actor"],state["trace"],intent)
            result=execute(service,state["actor"],state["plan"],state["question"],state["trace"])
            if obs: obs.update(output={"has_proposal":bool(result.get("proposal_id")),"sources":len(result.get("sources",[]))})
            return {"result":result}
    graph=StateGraph(State)
    graph.add_node("plan",plan_node)
    graph.add_node("tool",tool_node)
    graph.add_edge(START,"plan")
    graph.add_edge("plan","tool")
    graph.add_edge("tool",END)
    return graph.compile()
