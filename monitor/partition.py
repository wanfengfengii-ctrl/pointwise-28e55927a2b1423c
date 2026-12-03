from receiving.readback import is_known_session
from radio_runtime import Problem, identifier, transaction


def initialize_partitions(connection):
    connection.executescript('''
        CREATE TABLE IF NOT EXISTS partitions (
            session TEXT PRIMARY KEY REFERENCES received_sessions(session),
            state TEXT NOT NULL CHECK (state IN ('open', 'closed'))
        );
    ''')


def set_partition(connection, session, state):
    identifier(session, 'session')
    if state not in ('open', 'closed'):
        raise Problem(400, 'invalid_partition', 'Partition must be open or closed')
    with transaction(connection):
        if not is_known_session(connection, session):
            raise Problem(404, 'unknown_session', 'No beat has identified this session at the field station')
        connection.execute('''
            INSERT INTO partitions(session, state) VALUES (?, ?)
            ON CONFLICT(session) DO UPDATE SET state = excluded.state
        ''', (session, state))
    return {'session': session, 'state': state}


def read_partition(connection, session):
    row = connection.execute('SELECT state FROM partitions WHERE session = ?', (session,)).fetchone()
    return row['state'] if row is not None else 'closed'
