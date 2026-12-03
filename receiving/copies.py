import json
from dataclasses import dataclass

from receiving.envelope import BeatEnvelope
from radio_runtime import encode


@dataclass(frozen=True)
class ReceivedCopy:
    document: dict
    receipt: dict


def initialize_copies(connection):
    connection.executescript('''
        CREATE TABLE IF NOT EXISTS received_sessions (
            session TEXT PRIMARY KEY,
            open_id TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS received_beats (
            session TEXT NOT NULL REFERENCES received_sessions(session),
            beat INTEGER NOT NULL,
            envelope TEXT NOT NULL,
            receipt TEXT NOT NULL,
            PRIMARY KEY (session, beat)
        );
    ''')


def find_copy(connection, session, beat):
    row = connection.execute(
        'SELECT envelope, receipt FROM received_beats WHERE session = ? AND beat = ?', (session, beat)
    ).fetchone()
    if row is None:
        return None
    return ReceivedCopy(json.loads(row['envelope']), json.loads(row['receipt']))


def received_opening(connection, session):
    row = connection.execute('SELECT open_id FROM received_sessions WHERE session = ?', (session,)).fetchone()
    return row['open_id'] if row is not None else None


def has_received_session(connection, session):
    return received_opening(connection, session) is not None


def compare_copy(prior: ReceivedCopy, envelope: BeatEnvelope):
    return prior.document == envelope.to_document()


def store_copy(connection, envelope: BeatEnvelope):
    receipt = {
        'session': envelope.session, 'beat': envelope.beat, 'seal_id': envelope.seal_id,
        'receive_id': 'received-' + envelope.seal_id,
    }
    connection.execute(
        'INSERT OR IGNORE INTO received_sessions(session, open_id) VALUES (?, ?)',
        (envelope.session, envelope.open_id),
    )
    connection.execute(
        'INSERT INTO received_beats(session, beat, envelope, receipt) VALUES (?, ?, ?, ?)',
        (envelope.session, envelope.beat, encode(envelope.to_document()), encode(receipt)),
    )
    return receipt
