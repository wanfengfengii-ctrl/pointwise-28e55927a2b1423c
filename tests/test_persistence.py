import unittest

from tests.support import live_radio, ok


class PersistenceTests(unittest.TestCase):
    def test_both_stores_reopen_from_original_state(self):
        with live_radio() as radio:
            opened = radio.open_show()
            sealed = radio.finish_beat(1, [-1, 2], [1, 0], [0, 3])
            received = ok(radio.receive(sealed))
            ok(radio.site('/partition', state='open'))
            played = ok(radio.site('/play', beat=1, request_id='before'))
            self.assertEqual((played['partition'], played['sound'], played['sequence']), ('open', [0, 3], 1))
            report = ok(radio.site('/close', first=1, last=1, report_id='shift'))
            radio.stop_bridge()
            radio.reopen_site()
            self.assertEqual(ok(radio.site('/report', 'GET', report_id='shift')), report)
            self.assertEqual(ok(radio.site('/close', first=1, last=1, report_id='shift')), report)
            unavailable, error = radio.site('/close', first=1, last=1, report_id='fresh')
            self.assertEqual((unavailable, error['error']), (503, 'bridge_unavailable'))
            self.assertEqual(radio.site('/report', 'GET', report_id='fresh')[0], 404)
            self.assertEqual(ok(radio.receive(sealed)), received)
            self.assertEqual(ok(radio.site('/receipt', 'GET', request_id='before')), played)
            subsequent = ok(radio.site('/play', beat=1, request_id='after'))
            self.assertEqual((subsequent['partition'], subsequent['sound'], subsequent['sequence']),
                             ('open', [0, 3], 2))
            radio.start_bridge()
            self.assertEqual(ok(radio.bridge('/open')), opened)
            self.assertEqual(ok(radio.bridge('/seal', beat=1)), sealed)
            current = ok(radio.site('/close', first=1, last=1, report_id='fresh'))
            self.assertEqual(current['program'][0]['sound'], [0, 5])
            self.assertEqual(current['plays'], [played, subsequent])
