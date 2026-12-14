import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import ExportTraceServiceRequest
from requests import Session

from guide.observability import telemetry
from guide.sources import Source
from guide.rag.pipeline import run_question


@pytest.mark.parametrize('site,key', [(None, 'test-key'), ('unknown.example', 'test-key'), ('datadoghq.com', ''), ('datadoghq.com', None)])
def test_invalid_datadog_configuration_is_rejected(site, key):
    with pytest.raises(ValueError):
        telemetry.create_provider(False, True, site, key)


def test_datadog_disabled_requires_no_credentials():
    provider = telemetry.create_provider(False, False, None, None)
    with provider.get_tracer('test').start_as_current_span('disabled') as span:
        assert not span.is_recording()


def test_exports_private_safe_spans_over_otlp_to_local_receiver(monkeypatch):
    received = []
    class Receiver(BaseHTTPRequestHandler):
        def do_POST(self):
            received.append((self.path, self.headers.get('dd-api-key'), self.rfile.read(int(self.headers['Content-Length']))))
            self.send_response(200)
            self.end_headers()
        def log_message(self, *args):
            pass
    server = ThreadingHTTPServer(('127.0.0.1', 0), Receiver)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    target = f'http://127.0.0.1:{server.server_port}/v1/traces'
    destinations = []
    class LocalSession(Session):
        def request(self, method, url, *args, **kwargs):
            destinations.append((url, self.max_redirects, kwargs.get('allow_redirects')))
            return super().request(method, target, *args, **kwargs)
    monkeypatch.setattr(telemetry, 'Session', LocalSession)
    provider = telemetry.create_provider(False, True, 'datadoghq.com', 'fake-key-for-test')
    monkeypatch.setattr(telemetry, 'tracer', provider.get_tracer('test'))
    try:
        response = run_question('pergunta privada', [Source('Example', 1, 'Frodo carried the ring.')],
                                lambda q: {'decision': 'allow', 'question': 'Who carried the ring?'},
                                lambda q, c: {'status': 'answered', 'answer': 'Frodo', 'citations': [{'source': 0, 'excerpt': 'Frodo carried the ring.', 'translation': 'Frodo levou o anel.'}]})
        assert response['status'] == 'answered'
        assert provider.force_flush(timeout_millis=5000)
        assert destinations == [('https://otlp.datadoghq.com/v1/traces', 0, False)]
        assert len(received) == 1
        path, key, payload = received[0]
        assert path == '/v1/traces'
        assert key == 'fake-key-for-test'
        request = ExportTraceServiceRequest.FromString(payload)
        spans = [span for resource in request.resource_spans for scope in resource.scope_spans for span in scope.spans]
        assert {span.name for span in spans} == {'guide.question', 'guide.screening', 'guide.retrieval', 'guide.answer'}
        for secret in (b'pergunta privada', b'Who carried', b'Frodo carried', b'Frodo levou', b'fake-key-for-test'):
            assert secret not in payload
    finally:
        provider.shutdown()
        server.shutdown()
        server.server_close()
        thread.join()
