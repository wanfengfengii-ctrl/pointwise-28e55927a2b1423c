from lines.session import read_session, save_open_snapshot
from lines.soundcheck import read_soundchecks
from radio_runtime import Problem, ROLES, identifier, opening_identity, transaction


def open_session(connection, session):
    identifier(session, 'session')
    with transaction(connection):
        current = read_session(connection, session)
        if current is not None and current.sources is not None:
            return {
                'session': session,
                'sources': current.sources,
                'open_id': opening_identity(session, current.sources),
            }
        lines = current.lines if current is not None else {}
        checks = read_soundchecks(connection, session)
        missing = [role for role in ROLES if lines.get(role) not in checks]
        if missing:
            raise Problem(202, 'pending_open', 'Awaiting patched and soundchecked lines', roles=missing)
        return save_open_snapshot(connection, session, lines)
