import json


def read_report(connection, session, report_id):
    row = connection.execute(
        'SELECT snapshot FROM reports WHERE session = ? AND report_id = ?', (session, report_id)
    ).fetchone()
    return json.loads(row['snapshot']) if row is not None else None
