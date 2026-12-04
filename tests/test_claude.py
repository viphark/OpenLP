"""The Claude helpers, against a stand-in for the API (no network, no key)."""
import base64
from pathlib import Path

import pytest

from sunday_prep.lib import claude


class Reply:
    def __init__(self, status=200, data=None, headers=None):
        self.status_code, self._data, self.headers = status, data, headers or {}

    def json(self):
        if self._data is None:
            raise ValueError('not json')
        return self._data


def text_reply(text, stop='end_turn'):
    return Reply(200, {'content': [{'type': 'text', 'text': text}], 'stop_reason': stop})


class Session:
    def __init__(self, *replies):
        self.replies, self.calls = list(replies), []

    def post(self, url, json=None, headers=None, timeout=None):
        self.calls.append({'url': url, 'json': json, 'headers': headers})
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    monkeypatch.setattr(claude.time, 'sleep', lambda s: None)
    claude._recent.clear()


def test_calls_are_capped(monkeypatch):
    monkeypatch.setattr(claude.time, 'time', lambda: 1000.0)
    for _ in range(claude.LIMIT_CALLS):
        claude._count_call(now=1000.0)
    with pytest.raises(claude.ClaudeError, match='asked a lot'):
        claude.call('k', 's', 'q', session=Session(text_reply('x')))
    claude._count_call(now=1000.0 + claude.LIMIT_SECONDS + 1)  # the old ones age out


def test_no_key_is_explained():
    with pytest.raises(claude.ClaudeError, match='Claude API key'):
        claude.call('', 'sys', 'hi', session=Session())


def test_request_shape():
    session = Session(text_reply('Press BLANK.'))
    assert claude.call('k', 'sys', 'hi', session=session) == 'Press BLANK.'
    sent = session.calls[0]
    assert sent['headers']['x-api-key'] == 'k'
    assert sent['headers']['anthropic-version'] == claude.API_VERSION
    body = sent['json']
    assert body['model'] == 'claude-opus-5-5'
    assert body['fallbacks'] == 'default'
    assert body['output_config'] == {'effort': 'low'}
    assert 'thinking' not in body


def test_retries_busy_then_succeeds():
    session = Session(Reply(529, {}), Reply(500, {}), text_reply('ok'))
    assert claude.call('k', 's', 'q', session=session) == 'ok'
    assert len(session.calls) == 3


def test_network_failure_after_three_tries():
    session = Session(OSError('down'), OSError('down'), OSError('down'))
    with pytest.raises(claude.ClaudeError, match='internet'):
        claude.call('k', 's', 'q', session=session)


@pytest.mark.parametrize('status, words', [(401, 'key isn'), (429, 'busy'), (503, 'problems'),
                                           (400, 'bad thing')])
def test_errors_in_plain_words(status, words):
    replies = [Reply(status, {'error': {'message': 'bad thing'}})] * 3
    with pytest.raises(claude.ClaudeError, match=words):
        claude.call('k', 's', 'q', session=Session(*replies))


def test_refusal_and_too_long():
    with pytest.raises(claude.ClaudeError, match='declined'):
        claude.call('k', 's', 'q', session=Session(text_reply('', 'refusal')))
    with pytest.raises(claude.ClaudeError, match='too long'):
        claude.call('k', 's', 'q', session=Session(text_reply('x', 'max_tokens')))


def test_setlist_keeps_only_library_ids(monkeypatch):
    answer = {'songs': [{'line': 'way maker', 'id': 7, 'note': ''}, {'line': 'Oceans', 'id': None, 'note': ''},
                        {'line': 'invented', 'id': 999, 'note': 'guess'}]}
    seen = {}

    def fake_call(key, system, content, effort='low', schema=None, **kw):
        seen.update(content=content, schema=schema)
        return answer
    monkeypatch.setattr(claude, 'call', fake_call)
    songs = claude.match_setlist('k', 'way maker\nOceans', [(7, 'Way Maker', ''), (8, 'Goodness', 'Goodness of God')])
    assert [(s['id'], s['title']) for s in songs] == [(7, 'Way Maker'), (None, None), (None, None)]
    assert seen['schema'] is claude.SETLIST_SCHEMA
    assert '8: Goodness (also: Goodness of God)' in seen['content']


def test_setlist_needs_text_and_library():
    with pytest.raises(claude.ClaudeError):
        claude.match_setlist('k', ' ', [(1, 'a', '')])
    with pytest.raises(claude.ClaudeError):
        claude.match_setlist('k', 'a', [])


def test_decode_image():
    png = base64.b64encode(b'\x89PNG fake').decode()
    assert claude.decode_image('data:image/png;base64,' + png) == ('image/png', png)
    for bad in ('', 'data:text/plain;base64,aGk=', 'data:image/png;base64,***'):
        with pytest.raises(claude.ClaudeError):
            claude.decode_image(bad)
    big = base64.b64encode(b'x' * (claude.MAX_IMAGE_BYTES + 1)).decode()
    with pytest.raises(claude.ClaudeError, match='too big'):
        claude.decode_image('data:image/jpeg;base64,' + big)


def test_photo_sends_image_block(monkeypatch):
    seen = {}
    monkeypatch.setattr(claude, 'call', lambda key, system, content, effort='low', **kw: seen.update(
        content=content, effort=effort) or 'Song')
    claude.photo_to_lyrics('k', 'data:image/jpeg;base64,' + base64.b64encode(b'jpg').decode())
    assert seen['content'][0]['type'] == 'image' and seen['content'][0]['source']['media_type'] == 'image/jpeg'
    assert seen['effort'] == 'medium'


def test_headings():
    assert claude.heading('v1') == 'Verse 1'
    assert claude.heading('c') == 'Chorus 1'
    assert claude.heading('p2') == 'Pre-Chorus 2'
    assert claude.heading('x3') == 'Verse 3'


def test_ask_uses_the_cheat_sheet(monkeypatch):
    seen = {}
    monkeypatch.setattr(claude, 'call', lambda key, system, content, **kw: seen.update(content=content) or 'ok')
    claude.ask('k', 'How do I blank?', '1. Welcome loop')
    assert '<cheat_sheet>' in seen['content'] and 'Welcome loop' in seen['content']
    assert len(seen['content']) > 2000  # the sheet itself made it in


def test_help_copy_matches_the_docs():
    docs = Path(__file__).resolve().parent.parent / 'docs' / 'OPERATOR-cheat-sheet.md'
    assert claude.HELP_FILE.read_text(encoding='utf-8') == docs.read_text(encoding='utf-8'), \
        'copy docs/OPERATOR-cheat-sheet.md to sunday_prep/help/'
