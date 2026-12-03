import json
import unittest
from pathlib import Path

from tests.support import live_radio, ok


SAMPLE = Path(__file__).resolve().parents[1] / 'examples' / 'shift.json'


def run_workflow():
    with SAMPLE.open(encoding='utf-8') as source:
        plan = json.load(source)
    with live_radio(plan['session']) as radio:
        for role, line in plan['lines'].items():
            ok(radio.bridge('/patch', role=role, line=line))
        for role in ('remote', 'b', 'a'):
            ok(radio.bridge('/soundcheck', line=plan['lines'][role], samples=plan['soundchecks'][role]))
        opened = ok(radio.bridge('/open'))
        programs = []
        beats = []
        for sample in plan['beats']:
            beat = sample['beat']
            sealed = radio.finish_beat(beat, sample['a'], sample['b'], sample['remote'], lines=plan['lines'])
            programs.append(ok(radio.bridge('/program', 'GET', beat=beat)))
            ok(radio.receive(sealed))
            beats.append(beat)
        radio.stop_bridge()
        sounds = {}
        receipts = []
        for partition in plan['partitions']:
            ok(radio.site('/partition', state=partition))
            plays = [ok(radio.site('/play', beat=beat, request_id=f'{partition}-{beat}')) for beat in beats]
            receipts.extend(plays)
            sounds[partition] = [play['sound'] for play in plays]
        radio.start_bridge()
        report = ok(radio.site('/close', first=beats[0], last=beats[-1], report_id='shift'))
        saved = ok(radio.site('/report', 'GET', report_id='shift'))
        reclaimed = ok(radio.site('/receipt', 'GET', request_id='closed-1'))

    expected = {'program': [[12], [12]], 'closed': [[8], [8]], 'open': [[4], [5]]}
    actual = {'program': [program['sound'] for program in programs], **sounds}
    downstream_expected = {
        'program': [[1, [12]], [2, [12]]],
        'plays': [[1, 1, 'closed', [8]], [2, 2, 'closed', [8]],
                  [3, 1, 'open', [4]], [4, 2, 'open', [5]]],
        'unplayed': [],
    }
    downstream_actual = {
        'program': [[row['beat'], row['sound']] for row in report['program']],
        'plays': [[row['sequence'], row['beat'], row['partition'], row['sound']] for row in report['plays']],
        'unplayed': report['unplayed'],
    }
    if opened['sources'] != plan['lines'] or actual != expected:
        raise AssertionError(f'Shift audio mismatch: {actual!r}')
    if downstream_actual != downstream_expected:
        raise AssertionError(f'Shift review mismatch: {downstream_actual!r}')
    if report != saved or report['program'] != programs or report['plays'] != receipts or reclaimed != receipts[0]:
        raise AssertionError('Stored shift or play provenance differs from the original facts')
    return {
        'case_id': 'v6.same_total_open', 'input': plan,
        'expected': expected, 'actual': actual,
        'downstream_expected': downstream_expected, 'downstream_actual': downstream_actual,
        'code_paths': ['lines/opening.py', 'bridge/seal.py', 'bridge/program_mix.py',
                       'receiving/accept.py', 'monitor/play.py', 'monitor/selection.py', 'review/close.py'],
        'oracle': '手算 4+4+4 和 4+3+5 均为 12。闭隔断只取乙与远端，分别是 4+4 和 3+5。开隔断只取远端 4 和 5。实播按先闭后开、各自按拍 1、2 排为序 1 至 4。',
    }


class WorkflowTests(unittest.TestCase):
    def test_shift_sample(self):
        result = run_workflow()
        self.assertEqual(result['actual'], result['expected'])
        self.assertEqual(result['downstream_actual'], result['downstream_expected'])


if __name__ == '__main__':
    print('POINTWISE_SCENARIO ' + json.dumps(run_workflow(), ensure_ascii=False, sort_keys=True))
