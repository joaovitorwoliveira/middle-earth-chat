import os
import re
import sys
from contextlib import contextmanager
from urllib.parse import unquote, urlsplit

from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, ConsoleSpanExporter, SimpleSpanProcessor
from opentelemetry.trace import StatusCode
from requests import Session


LOOPBACK_HOSTS = frozenset({'localhost', '127.0.0.1', '::1'})
HEADER_NAME_PATTERN = re.compile(r"^[!#$%&'*+\-.^_`|~0-9A-Za-z]+$")


def resolve_otlp_endpoint(endpoint=None, traces_endpoint=None):
    if traces_endpoint and traces_endpoint.strip():
        candidate = traces_endpoint.strip()
    elif endpoint and endpoint.strip():
        candidate = f"{endpoint.strip().rstrip('/')}/v1/traces"
    else:
        raise ValueError('OTLP tracing requires OTEL_EXPORTER_OTLP_ENDPOINT or OTEL_EXPORTER_OTLP_TRACES_ENDPOINT')
    if any(ch.isspace() or ord(ch) < 32 for ch in candidate):
        raise ValueError('OTLP endpoint contains invalid whitespace or control characters')
    parsed = urlsplit(candidate)
    if (
        not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError('OTLP endpoint must be a valid URL without credentials, query, or fragment')
    _ = parsed.port
    scheme = parsed.scheme.lower()
    if scheme == 'https':
        return candidate
    if scheme == 'http' and parsed.hostname.lower() in LOOPBACK_HOSTS:
        return candidate
    raise ValueError('OTLP endpoint must use https, or http on loopback only')


def parse_otlp_headers(raw_headers=None):
    if raw_headers is None:
        return {}
    if not isinstance(raw_headers, str):
        raise ValueError('OTLP headers must be a string')
    stripped = raw_headers.strip()
    if not stripped:
        return {}
    headers = {}
    for entry in stripped.split(','):
        item = entry.strip()
        if not item or '=' not in item:
            raise ValueError('OTLP headers must be comma-separated key=value pairs')
        raw_name, raw_value = item.split('=', 1)
        name = unquote(raw_name).strip()
        value = unquote(raw_value).strip()
        if not HEADER_NAME_PATTERN.fullmatch(name):
            raise ValueError('OTLP header name is invalid')
        if not value or '\r' in value or '\n' in value:
            raise ValueError('OTLP header value is invalid')
        headers[name.lower()] = value
    return headers


def create_provider(console, otlp=False, endpoint=None, traces_endpoint=None, headers=None):
    if not console and not otlp:
        return trace.NoOpTracerProvider()
    resolved_endpoint = resolve_otlp_endpoint(endpoint, traces_endpoint) if otlp else None
    resolved_headers = parse_otlp_headers(headers) if otlp else {}
    provider = TracerProvider(resource=Resource({'service.name': 'middle-earth-guide'}))
    if console:
        provider.add_span_processor(SimpleSpanProcessor(ConsoleSpanExporter(out=sys.stderr)))
    if otlp:
        session = Session()
        session.max_redirects = 0
        exporter = OTLPSpanExporter(
            endpoint=resolved_endpoint,
            headers=resolved_headers,
            session=session,
            timeout=5,
        )
        provider.add_span_processor(BatchSpanProcessor(exporter))
    return provider


def create_tracer(console, otlp=False, endpoint=None, traces_endpoint=None, headers=None):
    if not console and not otlp:
        return trace.NoOpTracerProvider().get_tracer('middle-earth-guide')
    provider = create_provider(
        console,
        otlp=otlp,
        endpoint=endpoint,
        traces_endpoint=traces_endpoint,
        headers=headers,
    )
    return provider.get_tracer('middle-earth-guide')


def create_provider_from_env(env=None):
    source = os.environ if env is None else env
    traces_headers = source.get('OTEL_EXPORTER_OTLP_TRACES_HEADERS')
    raw_headers = traces_headers if traces_headers and traces_headers.strip() else source.get('OTEL_EXPORTER_OTLP_HEADERS')
    return create_provider(
        source.get('GUIDE_TRACE_CONSOLE') == '1',
        otlp=source.get('GUIDE_TRACE_OTLP') == '1',
        endpoint=source.get('OTEL_EXPORTER_OTLP_ENDPOINT'),
        traces_endpoint=source.get('OTEL_EXPORTER_OTLP_TRACES_ENDPOINT'),
        headers=raw_headers,
    )


tracer = create_provider_from_env().get_tracer('middle-earth-guide')


@contextmanager
def stage(name):
    with tracer.start_as_current_span(name, record_exception=False, set_status_on_exception=False) as span:
        try:
            yield span
        except Exception:
            span.set_status(StatusCode.ERROR)
            raise
