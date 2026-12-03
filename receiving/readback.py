from receiving.copies import find_copy, has_received_session
from receiving.envelope import parse_envelope


def read_received_beat(connection, session, beat):
    prior = find_copy(connection, session, beat)
    if prior is None:
        return None
    return parse_envelope(prior.document, session, beat)


def is_known_session(connection, session):
    return has_received_session(connection, session)
