"""Business services: independent of the model's identity and authorization."""
from app.services.rules import logistics_facts

class AftersalesService:
    def __init__(self,store,retriever,writer):
        self.store=store
        self.retriever=retriever
        self.writer=writer
    def order_status(self,actor,code):
        row=self.store.order(actor,code)
        return {"answer":f"{code}：{row['status']}"} if row else {"answer":"不可查询该订单。"}
    def logistics(self,actor,code):
        row=self.store.order(actor,code)
        if not row:
            return {"answer":"不可查询该订单。"}
        return {"answer":logistics_facts(row)}
    def policy(self,question):
        sources=self.retriever.search(question)
        written=self.writer(question,sources) if sources else None
        if not written:
            return {"answer":"未找到足够相关的政策，请人工核实。","sources":[]}
        return {"answer":written.answer,"sources":[s for s in sources if s["source"] in written.cited_sources]}
    def propose_ticket(self,actor,code,issue,trace):
        proposal=self.store.propose(actor,code,issue,trace)
        if not proposal:
            return {"answer":"不可查询该订单，未创建草稿。"}
        return {"answer":f"待确认：为 {code} 创建售后工单，事由：{issue}。尚未提交。","proposal_id":proposal}
