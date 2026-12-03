import unittest

from tests.support import live_radio, ok


class MonitorTests(unittest.TestCase):
    def setUp(self):
        self.radio = self.enterContext(live_radio())
        self.radio.open_show()

    def test_ordinary_offline_play(self):
        sealed = self.radio.finish_beat(1, [4], [4], [4])
        ok(self.radio.receive(sealed))
        self.radio.stop_bridge()
        ok(self.radio.site('/partition', state='closed'))
        receipt = ok(self.radio.site('/play', beat=1, request_id='closed-room'))
        self.assertEqual(receipt, {
            'session': self.radio.session, 'beat': 1, 'request_id': 'closed-room',
            'partition': 'closed', 'sound': [8], 'sequence': 1, 'seal_id': sealed['program']['seal_id'],
        })

    def test_same_total_open(self):
        inputs = (([4], [4], [4]), ([4], [3], [5]))
        for beat, sources in enumerate(inputs, 1):
            sealed = self.radio.finish_beat(beat, *sources)
            self.assertEqual(ok(self.radio.bridge('/program', 'GET', beat=beat))['sound'], [12])
            ok(self.radio.receive(sealed))
        self.radio.stop_bridge()
        for partition, expected in (('closed', [[8], [8]]), ('open', [[4], [5]])):
            ok(self.radio.site('/partition', state=partition))
            actual = [ok(self.radio.site('/play', beat=beat, request_id=f'{partition}-{beat}'))
                      for beat in (1, 2)]
            self.assertEqual([receipt['sound'] for receipt in actual], expected)
            self.assertEqual([receipt['partition'] for receipt in actual], [partition, partition])

    def test_pending_then_receive(self):
        ok(self.radio.receive(self.radio.finish_beat(1, [2], [3], [4])))
        ok(self.radio.site('/partition', state='open'))
        sealed = self.radio.finish_beat(2, [4], [4], [0])
        self.radio.stop_bridge()
        status, pending = self.radio.site('/play', beat=2, request_id='waiting')
        self.assertEqual((status, pending['error']), (202, 'pending_copy'))
        self.assertEqual(self.radio.site('/receipt', 'GET', request_id='waiting')[0], 404)
        ok(self.radio.receive(sealed))
        played = ok(self.radio.site('/play', beat=2, request_id='waiting'))
        self.assertEqual((played['sound'], played['sequence']), ([0], 1))
        self.assertEqual(ok(self.radio.site('/play', beat=2, request_id='waiting')), played)
        self.assertEqual(ok(self.radio.site('/play', beat=1, request_id='another'))['sequence'], 2)
