import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import ExportTraceServiceRequest
from requests import Session

from guide.observability import telemetry
from guide.rag.pipeline import run_question
from guide.sources import Source


@pytest.mark.parametrize(
    'endpoint,traces_endpoint,expected',
    [
        ('https://cloud.langfuse.com/api/public/otel', None, 'https://cloud.langfuse.com/api/public/otel/v1/traces'),
        ('https://cloud.langfuse.com/api/public/otel/', '', 'https://cloud.langfuse.com/api/public/otel/v1/traces'),
        (
            'https://cloud.langfuse.com/api/public/otel',
            'https://us.cloud.langfuse.com/api/public/otel/v1/traces',
            'https://us.cloud.langfuse.com/api/public/otel/v1/traces',
        ),
        ('https://cloud.langfuse.com/api/public/otel', '   ', 'https://cloud.langfuse.com/api/public/otel/v1/traces'),
        ('http://127.0.0.1:4318', None, 'http://127.0.0.1:4318/v1/traces'),
        ('http://localhost:3000/api/public/otel', None, 'http://localhost:3000/api/public/otel/v1/traces'),
    ],
)
def test_resolve_otlp_endpoint_builds_and_validates_urls(endpoint, traces_endpoint, expected):
    assert telemetry.resolve_otlp_endpoint(endpoint, traces_endpoint) == expected


@pytest.mark.parametrize(
    'endpoint,traces_endpoint',
    [
        (None, None),
        ('', ''),
        ('   ', '   '),
        ('http://cloud.langfuse.com/api/public/otel', None),
        ('ftp://cloud.langfuse.com/api/public/otel', None),
        ('https://user:pass@cloud.langfuse.com/api/public/otel', None),
        ('https://cloud.langfuse.com/api/public/otel?token=secret', None),
        ('https://cloud.langfuse.com/api/public/otel#frag', None),
        ('https://cloud.langfuse.com:99999/api/public/otel', None),
        ('https://cloud.langfuse.com/api/public/otel with-space', None),
        (None, 'http://remote.example/v1/traces'),
    ],
)
def test_invalid_otlp_endpoint_is_rejected(endpoint, traces_endpoint):
    with pytest.raises(ValueError):
        telemetry.create_provider(False, otlp=True, endpoint=endpoint, traces_endpoint=traces_endpoint)


@pytest.mark.parametrize(
    'raw_headers,expected',
    [
        (None, {}),
        ('', {}),
        ('   ', {}),
        (
            'Authorization=Bearer sk-lf-test,langfuse-project-id=proj-1,x-langfuse-ingestion-version=4',
            {
                'authorization': 'Bearer sk-lf-test',
                'langfuse-project-id': 'proj-1',
                'x-langfuse-ingestion-version': '4',
            },
        ),
        (
            'Authorization=Basic%20dXNlcjpwYXNz==',
            {'authorization': 'Basic dXNlcjpwYXNz=='},
        ),
    ],
)
def test_parse_otlp_headers_accepts_standard_and_encoded_values(raw_headers, expected):
    assert telemetry.parse_otlp_headers(raw_headers) == expected


@pytest.mark.parametrize(
    'raw_headers',
    [
        'Authorization Bearer sk-lf-test',
        '=value',
        'Authorization=',
        'Authorization=Bearer sk-lf-test,',
        'Bad Header=value',
        'Authorization=Bearer sk-lf-test\r\nX-Injected: 1',
    ],
)
def test_invalid_otlp_headers_are_rejected(raw_headers):
    with pytest.raises(ValueError):
        telemetry.create_provider(
            False,
            otlp=True,
            endpoint='https://cloud.langfuse.com/api/public/otel',
            headers=raw_headers,
        )


def test_otlp_disabled_ignores_missing_or_invalid_otlp_settings():
    provider = telemetry.create_provider_from_env(
        {
            'GUIDE_TRACE_CONSOLE': '0',
            'GUIDE_TRACE_OTLP': '0',
            'OTEL_EXPORTER_OTLP_ENDPOINT': 'http://invalid.example',
            'OTEL_EXPORTER_OTLP_HEADERS': 'malformed',
        }
    )
    with provider.get_tracer('test').start_as_current_span('disabled') as span:
        assert not span.is_recording()


def test_exports_private_safe_spans_over_otlp_to_local_receiver(monkeypatch):
    received = []

    class Receiver(BaseHTTPRequestHandler):
        def do_POST(self):
            headers = {key.lower(): value for key, value in self.headers.items()}
            payload = self.rfile.read(int(self.headers['Content-Length']))
            received.append((self.path, headers, payload))
            self.send_response(200)
            self.end_headers()

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(('127.0.0.1', 0), Receiver)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    target = f'http://127.0.0.1:{server.server_port}/api/public/otel/v1/traces'
    destinations = []

    class LocalSession(Session):
        def request(self, method, url, *args, **kwargs):
            destinations.append((url, self.max_redirects, kwargs.get('allow_redirects')))
            return super().request(method, target, *args, **kwargs)

    monkeypatch.setattr(telemetry, 'Session', LocalSession)
    provider = telemetry.create_provider_from_env(
        {
            'GUIDE_TRACE_CONSOLE': '0',
            'GUIDE_TRACE_OTLP': '1',
            'OTEL_EXPORTER_OTLP_ENDPOINT': 'https://cloud.langfuse.com/api/public/otel',
            'OTEL_EXPORTER_OTLP_HEADERS': (
                'Authorization=Bearer fake-secret-token,'
                'langfuse-project-id=proj-demo,'
                'x-langfuse-ingestion-version=4'
            ),
        }
    )
    monkeypatch.setattr(telemetry, 'tracer', provider.get_tracer('test'))
    try:
        response = run_question(
            'pergunta privada',
            [Source('Example', 1, 'Frodo carried the ring.')],
            lambda q: {'decision': 'allow', 'question': 'Who carried the ring?'},
            lambda q, c: {
                'status': 'answered',
                'answer': 'Frodo',
                'citations': [{'source': 0, 'excerpt': 'Frodo carried the ring.', 'translation': 'Frodo levou o anel.'}],
            },
        )
        assert response['status'] == 'answered'
        assert provider.force_flush(timeout_millis=5000)
        assert destinations == [('https://cloud.langfuse.com/api/public/otel/v1/traces', 0, False)]
        assert len(received) == 1
        path, headers, payload = received[0]
        assert path == '/api/public/otel/v1/traces'
        assert headers['authorization'] == 'Bearer fake-secret-token'
        assert headers['langfuse-project-id'] == 'proj-demo'
        assert headers['x-langfuse-ingestion-version'] == '4'
        request = ExportTraceServiceRequest.FromString(payload)
        spans = [span for resource in request.resource_spans for scope in resource.scope_spans for span in scope.spans]
        assert {span.name for span in spans} == {'guide.question', 'guide.screening', 'guide.retrieval', 'guide.answer'}
        for secret in (b'pergunta privada', b'Who carried', b'Frodo carried', b'Frodo levou', b'fake-secret-token'):
            assert secret not in payload
    finally:
        provider.shutdown()
        server.shutdown()
        server.server_close()
        thread.join()


def test_traces_headers_override_generic_headers_from_env():
    received = []

    class Receiver(BaseHTTPRequestHandler):
        def do_POST(self):
            headers = {key.lower(): value for key, value in self.headers.items()}
            self.rfile.read(int(self.headers['Content-Length']))
            received.append(headers)
            self.send_response(200)
            self.end_headers()

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(('127.0.0.1', 0), Receiver)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    endpoint = f'http://127.0.0.1:{server.server_port}/v1/traces'
    override_provider = telemetry.create_provider_from_env(
        {
            'GUIDE_TRACE_OTLP': '1',
            'OTEL_EXPORTER_OTLP_TRACES_ENDPOINT': endpoint,
            'OTEL_EXPORTER_OTLP_HEADERS': 'Authorization=Bearer generic-token',
            'OTEL_EXPORTER_OTLP_TRACES_HEADERS': 'Authorization=Bearer traces-token',
        }
    )
    fallback_provider = telemetry.create_provider_from_env(
        {
            'GUIDE_TRACE_OTLP': '1',
            'OTEL_EXPORTER_OTLP_TRACES_ENDPOINT': endpoint,
            'OTEL_EXPORTER_OTLP_HEADERS': 'Authorization=Bearer generic-token',
            'OTEL_EXPORTER_OTLP_TRACES_HEADERS': '   ',
        }
    )
    try:
        with override_provider.get_tracer('test').start_as_current_span('guide.override'):
            pass
        assert override_provider.force_flush(timeout_millis=5000)
        with fallback_provider.get_tracer('test').start_as_current_span('guide.fallback'):
            pass
        assert fallback_provider.force_flush(timeout_millis=5000)
        assert len(received) == 2
        assert received[0]['authorization'] == 'Bearer traces-token'
        assert received[1]['authorization'] == 'Bearer generic-token'
    finally:
        override_provider.shutdown()
        fallback_provider.shutdown()
        server.shutdown()
        server.server_close()
        thread.join()
