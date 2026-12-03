import json
from dataclasses import dataclass

from radio_runtime import encode


@dataclass(frozen=True)
class PlayReceipt:
    session: str
    request_id: str
    beat: int
    seal_id: str
    partition: str
    sound: tuple[int, ...]
    sequence: int

    def to_document(self):
        return {
            'session': self.session, 'request_id': self.request_id, 'beat': self.beat,
            'seal_id': self.seal_id, 'partition': self.partition, 'sound': list(self.sound),
            'sequence': self.sequence,
        }


def initialize_receipts(connection):
    connection.executescript('''
        CREATE TABLE IF NOT EXISTS play_receipts (
            session TEXT NOT NULL,
            request_id TEXT NOT NULL,
            beat INTEGER NOT NULL,
            seal_id TEXT NOT NULL,
            partition TEXT NOT NULL CHECK (partition IN ('open', 'closed')),
            sound TEXT NOT NULL,
            sequence INTEGER NOT NULL CHECK (sequence > 0),
            PRIMARY KEY (session, request_id),
            UNIQUE (session, sequence),
            FOREIGN KEY (session, beat) REFERENCES received_beats(session, beat)
        );
        CREATE INDEX IF NOT EXISTS play_receipts_beat ON play_receipts(session, beat);
    ''')


def next_play_sequence(connection, session):
    row = connection.execute(
        'SELECT COALESCE(MAX(sequence), 0) + 1 AS next_seq FROM play_receipts WHERE session = ?', (session,)
    ).fetchone()
    return row['next_seq']


def store_receipt(connection, receipt: PlayReceipt):
    connection.execute('''
        INSERT INTO play_receipts(session, request_id, beat, seal_id, partition, sound, sequence)
        VALUES (?, ?, ?, ?, ?, ?, ?)
    ''', (receipt.session, receipt.request_id, receipt.beat, receipt.seal_id, receipt.partition,
          encode(receipt.sound), receipt.sequence))


def _from_row(row):
    return PlayReceipt(
        session=row['session'], request_id=row['request_id'], beat=row['beat'],
        seal_id=row['seal_id'], partition=row['partition'], sound=tuple(json.loads(row['sound'])),
        sequence=row['sequence'],
    )


def read_receipt(connection, session, request_id):
    row = connection.execute(
        'SELECT * FROM play_receipts WHERE session = ? AND request_id = ?', (session, request_id)
    ).fetchone()
    return _from_row(row) if row is not None else None


def list_receipts(connection, session, first, last):
    rows = connection.execute('''
        SELECT * FROM play_receipts WHERE session = ? AND beat BETWEEN ? AND ? ORDER BY sequence
    ''', (session, first, last))
    return [_from_row(row) for row in rows]
