import json

from lines.samples import parse_samples
from lines.session import read_open_sources
from radio_runtime import Problem, beat_number, encode, identifier, transaction


def initialize_intake(connection):
    connection.executescript('''
        CREATE TABLE IF NOT EXISTS beat_inputs (
            session TEXT NOT NULL,
            beat INTEGER NOT NULL,
            source TEXT NOT NULL,
            samples TEXT NOT NULL,
            PRIMARY KEY (session, beat, source),
            FOREIGN KEY (session, source) REFERENCES patched_lines(session, line)
        );
    ''')


def read_beat_inputs(connection, session, beat):
    rows = connection.execute(
        'SELECT source, samples FROM beat_inputs WHERE session = ? AND beat = ?', (session, beat)
    )
    return {row['source']: json.loads(row['samples']) for row in rows}


def accept_audio(connection, session, beat, source, samples):
    identifier(session, 'session')
    beat_number(beat)
    identifier(source, 'source')
    with transaction(connection):
        sources = read_open_sources(connection, session)
        roles_by_source = {line: role for role, line in sources.items()}
        if source not in roles_by_source:
            raise Problem(400, 'unknown_source', 'Source is outside the frozen opening')
        sealed = connection.execute(
            'SELECT 1 FROM sealed_beats WHERE session = ? AND beat = ?', (session, beat)
        ).fetchone()
        if sealed is not None:
            raise Problem(409, 'already_sealed', 'The beat is already sealed')
        inputs = read_beat_inputs(connection, session, beat)
        length = len(next(iter(inputs.values()))) if inputs else None
        samples = list(parse_samples(samples, length))
        if source in inputs:
            if inputs[source] != samples:
                raise Problem(409, 'audio_conflict', 'This source already has a different contribution')
        else:
            connection.execute(
                'INSERT INTO beat_inputs(session, beat, source, samples) VALUES (?, ?, ?, ?)',
                (session, beat, source, encode(samples)),
            )
    return {'session': session, 'beat': beat, 'source': source, 'role': roles_by_source[source], 'samples': samples}
