import os
import sys
from contextlib import contextmanager

from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, ConsoleSpanExporter, SimpleSpanProcessor
from opentelemetry.trace import StatusCode
from requests import Session


DATADOG_SITES = frozenset({'datadoghq.com', 'us3.datadoghq.com', 'us5.datadoghq.com',
                           'datadoghq.eu', 'ap1.datadoghq.com', 'ap2.datadoghq.com'})


def create_provider(console, datadog, site, api_key):
    if not console and not datadog:
        return trace.NoOpTracerProvider()
    if datadog and (site not in DATADOG_SITES or not api_key or not api_key.strip()):
        raise ValueError('Datadog tracing requires a supported DD_SITE and DD_API_KEY')
    provider = TracerProvider(resource=Resource({'service.name': 'middle-earth-guide'}))
    if console:
        provider.add_span_processor(SimpleSpanProcessor(ConsoleSpanExporter(out=sys.stderr)))
    if datadog:
        session = Session()
        session.max_redirects = 0
        exporter = OTLPSpanExporter(endpoint=f'https://otlp.{site}/v1/traces',
                                    headers={'dd-api-key': api_key.strip()}, session=session, timeout=5)
        provider.add_span_processor(BatchSpanProcessor(exporter))
    return provider


def create_tracer(enabled, datadog=False, site=None, api_key=None):
    if not enabled and not datadog:
        return trace.NoOpTracerProvider().get_tracer('middle-earth-guide')
    provider = create_provider(enabled, datadog, site, api_key)
    return provider.get_tracer('middle-earth-guide')


tracer = create_tracer(os.environ.get('GUIDE_TRACE_CONSOLE') == '1',
                       os.environ.get('GUIDE_TRACE_DATADOG') == '1',
                       os.environ.get('DD_SITE'), os.environ.get('DD_API_KEY'))


@contextmanager
def stage(name):
    with tracer.start_as_current_span(name, record_exception=False, set_status_on_exception=False) as span:
        try:
            yield span
        except Exception:
            span.set_status(StatusCode.ERROR)
            raise
