"""Actual embeddings + PostgreSQL cosine nearest-neighbor search."""

import math

from langchain_openai import OpenAIEmbeddings

from app.observability import count
from app.rag.catalog import manifest


def vector_literal(vector):
    if (
        len(vector) != 1024
        or any(not math.isfinite(v) for v in vector)
        or not any(vector)
    ):
        raise ValueError("embedding dimensions/values invalid")
    return "[" + ",".join(str(float(v)) for v in vector) + "]"


def embedding_client(settings):
    return OpenAIEmbeddings(
        model=settings.embedding_model,
        dimensions=1024,
        api_key=settings.api_key,
        base_url=settings.base_url,
        check_embedding_ctx_length=False,
        request_timeout=12,
        max_retries=1,
        chunk_size=10,
    )


class Retriever:
    def __init__(self, store, settings, trace):
        self.store = store
        self.model = settings.embedding_model
        self.embeddings = embedding_client(settings)
        self.trace = trace
        self.directory = settings.policies

    def ready(self):
        return self.store.policy_inventory() == manifest(self.directory, self.model)

    def search(self, question):
        expected = manifest(self.directory, self.model)
        if self.store.policy_inventory() != expected:
            raise RuntimeError("政策尚未索引；执行 python -m app.rag.index")
        with self.trace.span("query-embedding", "embedding", model=self.model) as obs:
            count(embedding_queries=1)
            vector = vector_literal(self.embeddings.embed_query(question))
            if obs:
                obs.update(output={"dimensions": 1024})
        with self.trace.span("pgvector-cosine-search", "retriever") as obs:
            hits = self.store.search_policies(vector, self.model, expected)
            hits = [
                dict(r, score=round(float(r["score"]), 3))
                for r in hits
                if float(r["score"]) >= 0.35
            ]
            count(retrieved=[r["source"] for r in hits])
            if obs:
                obs.update(output={"matches": len(hits)})
        return hits
