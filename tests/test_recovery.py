import json
import time

from sunday_prep.lib import recovery


def _write(folder, saved_at, items=3, running=True):
    folder.mkdir(parents=True, exist_ok=True)
    if running:
        (folder / 'running').write_text('1')
    (folder / 'service.osz').write_bytes(b'zip')
    (folder / 'state.json').write_text(json.dumps({'saved_at': saved_at, 'items': items, 'live_index': 2,
                                                   'live_slide': 1, 'live_title': 'Way Maker'}))


def test_offer_after_a_crash(tmp_path):
    _write(tmp_path, time.time() - 60)
    offer = recovery.read_offer(base=tmp_path)
    assert offer['live_title'] == 'Way Maker' and offer['live_index'] == 2 and offer['live_slide'] == 1


def test_no_offer_after_a_normal_close(tmp_path):
    _write(tmp_path, time.time() - 60, running=False)
    assert recovery.read_offer(base=tmp_path) is None


def test_no_offer_for_an_old_copy_or_an_empty_service(tmp_path):
    _write(tmp_path / 'old', time.time() - 8 * 3600)
    assert recovery.read_offer(base=tmp_path / 'old') is None
    _write(tmp_path / 'empty', time.time() - 60, items=0)
    assert recovery.read_offer(base=tmp_path / 'empty') is None


def test_no_offer_when_the_state_is_broken(tmp_path):
    _write(tmp_path, time.time())
    (tmp_path / 'state.json').write_text('not json')
    assert recovery.read_offer(base=tmp_path) is None
