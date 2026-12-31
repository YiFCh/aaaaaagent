"""Only graph nodes choose tools. Identity and order data stay server-side."""

from app.observability import count


def execute(service, trace, state, name):
    actor, plan = state["actor"], state["plan"]
    with trace.span(name, "tool") as obs:
        count(tools=[name])
        service.store.audit(actor, state["trace"], name)
        if name == "order_lookup":
            return service.check_order(actor, plan)
        if name == "policy_lookup":
            return service.check_policy(plan)
        if name == "assess":
            result = service.assess(plan, state["order"], state["sources"])
        elif name == "policy":
            result = service.policy(state["question"])
        elif name == "status":
            result = service.order_status(actor, plan.order_code)
        elif name == "logistics":
            result = service.logistics(actor, plan.order_code)
        elif name == "clarify":
            if plan.intent == "clarify":
                prompt = "请明确一个订单号和业务需求，或直接询问售后政策。"
            elif not plan.order_code:
                prompt = "请补充一个订单号。"
            else:
                prompt = (
                    "请说明具体事由（物流异常、商品破损或退款争议）。其他类型请转人工。"
                )
            result = {"answer": prompt, "state": "clarify"}
        else:
            raise ValueError("未定义的工具")
        if obs:
            obs.update(
                output={
                    "eligible": result.get("eligible"),
                    "sources": len(result.get("sources", [])),
                }
            )
        return {"result": result}
