import json
import sqlite3
from contextlib import contextmanager
from hashlib import sha256
from http.server import BaseHTTPRequestHandler
from urllib.parse import parse_qs, urlsplit


MAX_BEAT = (1 << 63) - 1
ROLES = ('a', 'b', 'remote')


class Problem(Exception):
    def __init__(self, status, code, detail, **fields):
        super().__init__(detail)
        self.status = status
        self.body = {'error': code, 'detail': detail, **fields}


def fields(value, *names):
    if not isinstance(value, dict) or value.keys() != set(names):
        raise Problem(400, 'invalid_fields', 'Expected fields: ' + ', '.join(names))
    return value


def identifier(value, name):
    if (not isinstance(value, str) or value == '' or not value.isprintable()
            or value != value.strip()):
        raise Problem(400, 'invalid_identifier', f'{name} must be a nonempty printable string')
    return value


def beat_number(value):
    if type(value) is not int or not 1 <= value <= MAX_BEAT:
        raise Problem(400, 'invalid_beat', 'Beat must be a positive 64-bit signed integer')
    return value


def query_beat(value):
    if not value.isascii() or not value.isdecimal() or len(value) > 19:
        raise Problem(400, 'invalid_beat', 'Beat query parameter must be a positive integer')
    return beat_number(int(value))


def beat_range(first, last):
    beat_number(first)
    beat_number(last)
    if first > last:
        raise Problem(400, 'invalid_range', 'First beat must precede or equal last beat')
    return first, last


def encode(value):
    return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(',', ':'))


def opening_identity(session, sources):
    return sha256(encode([session, sources]).encode('ascii')).hexdigest()


def seal_identity(open_id, beat):
    return sha256(encode([open_id, beat]).encode('ascii')).hexdigest()


@contextmanager
def database(path):
    connection = sqlite3.connect(path, isolation_level=None, timeout=10)
    connection.row_factory = sqlite3.Row
    try:
        connection.execute('PRAGMA foreign_keys = ON')
        yield connection
    finally:
        connection.close()


@contextmanager
def transaction(connection):
    connection.execute('BEGIN IMMEDIATE')
    try:
        yield
        connection.commit()
    except BaseException:
        connection.rollback()
        raise


def unique_object(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError(f'Duplicate JSON field: {key}')
        obj[key] = value
    return obj


class JsonHandler(BaseHTTPRequestHandler):
    post_routes = set()
    get_routes = set()

    def log_message(self, format, *args):
        pass

    def do_GET(self):
        self.handle_json(self.get_routes, False)

    def do_POST(self):
        self.handle_json(self.post_routes, True)

    def read_body(self):
        try:
            length = int(self.headers.get('Content-Length', '0'))
            if length <= 0:
                raise ValueError('A JSON body is required')
            raw = self.rfile.read(length)
            if len(raw) != length:
                raise ValueError('Incomplete body')
            return json.loads(raw.decode('utf-8'), object_pairs_hook=unique_object)
        except (ValueError, OverflowError, RecursionError) as exc:
            raise Problem(400, 'invalid_json', 'Expected a complete UTF-8 JSON object') from exc

    def send_json(self, status, result):
        body = encode(result).encode('ascii')
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def handle_json(self, routes, post):
        try:
            target = urlsplit(self.path)
            if target.path not in routes:
                raise Problem(404, 'unknown_route', 'Unknown route for this HTTP method')
            if post:
                if target.query:
                    raise Problem(400, 'unexpected_query', 'Use the JSON body for POST parameters')
                args = self.read_body()
            else:
                query = parse_qs(target.query, keep_blank_values=True)
                if any(len(values) != 1 for values in query.values()):
                    raise Problem(400, 'invalid_query', 'Query parameters must appear once')
                args = {name: values[0] for name, values in query.items()}
            with database(self.server.db_path) as connection:
                result = self.dispatch(connection, target.path, args)
            status = 200
        except Problem as exc:
            status, result = exc.status, exc.body
        try:
            self.send_json(status, result)
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True
