import argparse
from http.server import ThreadingHTTPServer

from airorder import service as air_order
from airorder.contract import parse_action_args
from airorder.ledger import initialize_air_order
from bridge.intake import accept_audio, initialize_intake
from bridge.program_mix import initialize_program, read_program, read_program_range
from bridge.seal import initialize_seals
from lines.opening import open_session
from lines.patch import patch_line
from lines.session import initialize_sessions
from lines.soundcheck import record_soundcheck
from radio_runtime import JsonHandler, Problem, database, fields, query_beat
from review.program_source import program_origin


class BridgeHttpHandler(JsonHandler):
    operations = {
        '/patch': (patch_line, ('session', 'line', 'role')),
        '/soundcheck': (record_soundcheck, ('session', 'line', 'samples')),
        '/open': (open_session, ('session',)),
        '/audio': (accept_audio, ('session', 'beat', 'source', 'samples')),
    }
    post_routes = set(operations) | {
        '/seal', '/air-order/register', '/air-order/witness',
    }
    get_routes = {'/program', '/air-order/evidence'}

    def dispatch(self, connection, path, args):
        if path == '/program':
            if 'beat' in args:
                fields(args, 'session', 'beat')
                return read_program(connection, args['session'], query_beat(args['beat']))
            fields(args, 'session', 'first', 'last')
            return read_program_range(connection, args['session'], query_beat(args['first']), query_beat(args['last']))
        if path == '/seal':
            values, offline = parse_action_args(args, ('session', 'beat'))
            return air_order.seal_action(
                connection, getattr(self.server, 'site_url', None),
                values['session'], values['beat'], offline)
        if path == '/air-order/register':
            return air_order.register(connection, args)
        if path == '/air-order/witness':
            return air_order.witness(connection, args)
        if path == '/air-order/evidence':
            fields(args, 'session', 'order_id')
            return air_order.evidence_document(connection, args['session'], args['order_id'])
        operation, names = self.operations[path]
        return operation(connection, **fields(args, *names))


def serve_bridge(db_path, port=0, site_url=None):
    with database(db_path) as connection:
        initialize_sessions(connection)
        initialize_intake(connection)
        initialize_program(connection)
        initialize_seals(connection)
        initialize_air_order(connection)
    server = ThreadingHTTPServer(('127.0.0.1', port), BridgeHttpHandler)
    server.db_path = db_path
    server.site_url = program_origin(site_url) if site_url else None
    return server


def main():
    parser = argparse.ArgumentParser(description='Run the community radio bridge')
    parser.add_argument('--db', required=True)
    parser.add_argument('--port', type=int, default=8081)
    parser.add_argument('--site', default=None,
                        help='Optional field station base URL for symmetric air-order attestation')
    args = parser.parse_args()
    try:
        server = serve_bridge(args.db, args.port, site_url=args.site)
    except ValueError as exc:
        parser.error(str(exc))
    with server:
        print(f'http://127.0.0.1:{server.server_port}', flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == '__main__':
    main()
