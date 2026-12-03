"""Durable per-end air-order stores: registrations, hash-chained ledgers,
delivery notes and signed decisions.

Every table lives in the same independent SQLite file as the end's original
business tables.  Nothing here uses cross-host clocks: ordering arguments are
built only from local monotonic ``seq`` values, hash chains and the causal
observation pointers recorded while the original transactions commit.
"""

import json
from dataclasses import dataclass

from airorder.contract import (
    GENESIS_HASH,
    event_chain_hash,
    fact_hash,
    play_fact,
    program_fact,
)
from radio_runtime import Problem, encode, transaction


@dataclass(frozen=True)
class AirContext:
    order_id: str
    registration: dict
    offline: bool
    peer_preview: dict | None = None


def initialize_air_order(connection):
    connection.executescript('''
        CREATE TABLE IF NOT EXISTS ao_registrations (
            order_id TEXT PRIMARY KEY,
            session TEXT NOT NULL UNIQUE,
            play_beat INTEGER NOT NULL,
            play_request_id TEXT NOT NULL,
            program_beat INTEGER NOT NULL,
            doc TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS ao_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session TEXT NOT NULL,
            order_id TEXT NOT NULL,
            seq INTEGER NOT NULL,
            origin TEXT NOT NULL CHECK (origin IN ('home', 'peer')),
            side TEXT NOT NULL CHECK (side IN ('site', 'bridge')),
            kind TEXT NOT NULL CHECK (kind IN ('play', 'program')),
            nonce TEXT NOT NULL,
            fact_hash TEXT NOT NULL,
            payload TEXT NOT NULL,
            observed_seq INTEGER,
            prev_hash TEXT NOT NULL,
            chain_hash TEXT NOT NULL,
            UNIQUE (order_id, seq),
            UNIQUE (order_id, nonce)
        );
        CREATE TABLE IF NOT EXISTS ao_deliveries (
            order_id TEXT NOT NULL,
            nonce TEXT NOT NULL,
            peer TEXT NOT NULL,
            status TEXT NOT NULL,
            detail TEXT,
            peer_seq INTEGER,
            PRIMARY KEY (order_id, nonce, peer)
        );
        CREATE TABLE IF NOT EXISTS ao_decisions (
            session TEXT NOT NULL,
            order_id TEXT NOT NULL,
            relation TEXT NOT NULL CHECK (relation IN ('play_first', 'program_first', 'unknown')),
            evidence TEXT,
            doc TEXT NOT NULL,
            PRIMARY KEY (session, order_id)
        );
        CREATE INDEX IF NOT EXISTS ao_events_order ON ao_events(order_id, seq);
    ''')


# ---------------------------------------------------------------- registrations

def store_registration(connection, doc):
    """Insert a registration or reclaim the identical document.

    A different document on an occupied order id or an occupied session is a
    409 binding conflict.  Caller owns no transaction; this function takes one.
    """
    with transaction(connection):
        by_order = connection.execute(
            'SELECT doc FROM ao_registrations WHERE order_id = ?', (doc['order_id'],)
        ).fetchone()
        if by_order is not None:
            existing = json.loads(by_order['doc'])
            if existing == doc:
                return dict(doc)
            raise Problem(409, 'registration_conflict',
                          'The air-order number is already bound to different parameters')
        by_session = connection.execute(
            'SELECT order_id FROM ao_registrations WHERE session = ?', (doc['session'],)
        ).fetchone()
        if by_session is not None:
            raise Problem(409, 'registration_conflict',
                          'This session already has a registered air-order pair')
        connection.execute('''
            INSERT INTO ao_registrations
                (order_id, session, play_beat, play_request_id, program_beat, doc)
            VALUES (?, ?, ?, ?, ?, ?)
        ''', (doc['order_id'], doc['session'], doc['play_beat'], doc['play_request_id'],
              doc['program_beat'], encode(doc)))
        return dict(doc)


def get_registration(connection, session, order_id):
    row = connection.execute(
        'SELECT doc FROM ao_registrations WHERE session = ? AND order_id = ?',
        (session, order_id),
    ).fetchone()
    return json.loads(row['doc']) if row is not None else None


def find_play_registration(connection, session, beat, request_id):
    row = connection.execute('''
        SELECT doc FROM ao_registrations
        WHERE session = ? AND play_beat = ? AND play_request_id = ?
    ''', (session, beat, request_id)).fetchone()
    return json.loads(row['doc']) if row is not None else None


def find_session_registration(connection, session):
    row = connection.execute(
        'SELECT doc FROM ao_registrations WHERE session = ?', (session,)
    ).fetchone()
    return json.loads(row['doc']) if row is not None else None


def find_program_registration(connection, session, beat):
    row = connection.execute('''
        SELECT doc FROM ao_registrations
        WHERE session = ? AND program_beat = ?
    ''', (session, beat)).fetchone()
    return json.loads(row['doc']) if row is not None else None


# ---------------------------------------------------------------------- ledger

def _event_row(row):
    return {
        'seq': row['seq'],
        'origin': row['origin'],
        'side': row['side'],
        'kind': row['kind'],
        'nonce': row['nonce'],
        'fact_hash': row['fact_hash'],
        'payload': json.loads(row['payload']),
        'observed_seq': row['observed_seq'],
        'prev_hash': row['prev_hash'],
        'chain_hash': row['chain_hash'],
    }


def list_events(connection, order_id):
    rows = connection.execute(
        'SELECT * FROM ao_events WHERE order_id = ? ORDER BY seq', (order_id,)
    ).fetchall()
    return [_event_row(row) for row in rows]


def append_event(connection, *, session, order_id, origin, side, kind, nonce,
                 fact, payload, observed_seq=None):
    """Append one chained event.  Runs in the caller's transaction.

    Returns ``(event, created)``; a repeated nonce reclaims the existing event
    so retries and late redeliveries never duplicate a ledger entry.
    """
    existing = connection.execute(
        'SELECT * FROM ao_events WHERE order_id = ? AND nonce = ?', (order_id, nonce)
    ).fetchone()
    if existing is not None:
        return _event_row(existing), False
    head = connection.execute(
        'SELECT seq, chain_hash FROM ao_events WHERE order_id = ? ORDER BY seq DESC LIMIT 1',
        (order_id,),
    ).fetchone()
    seq = (head['seq'] + 1) if head is not None else 1
    prev_hash = head['chain_hash'] if head is not None else GENESIS_HASH
    if observed_seq is None:
        observed_seq = head['seq'] if head is not None else 0
    payload_text = encode(payload)
    fhash = fact_hash(fact)
    chain_hash = event_chain_hash(
        order_id, seq, origin, side, kind, nonce, fhash, payload_text,
        observed_seq, prev_hash,
    )
    connection.execute('''
        INSERT INTO ao_events
            (session, order_id, seq, origin, side, kind, nonce, fact_hash,
             payload, observed_seq, prev_hash, chain_hash)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    ''', (session, order_id, seq, origin, side, kind, nonce, fhash,
          payload_text, observed_seq, prev_hash, chain_hash))
    row = connection.execute(
        'SELECT * FROM ao_events WHERE order_id = ? AND nonce = ?', (order_id, nonce)
    ).fetchone()
    return _event_row(row), True


def record_home_play(connection, air: AirContext, receipt):
    """Append P's home ledger event atomically with the play receipt insert."""
    fact = play_fact(receipt)
    payload = {
        'fact': fact,
        'offline': air.offline,
        'peer_preview': air.peer_preview,
        'original': {
            'service': 'receiving', 'table': 'play_receipts',
            'key': {'session': receipt.session, 'request_id': receipt.request_id},
            'sequence': receipt.sequence,
        },
    }
    return append_event(
        connection, session=receipt.session, order_id=air.order_id,
        origin='home', side='site', kind='play', nonce='home:site:play',
        fact=fact, payload=payload,
    )


def record_home_program(connection, air: AirContext, program):
    """Append C's home ledger event atomically with the seal insert."""
    fact = program_fact(program)
    payload = {
        'fact': fact,
        'offline': air.offline,
        'peer_preview': None,
        'original': {
            'service': 'bridge', 'table': 'sealed_beats',
            'key': {'session': program['session'], 'beat': program['beat']},
            'open_id': program['open_id'], 'seal_id': program['seal_id'],
        },
    }
    return append_event(
        connection, session=program['session'], order_id=air.order_id,
        origin='home', side='bridge', kind='program', nonce='home:bridge:program',
        fact=fact, payload=payload,
    )


def ingest_peer_event(connection, witness):
    """Durably record an attestation pushed by the other end (idempotent)."""
    payload = {
        'fact': witness['fact'],
        'offline': witness['offline'],
        'home_nonce': witness['home_nonce'],
        'registration': witness['registration'],
    }
    return append_event(
        connection, session=witness['session'], order_id=witness['order_id'],
        origin='peer', side=witness['origin_side'], kind=witness['home_kind'],
        nonce=witness['nonce'], fact=witness['fact'], payload=payload,
    )


def verify_chain_for_order(order_id, events):
    prev_hash = GENESIS_HASH
    for expected_seq, event in enumerate(events, start=1):
        if event.get('seq') != expected_seq or event.get('prev_hash') != prev_hash:
            return False
        payload_text = encode(event.get('payload') or {})
        rebuilt = event_chain_hash(
            order_id, event['seq'], event['origin'], event['side'], event['kind'],
            event['nonce'], event['fact_hash'], payload_text,
            event.get('observed_seq'), event['prev_hash'],
        )
        if rebuilt != event['chain_hash']:
            return False
        prev_hash = event['chain_hash']
    return True


# ---------------------------------------------------------------- deliveries

def record_delivery(connection, order_id, nonce, peer, status, detail=None, peer_seq=None):
    with transaction(connection):
        connection.execute('''
            INSERT INTO ao_deliveries(order_id, nonce, peer, status, detail, peer_seq)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(order_id, nonce, peer) DO UPDATE SET
                status = excluded.status, detail = excluded.detail,
                peer_seq = excluded.peer_seq
        ''', (order_id, nonce, peer, status, detail, peer_seq))


# ---------------------------------------------------------------- decisions

def read_decision(connection, session, order_id):
    row = connection.execute(
        'SELECT doc FROM ao_decisions WHERE session = ? AND order_id = ?',
        (session, order_id),
    ).fetchone()
    return json.loads(row['doc']) if row is not None else None


def store_decision(connection, doc):
    with transaction(connection):
        existing = read_decision(connection, doc['session'], doc['order_id'])
        if existing is not None:
            return existing
        evidence = encode(doc['evidence']) if doc.get('evidence') is not None else None
        connection.execute('''
            INSERT INTO ao_decisions(session, order_id, relation, evidence, doc)
            VALUES (?, ?, ?, ?, ?)
        ''', (doc['session'], doc['order_id'], doc['relation'], evidence, encode(doc)))
        return doc
