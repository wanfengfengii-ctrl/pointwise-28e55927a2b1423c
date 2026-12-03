from receiving.copies import compare_copy, find_copy, received_opening, store_copy
from receiving.envelope import parse_envelope
from radio_runtime import Problem, transaction


def accept_beat(connection, session, beat, envelope):
    frozen = parse_envelope(envelope, session, beat)
    with transaction(connection):
        opening = received_opening(connection, session)
        if opening is not None and opening != frozen.open_id:
            raise Problem(409, 'opening_conflict', 'The field station already knows a different opening')
        prior = find_copy(connection, session, beat)
        if prior is not None:
            if not compare_copy(prior, frozen):
                raise Problem(409, 'copy_conflict', 'A different frozen copy is already on record')
            return prior.receipt
        return store_copy(connection, frozen)
