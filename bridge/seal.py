import json

from airorder.ledger import record_home_program
from bridge.coverage import check_coverage
from bridge.program_mix import mix_program, read_program, store_program
from radio_runtime import Problem, beat_number, encode, identifier, opening_identity, seal_identity, transaction


def initialize_seals(connection):
    connection.executescript('''
        CREATE TABLE IF NOT EXISTS sealed_beats (
            session TEXT NOT NULL,
            beat INTEGER NOT NULL,
            envelope TEXT NOT NULL,
            PRIMARY KEY (session, beat),
            FOREIGN KEY (session, beat) REFERENCES program_beats(session, beat)
        );
    ''')


def read_seal(connection, session, beat):
    row = connection.execute(
        'SELECT envelope FROM sealed_beats WHERE session = ? AND beat = ?', (session, beat)
    ).fetchone()
    if row is None:
        return None
    return {'program': read_program(connection, session, beat), 'envelope': json.loads(row['envelope'])}


def seal_beat(connection, session, beat, air=None):
    identifier(session, 'session')
    beat_number(beat)
    with transaction(connection):
        prior = read_seal(connection, session, beat)
        if prior is not None:
            return prior
        coverage = check_coverage(connection, session, beat)
        if coverage.missing_roles:
            raise Problem(202, 'pending_audio', 'Awaiting original audio or explicit silence',
                          roles=list(coverage.missing_roles))
        open_id = opening_identity(session, coverage.sources)
        origin = {
            'session': session, 'beat': beat, 'sources': coverage.sources,
            'open_id': open_id, 'seal_id': seal_identity(open_id, beat),
        }
        sound = mix_program(coverage.tracks.values())
        program = {**origin, 'sound': sound}
        envelope = {'version': 1, **origin, 'program': sound, 'tracks': coverage.tracks}
        store_program(connection, program)
        connection.execute(
            'INSERT INTO sealed_beats(session, beat, envelope) VALUES (?, ?, ?)',
            (session, beat, encode(envelope)),
        )
        if air is not None:
            record_home_program(connection, air, program)
        return {'program': program, 'envelope': envelope}
