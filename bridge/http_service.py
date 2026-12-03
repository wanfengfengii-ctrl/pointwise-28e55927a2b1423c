import argparse
from http.server import ThreadingHTTPServer

from bridge.intake import accept_audio, initialize_intake
from bridge.program_mix import initialize_program, read_program, read_program_range
from bridge.seal import initialize_seals, seal_beat
from lines.opening import open_session
from lines.patch import patch_line
from lines.session import initialize_sessions
from lines.soundcheck import record_soundcheck
from radio_runtime import JsonHandler, database, fields, query_beat


class BridgeHttpHandler(JsonHandler):
    operations = {
        '/patch': (patch_line, ('session', 'line', 'role')),
        '/soundcheck': (record_soundcheck, ('session', 'line', 'samples')),
        '/open': (open_session, ('session',)),
        '/audio': (accept_audio, ('session', 'beat', 'source', 'samples')),
        '/seal': (seal_beat, ('session', 'beat')),
    }
    post_routes = operations.keys()
    get_routes = {'/program'}

    def dispatch(self, connection, path, args):
        if path == '/program':
            if 'beat' in args:
                fields(args, 'session', 'beat')
                return read_program(connection, args['session'], query_beat(args['beat']))
            fields(args, 'session', 'first', 'last')
            return read_program_range(connection, args['session'], query_beat(args['first']), query_beat(args['last']))
        operation, names = self.operations[path]
        return operation(connection, **fields(args, *names))


def serve_bridge(db_path, port=0):
    with database(db_path) as connection:
        initialize_sessions(connection)
        initialize_intake(connection)
        initialize_program(connection)
        initialize_seals(connection)
    server = ThreadingHTTPServer(('127.0.0.1', port), BridgeHttpHandler)
    server.db_path = db_path
    return server


def main():
    parser = argparse.ArgumentParser(description='Run the community radio bridge')
    parser.add_argument('--db', required=True)
    parser.add_argument('--port', type=int, default=8081)
    args = parser.parse_args()
    with serve_bridge(args.db, args.port) as server:
        print(f'http://127.0.0.1:{server.server_port}', flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == '__main__':
    main()
