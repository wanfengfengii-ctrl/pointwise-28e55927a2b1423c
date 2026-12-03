import json

from radio_runtime import Problem, beat_number, beat_range, encode, identifier


def initialize_program(connection):
    connection.executescript('''
        CREATE TABLE IF NOT EXISTS program_beats (
            session TEXT NOT NULL REFERENCES sessions(session),
            beat INTEGER NOT NULL,
            snapshot TEXT NOT NULL,
            PRIMARY KEY (session, beat)
        );
    ''')


def mix_program(tracks):
    return [sum(samples) for samples in zip(*tracks, strict=True)]


def store_program(connection, program):
    connection.execute(
        'INSERT INTO program_beats(session, beat, snapshot) VALUES (?, ?, ?)',
        (program['session'], program['beat'], encode(program)),
    )


def read_program(connection, session, beat):
    identifier(session, 'session')
    beat_number(beat)
    row = connection.execute(
        'SELECT snapshot FROM program_beats WHERE session = ? AND beat = ?', (session, beat)
    ).fetchone()
    if row is None:
        raise Problem(404, 'missing_program', 'No sealed program for this beat')
    return json.loads(row['snapshot'])


def read_program_range(connection, session, first, last):
    identifier(session, 'session')
    beat_range(first, last)
    rows = connection.execute('''
        SELECT snapshot FROM program_beats
        WHERE session = ? AND beat BETWEEN ? AND ? ORDER BY beat
    ''', (session, first, last)).fetchall()
    if len(rows) != last - first + 1:
        raise Problem(404, 'missing_program', 'The range contains unsealed program beats')
    return {'session': session, 'first': first, 'last': last,
            'beats': [json.loads(row['snapshot']) for row in rows]}
