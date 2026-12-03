import json

from lines.samples import parse_samples
from lines.session import read_session
from radio_runtime import Problem, encode, identifier, transaction


def read_soundchecks(connection, session):
    rows = connection.execute('SELECT line, samples FROM soundchecks WHERE session = ?', (session,))
    return {row['line']: json.loads(row['samples']) for row in rows}


def record_soundcheck(connection, session, line, samples):
    identifier(session, 'session')
    identifier(line, 'line')
    samples = list(parse_samples(samples))
    with transaction(connection):
        current = read_session(connection, session)
        if current is None or line not in current.lines.values():
            raise Problem(404, 'unknown_line', 'Line is not patched in this session')
        if current.sources is not None:
            raise Problem(409, 'already_open', 'An open session has fixed soundchecks')
        prior = connection.execute(
            'SELECT samples FROM soundchecks WHERE session = ? AND line = ?', (session, line)
        ).fetchone()
        if prior is None:
            connection.execute(
                'INSERT INTO soundchecks(session, line, samples) VALUES (?, ?, ?)',
                (session, line, encode(samples)),
            )
        elif json.loads(prior['samples']) != samples:
            raise Problem(409, 'soundcheck_conflict', 'This line already has a fixed soundcheck')
    return {'session': session, 'line': line, 'samples': samples}
