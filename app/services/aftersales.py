"""Business services: independent of the model's identity and authorization."""

from app.services.rules import POLICIES, decision, incident, logistics_facts, policy_key


class AftersalesService:
    def __init__(self, store, retriever, writer):
        self.store = store
        self.retriever = retriever
        self.writer = writer

    def order_status(self, actor, code):
        row = self.store.order(actor, code)
        return (
            {"answer": f"{code}：{row['status']}"}
            if row
            else {"answer": "不可查询该订单。", "denied": True}
        )

    def logistics(self, actor, code):
        row = self.store.order(actor, code)
        if not row:
            return {"answer": "不可查询该订单。", "denied": True}
        return {"answer": logistics_facts(row)}

    def policy(self, question):
        sources = self.retriever.search(question)
        written = self.writer(question, sources) if sources else None
        if not written:
            return {"answer": "未找到足够相关的政策，请人工核实。", "sources": []}
        return {
            "answer": written.answer,
            "sources": [s for s in sources if s["source"] in written.cited_sources],
        }

    def check_order(self, actor, plan):
        row = self.store.order(actor, plan.order_code)
        if not row:
            return {
                "result": {"answer": "不可查询该订单，未创建草稿。", "denied": True}
            }
        return {"order": row}

    def check_policy(self, plan):
        # The lookup topic is constrained. Never send the order row to the model.
        hits = self.retriever.search(
            plan.issue + " " + POLICIES[plan.issue][1].split("：")[0]
        )
        return {
            "sources": [
                s
                for s in hits
                if (s["source"], s["digest"]) == policy_key(plan.issue)
                and s["text"] == POLICIES[plan.issue][1]
            ]
        }

    def assess(self, plan, row, sources):
        facts = logistics_facts(row)
        if not sources:
            return {
                "answer": facts + " 未检索到适用版本的政策，转人工核实。",
                "sources": [],
            }
        ok, reason = decision(row, plan.issue)
        result = {
            "answer": f"事实：{facts}\n规则：{sources[0]['text']}\n判断：{reason}",
            "eligible": ok,
            "sources": sources,
        }
        if ok:
            result.update(state="pending", incident=incident(row, plan.issue))
            result["answer"] += (
                f"\n待确认：{row['code']} · {plan.issue}。仅生成草稿，尚未提交。"
            )
        else:
            result["answer"] += " 未创建草稿。"
        return result
