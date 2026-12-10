import os
import sys
from contextlib import contextmanager

from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import ConsoleSpanExporter, SimpleSpanProcessor
from opentelemetry.trace import StatusCode


def create_tracer(enabled):
    if not enabled:
        return trace.NoOpTracerProvider().get_tracer('middle-earth-guide')
    provider = TracerProvider(resource=Resource({'service.name': 'middle-earth-guide'}))
    provider.add_span_processor(SimpleSpanProcessor(ConsoleSpanExporter(out=sys.stderr)))
    return provider.get_tracer('middle-earth-guide')


tracer = create_tracer(os.environ.get('GUIDE_TRACE_CONSOLE') == '1')


@contextmanager
def stage(name):
    with tracer.start_as_current_span(name, record_exception=False, set_status_on_exception=False) as span:
        try:
            yield span
        except Exception:
            span.set_status(StatusCode.ERROR)
            raise
