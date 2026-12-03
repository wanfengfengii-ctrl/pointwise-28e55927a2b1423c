import argparse
from http.server import ThreadingHTTPServer

from airorder import service as air_order
from airorder.contract import parse_action_args
from airorder.ledger import initialize_air_order
from monitor.partition import initialize_partitions, set_partition
from monitor.receipts import initialize_receipts, read_receipt
from receiving.accept import accept_beat
from receiving.copies import initialize_copies
from review.close import close_session, initialize_reports
from review.program_source import program_origin
from review.readback import read_report
from radio_runtime import JsonHandler, Problem, database, fields, identifier


class ReceivingHttpHandler(JsonHandler):
    operations = {
        '/receive': (accept_beat, ('session', 'beat', 'envelope')),
        '/partition': (set_partition, ('session', 'state')),
    }
    post_routes = {
        '/receive', '/partition', '/play', '/close',
        '/air-order', '/air-order/register', '/air-order/witness',
    }
    get_routes = {'/receipt', '/report', '/air-order'}

    def dispatch(self, connection, path, args):
        if path == '/close':
            fields(args, 'session', 'first', 'last', 'report_id')
            return close_session(connection, self.server.bridge_url, **args)
        if path == '/play':
            values, offline = parse_action_args(args, ('session', 'beat', 'request_id'))
            return air_order.play_action(
                connection, self.server.bridge_url,
                values['session'], values['beat'], values['request_id'], offline)
        if path == '/air-order':
            if self.command == 'GET':
                return air_order.read_review(connection, self.server.bridge_url, args)
            return air_order.submit_review(connection, self.server.bridge_url, args)
        if path == '/air-order/register':
            return air_order.register(connection, args)
        if path == '/air-order/witness':
            return air_order.witness(connection, args)
        if path == '/receipt':
            fields(args, 'session', 'request_id')
            session = identifier(args['session'], 'session')
            request_id = identifier(args['request_id'], 'request_id')
            receipt = read_receipt(connection, session, request_id)
            if receipt is None:
                raise Problem(404, 'missing_receipt', 'No successful play for this request')
            return receipt.to_document()
        if path == '/report':
            fields(args, 'session', 'report_id')
            session = identifier(args['session'], 'session')
            report_id = identifier(args['report_id'], 'report_id')
            report = read_report(connection, session, report_id)
            if report is None:
                raise Problem(404, 'missing_report', 'No report for this number')
            return report
        operation, names = self.operations[path]
        return operation(connection, **fields(args, *names))


def serve_receiving(db_path, bridge_url, port=0, handler_class=ReceivingHttpHandler):
    bridge_url = program_origin(bridge_url)
    with database(db_path) as connection:
        initialize_copies(connection)
        initialize_partitions(connection)
        initialize_receipts(connection)
        initialize_reports(connection)
        initialize_air_order(connection)
    server = ThreadingHTTPServer(('127.0.0.1', port), handler_class)
    server.db_path = db_path
    server.bridge_url = bridge_url
    return server


def main():
    parser = argparse.ArgumentParser(description='Run the radio field receiving station')
    parser.add_argument('--db', required=True)
    parser.add_argument('--port', type=int, default=8082)
    parser.add_argument('--bridge', required=True)
    args = parser.parse_args()
    try:
        server = serve_receiving(args.db, args.bridge, args.port)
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
