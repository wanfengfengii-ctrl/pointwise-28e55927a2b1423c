from airorder.ledger import record_home_play
from monitor.partition import read_partition
from monitor.receipts import PlayReceipt, next_play_sequence, read_receipt, store_receipt
from monitor.selection import select_monitor_sound
from receiving.readback import read_received_beat
from radio_runtime import Problem, beat_number, identifier, transaction


def play_beat(connection, session, beat, request_id, air=None):
    identifier(session, 'session')
    beat_number(beat)
    identifier(request_id, 'request_id')
    with transaction(connection):
        prior = read_receipt(connection, session, request_id)
        if prior is not None:
            if prior.beat != beat:
                raise Problem(409, 'play_conflict', 'The play request is bound to a different beat')
            return prior.to_document()
        envelope = read_received_beat(connection, session, beat)
        if envelope is None:
            raise Problem(202, 'pending_copy', 'This beat has not been received at the field station')
        partition = read_partition(connection, session)
        sound = select_monitor_sound(envelope, partition)
        if sound is None:
            raise Problem(202, 'pending_copy', 'The copy lacks sound for this partition')
        receipt = PlayReceipt(
            session=session, request_id=request_id, beat=beat, seal_id=envelope.seal_id,
            partition=partition, sound=sound, sequence=next_play_sequence(connection, session),
        )
        store_receipt(connection, receipt)
        if air is not None:
            record_home_play(connection, air, receipt)
        return receipt.to_document()
