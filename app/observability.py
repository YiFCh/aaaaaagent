"""Manual Langfuse spans intentionally exclude raw user questions, credentials and IDs."""

from contextlib import contextmanager
from contextvars import ContextVar


class Trace:
    def __init__(self, settings):
        self.client = None
        if settings.langfuse_host:
            from langfuse import Langfuse
            from opentelemetry.sdk.trace import TracerProvider
            from opentelemetry.sdk.trace.sampling import ALWAYS_ON

            self.client = Langfuse(
                public_key=settings.langfuse_public_key,
                secret_key=settings.langfuse_secret_key,
                base_url=settings.langfuse_host,
                tracer_provider=TracerProvider(sampler=ALWAYS_ON),
            )

    @contextmanager
    def span(self, name, kind="span", model=None, metadata=None):
        if self.client:
            failure = None
            with self.client.start_as_current_observation(
                name=name, as_type=kind, model=model, metadata=metadata or {}
            ) as obs:
                try:
                    yield obs
                except Exception as exc:
                    obs.update(level="ERROR", status_message=type(exc).__name__)
                    failure = exc
            if failure is not None:
                raise failure
        else:
            yield None

    def trace_id(self):
        return self.client.get_current_trace_id() if self.client else None

    def flush(self):
        if self.client:
            self.client.flush()


_meter = ContextVar("request_meter", default=None)


@contextmanager
def measure():
    # Request-scoped even when LangGraph copies context to an executor.
    counts = {
        "chat_calls": 0,
        "input": 0,
        "output": 0,
        "total": 0,
        "embedding_queries": 0,
        "tools": [],
        "retrieved": [],
    }
    token = _meter.set(counts)
    try:
        yield counts
    finally:
        _meter.reset(token)


def count(**values):
    counts = _meter.get()
    if counts is not None:
        for name, value in values.items():
            counts[name] += value
