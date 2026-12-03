from lines.session import ensure_session, read_session
from radio_runtime import Problem, ROLES, identifier, transaction


def patch_line(connection, session, line, role):
    identifier(session, 'session')
    identifier(line, 'line')
    if role not in ROLES:
        raise Problem(400, 'invalid_role', 'Role must be a, b or remote')
    with transaction(connection):
        ensure_session(connection, session)
        current = read_session(connection, session)
        if current.sources is not None:
            raise Problem(409, 'already_open', 'An open session cannot be patched')
        if current.lines.get(role) != line:
            if role in current.lines or line in current.lines.values():
                raise Problem(409, 'patch_conflict', 'Role or line already has an assignment')
            connection.execute(
                'INSERT INTO patched_lines(session, role, line) VALUES (?, ?, ?)',
                (session, role, line),
            )
    return {'session': session, 'line': line, 'role': role}
