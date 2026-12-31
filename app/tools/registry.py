"""The model can choose one of these bounded operations; identity never comes from the model."""
from app.services.aftersales import AftersalesService

def execute(service: AftersalesService, actor, plan, question, trace):
    if plan.intent == "policy":
        return service.policy(question)
    if plan.intent == "clarify":
        return {"answer":"请明确要查询的订单号，或说明需要查询的售后政策。"}
    if not plan.order_code:
        return {"answer":"请提供订单号。"}
    if plan.intent == "status":
        return service.order_status(actor,plan.order_code)
    if plan.intent == "logistics":
        return service.logistics(actor,plan.order_code)
    if plan.intent == "ticket":
        return service.propose_ticket(actor,plan.order_code,plan.issue or "售后异常待核实",trace)
    raise ValueError("未定义的意图")
