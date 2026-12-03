import json
from dataclasses import dataclass

from radio_runtime import Problem, encode, opening_identity


@dataclass(frozen=True)
class Session:
    name: str
    lines: dict[str, str]
    sources: dict[str, str] | None


def initialize_sessions(connection):
    connection.executescript('''
        CREATE TABLE IF NOT EXISTS sessions (
            session TEXT PRIMARY KEY,
            open_sources TEXT
        );
        CREATE TABLE IF NOT EXISTS patched_lines (
            session TEXT NOT NULL REFERENCES sessions(session),
            role TEXT NOT NULL CHECK (role IN ('a', 'b', 'remote')),
            line TEXT NOT NULL,
            PRIMARY KEY (session, role),
            UNIQUE (session, line)
        );
        CREATE TABLE IF NOT EXISTS soundchecks (
            session TEXT NOT NULL,
            line TEXT NOT NULL,
            samples TEXT NOT NULL,
            PRIMARY KEY (session, line),
            FOREIGN KEY (session, line) REFERENCES patched_lines(session, line)
        );
    ''')


def ensure_session(connection, session):
    connection.execute('INSERT OR IGNORE INTO sessions(session) VALUES (?)', (session,))


def read_session(connection, session):
    row = connection.execute('SELECT open_sources FROM sessions WHERE session = ?', (session,)).fetchone()
    if row is None:
        return None
    lines = dict(connection.execute(
        'SELECT role, line FROM patched_lines WHERE session = ?', (session,)
    ))
    sources = json.loads(row['open_sources']) if row['open_sources'] is not None else None
    return Session(session, lines, sources)


def read_open_sources(connection, session):
    row = connection.execute('SELECT open_sources FROM sessions WHERE session = ?', (session,)).fetchone()
    if row is None or row['open_sources'] is None:
        raise Problem(409, 'not_open', 'The session has no frozen opening')
    return json.loads(row['open_sources'])


def save_open_snapshot(connection, session, sources):
    connection.execute('UPDATE sessions SET open_sources = ? WHERE session = ?', (encode(sources), session))
    return {'session': session, 'sources': sources, 'open_id': opening_identity(session, sources)}
