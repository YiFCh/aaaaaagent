"""Explicit index command: reads policy documents, calls real embeddings, upserts pgvector."""
import hashlib
from app.config import Settings
from app.repositories.store import Store
from app.observability import Trace
from app.rag.retrieval import embedding_client,vector_literal

def chunks(directory):
    result={}
    for p in sorted(directory.glob("*.md")):
        for i,text in enumerate(p.read_text(encoding="utf-8").split("\n\n"),1):
            if text.strip():
                if len(text)>2500:
                    raise ValueError(f"请将 {p.name} 的段落拆成不超过 2500 字")
                result[f"{p.name}#{i}"]=text.strip()
    if not result:
        raise ValueError("没有待索引政策，拒绝清空数据库")
    return result

def index(settings,store,trace):
    corpus=chunks(settings.policies)
    old=store.policy_inventory()
    todo=[]
    for source,text in corpus.items():
        digest=hashlib.sha256(text.encode()).hexdigest()
        if old.get(source)!=(digest,settings.embedding_model):
            todo.append((source,text,digest))
    changes=[]
    if todo:
        model=embedding_client(settings)
        for start in range(0,len(todo),10):
            batch=todo[start:start+10]
            with trace.span("policy-index-embedding","embedding",model=settings.embedding_model) as obs:
                vectors=model.embed_documents([x[1] for x in batch])
                if len(vectors)!=len(batch):
                    raise ValueError("embedding result count mismatch")
                if obs: obs.update(output={"chunks":len(vectors),"dimensions":1024})
            changes.extend((source,text,settings.embedding_model,digest,vector_literal(v))
                           for (source,text,digest),v in zip(batch,vectors))
    store.replace_policy_index(corpus,changes)
    return len(corpus),len(changes)

def main():
    settings=Settings.from_env()
    store=Store(settings.database)
    store.init(settings.demo_password)
    trace=Trace(settings)
    try:
        with trace.span("policy-index","chain"):
            count,changed=index(settings,store,trace)
        print(f"政策索引完成：{count} 个段落；重新向量化 {changed} 个（其余复用）")
    finally:
        trace.flush()

if __name__=="__main__":
    main()
