from monitor.receipts import list_receipts


def build_monitor_index(connection, session, first, last):
    receipts = list_receipts(connection, session, first, last)
    played_beats = {receipt.beat for receipt in receipts}
    unplayed = [beat for beat in range(first, last + 1) if beat not in played_beats]
    return [receipt.to_document() for receipt in receipts], unplayed
