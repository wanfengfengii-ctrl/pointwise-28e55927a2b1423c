import json
import socket
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Thread
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import ProxyHandler, Request, build_opener

from bridge.http_service import serve_bridge
from receiving.http_service import ReceivingHttpHandler, serve_receiving


SESSION = 'morning'
LINES = {'a': 'mic-a', 'b': 'mic-b', 'remote': 'guest-line'}


class LiveServer:
    def __init__(self, server):
        self.server = server
        self.port = server.server_port
        self.thread = Thread(target=server.serve_forever, kwargs={'poll_interval': 0.01}, daemon=True)
        self.thread.start()

    def stop(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)
        if self.thread.is_alive():
            raise RuntimeError('HTTP server thread did not stop')


def http(port, path, verb, args):
    url = f'http://127.0.0.1:{port}{path}'
    if verb == 'GET':
        request = Request(url + '?' + urlencode(args))
    else:
        request = Request(url, data=json.dumps(args).encode('utf-8'),
                          headers={'Content-Type': 'application/json'}, method='POST')
    opener = build_opener(ProxyHandler({}))
    try:
        response = opener.open(request, timeout=5)
    except HTTPError as exc:
        response = exc
    with response:
        return response.code, json.load(response)


def ok(reply):
    status, body = reply
    if status != 200:
        raise AssertionError(f'Expected successful reply, got {status}: {body}')
    return body


class Radio:
    def __init__(self, directory, session):
        self.bridge_db = directory / 'bridge.sqlite3'
        self.site_db = directory / 'floor.sqlite3'
        self.session = session
        self.bridge_port = self.site_port = 0
        self.bridge_service = self.site_service = None
        self.drop_id = None
        self.dropped = Event()

    def start_bridge(self):
        self.bridge_service = LiveServer(serve_bridge(self.bridge_db, self.bridge_port))
        self.bridge_port = self.bridge_service.port
        self._wire_site_url()

    def start_site(self):
        fixture = self

        class TransportHandler(ReceivingHttpHandler):
            def send_json(self, status, result):
                if (fixture.drop_id is not None and self.path == '/play' and status == 200 and
                        result['request_id'] == fixture.drop_id):
                    fixture.drop_id = None
                    self.close_connection = True
                    self.connection.shutdown(socket.SHUT_RDWR)
                    fixture.dropped.set()
                    return
                super().send_json(status, result)

        address = f'http://127.0.0.1:{self.bridge_port}'
        self.site_service = LiveServer(serve_receiving(self.site_db, address, self.site_port, TransportHandler))
        self.site_port = self.site_service.port
        self._wire_site_url()

    def _wire_site_url(self):
        if self.bridge_service is not None and self.site_service is not None:
            self.bridge_service.server.site_url = f'http://127.0.0.1:{self.site_port}'

    def stop_bridge(self):
        if self.bridge_service is not None:
            self.bridge_service.stop()
            self.bridge_service = None

    def stop_site(self):
        if self.site_service is not None:
            self.site_service.stop()
            self.site_service = None

    def reopen_site(self):
        self.stop_site()
        self.start_site()

    def bridge(self, path, verb='POST', **args):
        return http(self.bridge_port, path, verb, {'session': self.session, **args})

    def site(self, path, verb='POST', **args):
        return http(self.site_port, path, verb, {'session': self.session, **args})

    def open_show(self, lines=None):
        lines = LINES if lines is None else lines
        for role, line in lines.items():
            ok(self.bridge('/patch', line=line, role=role))
        for line in lines.values():
            ok(self.bridge('/soundcheck', line=line, samples=[9, -1]))
        return ok(self.bridge('/open'))

    def finish_beat(self, beat, a, b, remote, *, lines=None):
        lines = LINES if lines is None else lines
        for role, samples in zip(('a', 'b', 'remote'), (a, b, remote), strict=True):
            ok(self.bridge('/audio', beat=beat, source=lines[role], samples=samples))
        return ok(self.bridge('/seal', beat=beat))

    def receive(self, sealed):
        copy = sealed['envelope']
        return self.site('/receive', beat=copy['beat'], envelope=copy)


@contextmanager
def live_radio(session=SESSION):
    with TemporaryDirectory(prefix='qinghe-radio-') as directory:
        radio = Radio(Path(directory), session)
        try:
            radio.start_bridge()
            radio.start_site()
            yield radio
        finally:
            try:
                radio.stop_site()
            finally:
                radio.stop_bridge()
