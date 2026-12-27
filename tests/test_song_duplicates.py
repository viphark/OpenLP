import random
import time

from sunday_prep.lib import song_duplicates as dup

GRACE = ['Amazing grace how sweet the sound\nThat saved a wretch like me\nI once was lost but now am found\nWas '
         'blind but '
         'now I see', 'Twas grace that taught my heart to fear\nAnd grace my fears relieved\nHow precious did '
         'that grace '
         'appear\nThe hour I first believed']
MORE = 'My chains are gone I have been set free\nMy God my Saviour has ransomed me\nAnd like a flood His mercy reigns'
KHMER = 'ព្រះគុណអស្ចារ្យ ពិរោះណាស់សំឡេង ដែលបានសង្គ្រោះមនុស្សដូចខ្ញុំ ខ្ញុំធ្លាប់វង្វេង តែឥឡូវបានឃើញ'


def song(n, title, *verses, ccli=''):
    return {'id': n, 'title': title, 'ccli': ccli,
            'sections': [{'tag': f'v{i}', 'text': t} for i, t in enumerate(verses, 1)]}


def kinds(songs, ignored=()):
    return [(g['kind'], [songs[n]['id'] for n in g['songs']]) for g in dup.find(songs, ignored)]


def test_marks_spaces_and_order_make_no_difference():
    dressed = [GRACE[1].upper(), '[G]' + GRACE[0].replace(' ', '  ').replace('\n', ',\n[---]\n') + '{y}!{/y}']
    assert kinds([song(1, 'Amazing Grace', *GRACE), song(2, 'Grace', *dressed)]) == [('same', [1, 2])]
    # Khmer: with spaces, without, or with invisible ones
    assert kinds([song(1, 'ក', KHMER), song(2, 'ខ', KHMER.replace(' ', '')),
                  song(3, 'គ', KHMER.replace(' ', '\u200b'))]) == [('same', [1, 2, 3])]


def test_khmer_vowels_count():
    assert dup.letters('កា កិ') == 'កាកិ' and dup.letters('កា') != dup.letters('កិ')


def test_typos_more_verses_and_translations():
    typo = [GRACE[0].replace('wretch', 'soul'), GRACE[1]]
    assert kinds([song(1, 'A', *GRACE), song(2, 'B', *typo)]) == [('nearly', [1, 2])]
    assert kinds([song(1, 'A', GRACE[0]), song(2, 'B', *GRACE, MORE)]) == [('part', [1, 2])]
    assert kinds([song(1, 'Amazing Grace', *GRACE), song(2, 'Amazing Grace (Khmer)', KHMER)]) == [('title', [1, 2])]
    khmer = song(2, 'ព្រះគុណ', KHMER, ccli='22025')
    assert kinds([song(1, 'Grace', *GRACE, ccli='22025'), khmer]) == [('ccli', [1, 2])]
    assert kinds([song(1, 'A', *GRACE), song(2, 'B', MORE)]) == []


def test_told_that_they_are_different():
    songs = [song(1, 'A', *GRACE), song(2, 'B', *GRACE), song(3, 'C', *GRACE)]
    assert kinds(songs, [(1, 2), (1, 3), (2, 3)]) == []
    assert kinds(songs[:2], [('2', '1')]) == []


def test_a_song_without_words_is_not_everyones_double():
    assert kinds([song(1, 'A'), song(2, 'B'), song(3, 'C', 'Hallelujah'), song(4, 'D', *GRACE)]) == []


def test_a_large_library_is_quick():
    chance = random.Random(4)
    parts = [''.join(chance.choice('abcdefghijklmnoprstuvw') for _ in range(chance.randint(2, 8))) for _ in range(1500)]
    songs = [song(n, f'Song {n}', *(' '.join(chance.choice(parts) for _ in range(30)) for _ in range(4)))
             for n in range(2000)]
    songs.append(song(9999, 'Again', *(s['text'] for s in songs[700]['sections'])))
    start = time.monotonic()
    assert kinds(songs) == [('same', [700, 9999])]
    assert time.monotonic() - start < 30
