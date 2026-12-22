"""Bible slides as the operator edits them, the song editor's checks, and the main thread's queue (no OpenLP needed)."""
import json
import threading
import time

import pytest

from sunday_prep.lib import bible_look as look
from sunday_prep.lib import live_api, song_edit


def block(text, lang='en', **given):
    return look.block_text({'lang': lang, 'text': text}, look.clean_look(given))


def test_formats_lines_and_marks():
    assert block('[[16]] For [b]God[/b]\nso  loved') == '{alen}{aln}16{/aln} For {albd}God{/albd}{br}so loved {/alen}'
    assert block('[u]a[/u] [i]b[/i] [hl]c[/hl]') == '{alen}{alul}a{/alul} {alit}b{/alit} {alhl}c{/alhl} {/alen}'
    assert block('[[4:1]] x', 'km') == '{alkm}{aln}\u17e4:\u17e1{/aln} x {/alkm}'


def test_formats_are_always_closed():
    for text in ('[b]open', 'shut[/b]', '[b][i]crossed[/b][/i]', '[b][b]twice[/b]'):
        made = block(text)
        for tag in ('albd', 'alit'):
            assert made.count('{%s}' % tag) == made.count('{/%s}' % tag)


def test_typed_tags_are_only_words():
    assert '<script' not in block('<script>{st}x{/st}') and '{st}' not in block('{st}x{/st}')


def test_reference_above_the_words():
    slide = {'blocks': [{'lang': 'en', 'text': 'x'}]}
    above = look.slide_text(slide, 'stacked', 'John 1:1', look.clean_look({'ref_place': 'above'}))
    below = look.slide_text(slide, 'stacked', 'John 1:1', look.clean_look({}))
    assert above.index('{alref}') < above.index('{alen}') and below.index('{alref}') > below.index('{alen}')


def test_new_look_fields_are_checked():
    made = look.clean_look({'ref_place': 'left', 'ref_scale': 900, 'highlight_color': 'x', 'verse_lines': 1})
    assert made['ref_place'] == 'below' and made['ref_scale'] == 100 and made['verse_lines'] is True
    assert made['highlight_color'].startswith('#')


def test_notes_keep_their_marks():
    """The operator's notes, and what ALLive keeps in the same field, don't get in each other's way."""
    notes = live_api.notes_with_section('Ask Sam', 'Worship', '10:00', 'Dara')
    notes = live_api.notes_with_mark(notes, 'name', 'Opening song')
    notes = live_api.notes_with_mark(notes, 'minutes', '5 min')
    changed = live_api.notes_with_user(notes, 'Ask Lee instead')
    assert live_api.section_of(changed)['title'] == 'Worship'
    assert 'Ask Lee instead' in changed and 'Ask Sam' not in changed and 'Opening song' in changed
    gone = live_api.notes_with_mark(live_api.notes_without_section(changed), 'minutes', '')
    assert live_api.section_of(gone) is None and '5 min' not in gone and 'Opening song' in gone


def test_forced_break_gets_a_line_of_its_own():
    sections, _ = song_edit.check_sections({'sections': [{'tag': 'v1', 'text': 'a [--}{--] b\n[--}{--]'}], 'order': ''})
    assert sections == [('v1', 'a\n[--}{--]\nb')]


def test_pasted_lyrics_become_sections():
    made = song_edit.split_text('Verse 1\nOne line\n\nChorus\nSing it\n\nVerse 2\nTwo line\n\nChorus')
    assert [s['tag'] for s in made['sections']] == ['v1', 'c1', 'v2']
    assert made['order'] == 'v1 c1 v2 c1'
    with pytest.raises(ValueError):
        song_edit.split_text('  ')


def test_earlier_versions(tmp_path, monkeypatch):
    monkeypatch.setattr(song_edit, '_store_path', lambda: tmp_path / 'x' / 'versions.json')
    assert song_edit.versions(4) == []
    song_edit._keep_version(4, {'title': 'One'})
    song_edit._keep_version(4, {'title': 'One'})  # nothing new
    song_edit._keep_version(4, {'title': 'Two'})
    assert [v['title'] for v in song_edit.versions(4)] == ['Two', 'One']
    for n in range(song_edit.KEEP_VERSIONS + 5):
        song_edit._keep_version(4, {'title': str(n)})
    assert len(song_edit.versions(4)) == song_edit.KEEP_VERSIONS
    (tmp_path / 'x' / 'versions.json').write_text('{broken')
    assert song_edit.versions(4) == [] and song_edit.deleted_songs() == []
    song_edit._keep_version(4, {'title': 'Again'})
    assert json.loads((tmp_path / 'x' / 'versions.json').read_text(encoding='utf-8'))['versions']['4']


def test_jobs_wait_while_slides_are_drawn():
    main_thread = pytest.importorskip('sunday_prep.lib.main_thread')
    app = main_thread.QtCore.QCoreApplication.instance() or main_thread.QtCore.QCoreApplication([])
    jobs, order, state = main_thread.Jobs(), [], main_thread._state
    state.update(drawing=1, drawing_since=time.monotonic())
    try:
        jobs.add(lambda: order.append('a'))
        jobs.add(lambda: 1 / 0)  # one that fails doesn't stop the rest
        jobs.add(lambda: order.append('b'))
        app.processEvents()
        assert order == []
    finally:
        state['drawing'] = 0
    answers = []

    def ask():
        answers.append(jobs.answer(lambda: main_thread.on_main_thread()))
        try:
            jobs.answer(lambda: int('x'))
        except ValueError:
            answers.append('error passed on')
    asking = threading.Thread(target=ask)
    asking.start()
    until = time.monotonic() + 5
    while (asking.is_alive() or len(order) < 2) and time.monotonic() < until:
        app.processEvents()
        time.sleep(.002)
    asking.join(1)
    assert order == ['a', 'b'] and answers == [True, 'error passed on']
