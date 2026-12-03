import unittest
from http.client import RemoteDisconnected

from tests.support import live_radio, ok


class ReviewTests(unittest.TestCase):
    def setUp(self):
        self.radio = self.enterContext(live_radio())
        self.radio.open_show()

    def test_lost_play_response(self):
        first = self.radio.finish_beat(1, [4], [4], [4])
        second = self.radio.finish_beat(2, [4], [3], [5])
        ok(self.radio.receive(first))
        ok(self.radio.receive(second))
        self.radio.stop_bridge()
        ok(self.radio.site('/partition', state='closed'))
        self.radio.drop_id = 'r0'
        with self.assertRaises(RemoteDisconnected):
            self.radio.site('/play', beat=1, request_id='r0')
        self.assertTrue(self.radio.dropped.wait(1))
        ok(self.radio.site('/partition', state='open'))
        self.radio.reopen_site()
        expected = {
            'session': self.radio.session, 'beat': 1, 'request_id': 'r0',
            'seal_id': first['program']['seal_id'], 'partition': 'closed', 'sound': [8], 'sequence': 1,
        }
        self.assertEqual(ok(self.radio.site('/play', beat=1, request_id='r0')), expected)
        self.assertEqual(ok(self.radio.site('/receipt', 'GET', request_id='r0')), expected)
        status, conflict = self.radio.site('/play', beat=2, request_id='r0')
        self.assertEqual((status, conflict['error']), (409, 'play_conflict'))
        later = ok(self.radio.site('/play', beat=1, request_id='r1'))
        other = ok(self.radio.site('/play', beat=2, request_id='r2'))
        self.assertEqual((later['partition'], later['sound'], later['sequence']), ('open', [4], 2))
        self.assertEqual((other['partition'], other['sound'], other['sequence']), ('open', [5], 3))
        self.radio.start_bridge()
        report = ok(self.radio.site('/close', first=1, last=2, report_id='handoff'))
        self.assertEqual([item['sound'] for item in report['program']], [[12], [12]])
        self.assertEqual(report['plays'], [expected, later, other])
        self.assertEqual(report['unplayed'], [])

    def test_play_order(self):
        for beat in (2, 1, 3):
            ok(self.radio.receive(self.radio.finish_beat(beat, [beat], [0], [beat])))
        played = [ok(self.radio.site('/play', beat=beat, request_id=f'order-{index}'))
                  for index, beat in enumerate((3, 1, 3), 1)]
        self.assertEqual(ok(self.radio.site('/play', beat=3, request_id='order-1')), played[0])
        report = ok(self.radio.site('/close', first=1, last=3, report_id='chronology'))
        self.assertEqual([program['beat'] for program in report['program']], [1, 2, 3])
        self.assertEqual([play['beat'] for play in report['plays']], [3, 1, 3])
        self.assertEqual([play['sequence'] for play in report['plays']], [1, 2, 3])
        self.assertEqual(report['plays'], played)
        self.assertEqual(report['unplayed'], [2])

    def test_silence_and_unplayed(self):
        ok(self.radio.receive(self.radio.finish_beat(1, [0, 0], [0, 0], [0, 0])))
        ok(self.radio.receive(self.radio.finish_beat(2, [4], [3], [5])))
        silent = ok(self.radio.site('/play', beat=1, request_id='quiet'))
        self.assertEqual((silent['sound'], silent['sequence']), ([0, 0], 1))
        sealed = ok(self.radio.site('/close', first=1, last=2, report_id='closing'))
        self.assertEqual(sealed['plays'], [silent])
        self.assertEqual(sealed['unplayed'], [2])
        still_live = ok(self.radio.site('/play', beat=2, request_id='later'))
        self.assertEqual(still_live['sequence'], 2)
        self.radio.reopen_site()
        self.assertEqual(ok(self.radio.site('/report', 'GET', report_id='closing')), sealed)
        self.assertEqual(ok(self.radio.site('/close', first=1, last=2, report_id='closing')), sealed)
        self.assertEqual(self.radio.site('/close', first=1, last=1, report_id='closing')[0], 409)
        updated = ok(self.radio.site('/close', first=1, last=2, report_id='later-report'))
        self.assertEqual(updated['plays'], [silent, still_live])
        self.assertEqual(updated['unplayed'], [])
        self.assertEqual(ok(self.radio.site('/play', beat=1, request_id='after-report-read'))['sequence'], 3)

    def test_missing_program(self):
        ok(self.radio.receive(self.radio.finish_beat(1, [1], [2], [3])))
        status, error = self.radio.site('/close', first=1, last=2, report_id='range')
        self.assertEqual((status, error['error']), (404, 'missing_program'))
        self.assertEqual(self.radio.site('/report', 'GET', report_id='range')[0], 404)
        self.assertEqual(self.radio.site('/close', first=2, last=1, report_id='range')[0], 400)
        self.assertEqual(self.radio.site('/report', 'GET', report_id='range')[0], 404)
        self.radio.finish_beat(2, [1], [2], [3])
        report = ok(self.radio.site('/close', first=1, last=2, report_id='range'))
        self.assertEqual([p['sound'] for p in report['program']], [[6], [6]])
        self.assertEqual(report['plays'], [])
        self.assertEqual(report['unplayed'], [1, 2])
