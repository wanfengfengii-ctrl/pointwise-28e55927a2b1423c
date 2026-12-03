from review.monitor_index import build_monitor_index
from review.program_index import build_program_index
from review.readback import read_report
from radio_runtime import Problem, beat_range, encode, identifier, transaction


def initialize_reports(connection):
    connection.executescript('''
        CREATE TABLE IF NOT EXISTS reports (
            session TEXT NOT NULL,
            report_id TEXT NOT NULL,
            snapshot TEXT NOT NULL,
            PRIMARY KEY (session, report_id)
        );
    ''')


def _prior_report(connection, session, report_id, first, last):
    prior = read_report(connection, session, report_id)
    if prior is not None and (prior['first'], prior['last']) != (first, last):
        raise Problem(409, 'report_conflict', 'The report number is bound to a different range')
    return prior


def close_session(connection, bridge_url, session, first, last, report_id):
    identifier(session, 'session')
    identifier(report_id, 'report_id')
    beat_range(first, last)
    prior = _prior_report(connection, session, report_id, first, last)
    if prior is not None:
        return prior
    program = build_program_index(bridge_url, session, first, last)
    with transaction(connection):
        prior = _prior_report(connection, session, report_id, first, last)
        if prior is not None:
            return prior
        plays, unplayed = build_monitor_index(connection, session, first, last)
        report = {
            'session': session, 'report_id': report_id, 'first': first, 'last': last,
            'program': program, 'plays': plays, 'unplayed': unplayed,
        }
        connection.execute(
            'INSERT INTO reports(session, report_id, snapshot) VALUES (?, ?, ?)',
            (session, report_id, encode(report)),
        )
        return report
