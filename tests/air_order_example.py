import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from threading import Event
from unittest.mock import patch

from receiving.http_service import ReceivingHttpHandler
from tests.support import LINES, live_radio, ok


SESSION = "shift"
PLAY = {"beat": 1, "request_id": "listen"}
CUE = {"beat": 2}


def prepare(radio):
    radio.open_show()
    ok(radio.receive(radio.finish_beat(1, [4], [3], [5])))
    ok(radio.site("/partition", state="open"))
    for role, samples in (("a", [4]), ("b", [4]), ("remote", [4])):
        ok(radio.bridge("/audio", beat=2, source=LINES[role], samples=samples))


@contextmanager
def hold_play_reply():
    reached = Event()
    release = Event()
    send = ReceivingHttpHandler.send_json

    def send_after_gate(handler, status, body):
        if (handler.path == "/play" and status == 200 and body.get("request_id") == PLAY["request_id"]):
            reached.set()
            if not release.wait(4):
                raise TimeoutError("Timed out waiting to deliver the play reply")
        return send(handler, status, body)

    with patch.object(ReceivingHttpHandler, "send_json", send_after_gate):
        try:
            yield reached, release
        finally:
            release.set()


def inverted_replies(radio):
    with ThreadPoolExecutor(max_workers=1) as pool:
        with hold_play_reply() as (reached, release):
            reply = pool.submit(radio.site, "/play", **PLAY)
            if not reached.wait(3):
                raise AssertionError("Play never reached its successful reply")
            play = ok(radio.site("/receipt", "GET", request_id=PLAY["request_id"]))
            if radio.bridge("/program", "GET", **CUE)[0] != 404:
                raise AssertionError("The cue was already public at the play boundary")
            seal = ok(radio.bridge("/seal", **CUE))
            if reply.done():
                raise AssertionError("The play reply arrived before the seal reply")
            release.set()
            if ok(reply.result()) != play:
                raise AssertionError("The released play reply changed")
    return play, seal


def separated_actions(radio, play_first):
    if play_first:
        radio.stop_bridge()
        play = ok(radio.site("/play", **PLAY))
        radio.stop_site()
        radio.start_bridge()
        seal = ok(radio.bridge("/seal", **CUE))
        radio.start_site()
    else:
        radio.stop_site()
        seal = ok(radio.bridge("/seal", **CUE))
        radio.stop_bridge()
        radio.start_site()
        play = ok(radio.site("/play", **PLAY))
        radio.start_bridge()
    if ok(radio.site("/play", **PLAY)) != play or ok(radio.bridge("/seal", **CUE)) != seal:
        raise AssertionError("An original receipt changed after the two stores were reopened")
    return play, seal


def run():
    with live_radio(SESSION) as radio:
        prepare(radio)
        play, seal = inverted_replies(radio)
    for play_first in (True, False):
        with live_radio(SESSION) as radio:
            prepare(radio)
            pair = separated_actions(radio, play_first)
            if pair != (play, seal):
                raise AssertionError("V1 facts differ across the example timelines")
    if (play["sound"], play["sequence"], seal["program"]["sound"]) != ([5], 1, [12]):
        raise AssertionError("Original on-air audio or play sequence changed")
    return {
        "case_id": "air-order.v1-witness",
        "submit_order": ["play", "seal"],
        "reply_order": ["seal", "play"],
        "separated_histories_with_same_originals": [["play", "seal"], ["seal", "play"]],
        "play": play,
        "program": seal["program"],
    }


if __name__ == "__main__":
    print("POINTWISE_SCENARIO " + json.dumps(run(), ensure_ascii=False, sort_keys=True))
