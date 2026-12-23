"""Several computers sharing one folder, simulated (no OpenLP needed)."""
import hashlib
import io
import json
import random
import shutil

import pytest

from sunday_prep.lib import sync_core as core


class Songs(core.Kind):
    name, label = 'songs', ('song', 'songs')

    def __init__(self):
        self.songs, self.next, self.versions, self.available = {}, 1, [], True

    def add(self, title, words='la la la', when=1.0):
        key, self.next = self.next, self.next + 1
        self.songs[key] = [{'title': title, 'words': words}, when, f'made {key} {id(self)}']
        return key

    def snapshot(self):
        if not self.available:
            return None
        return {k: core.Item(dict(c), c['title'], when, made) for k, (c, when, made) in self.songs.items()}

    def words(self, content):
        return content['words']

    def put(self, key, record, expected):
        if key is None:
            key = self.add('x')
        else:
            if core.digest(self.songs[key][0]) != expected:
                raise core.Changed()
            self.versions.append(self.songs[key][0])
        self.songs[key][0] = dict(record['content'])
        return key

    def remove(self, key):
        self.versions.append(self.songs.pop(key)[0])

    def lost(self, key, record):
        self.versions.append(record['content'])


class Files(core.Kind):
    name, label, named, deletes = 'services', ('service', 'services'), True, False

    def __init__(self, shared):
        self.files, self.shared, self.open = {}, shared, None

    def snapshot(self):
        return {n: core.Item({'name': n, 'files': {'a': [hashlib.sha256(d).hexdigest(), len(d)]}}, n, 1.0)
                for n, d in self.files.items()}

    def before_send(self, key, item):
        for sha, size in item.content['files'].values():
            self.shared.add_file(sha, size, io.BytesIO(self.files[key]))

    def check(self, content):
        for sha, size in content['files'].values():
            if not self.shared.has_file(sha, size):
                raise core.NotReady()

    def holds(self, uid, key, record):
        return {'open': True} if key is not None and key == self.open else None

    def put(self, key, record, expected):
        out = io.BytesIO()
        self.shared.copy_file(*record['content']['files']['a'], out)
        self.files[record['content']['name']] = out.getvalue()
        return record['content']['name']

    def lost(self, key, record):
        name = f'{record["content"]["name"]} ({record["by"]})'
        self.put(None, dict(record, content=dict(record['content'], name=name)), None)


class Computer:
    clock = 1000.0

    def __init__(self, root, name, number):
        self.shared = core.SharedFolder(root, f'{number:08x}')
        self.songs, self.files, self.state, self.name = Songs(), Files(self.shared), {}, name

    def sync(self, **kwargs):
        Computer.clock += 10
        engine = core.Engine(self.shared, self.state, [self.songs, self.files], self.name, now=lambda: Computer.clock)
        report = engine.cycle(**kwargs)
        json.dumps(self.state)  # it is kept in a file
        self.engine = engine
        return report

    def titles(self):
        return sorted(c['title'] for c, _, _ in self.songs.songs.values())

    def key(self, title):
        return next(k for k, (c, _, _) in self.songs.songs.items() if c['title'] == title)

    def edit(self, title, words):
        self.songs.songs[self.key(title)][0]['words'] = words

    def words(self, title):
        return self.songs.songs[self.key(title)][0]['words']


@pytest.fixture
def pair(tmp_path):
    root = tmp_path / 'cloud' / core.ROOT_NAME
    root.parent.mkdir()
    return Computer(root, 'iMac', 1), Computer(root, 'MacBook', 2)


def test_joining_puts_the_libraries_together(pair):
    a, b = pair
    a.songs.add('Way Maker', 'you are here moving in our midst')
    a.songs.add('Only A')
    b.songs.add('Only B')
    b.songs.add('Way Maker', 'you are here moving in our midst')
    a.sync(), b.sync(), a.sync()
    assert a.titles() == b.titles() == ['Only A', 'Only B', 'Way Maker']
    for computer in (a, b, a, b):
        report = computer.sync()
        assert report['sent'] == report['got'] == 0  # and then it is quiet


def test_nearly_the_same_song_is_one_song_and_nothing_is_lost(pair):
    a, b = pair
    a.songs.add('Way Maker', 'you are here moving in our midst I worship you', when=5.0)
    b.songs.add('Way Maker', 'you are here moving in our midst, I worship You!!', when=9.0)
    a.sync(), b.sync(), a.sync()
    assert a.titles() == b.titles() == ['Way Maker']
    assert a.words('Way Maker') == b.words('Way Maker') == 'you are here moving in our midst, I worship You!!'
    assert any(v['words'].endswith('worship you') for v in a.songs.versions)


def test_two_different_songs_with_one_title_stay_two(pair):
    a, b = pair
    a.songs.add('Holy', 'holy holy holy lord god almighty early in the morning')
    b.songs.add('Holy', 'បរិសុទ្ធ បរិសុទ្ធ ព្រះអម្ចាស់')
    a.sync(), b.sync(), a.sync()
    assert a.titles() == b.titles() == ['Holy', 'Holy']


def test_same_song_added_on_both_before_the_folder_arrived(tmp_path):
    a = Computer(tmp_path / 'one' / 'S', 'iMac', 1)
    b = Computer(tmp_path / 'two' / 'S', 'MacBook', 2)
    for c in (a, b):
        c.shared.root.parent.mkdir()
        c.songs.add('Same', 'word for word')
    a.songs.add('Close', 'these are the words of the song')
    b.songs.add('Close', 'these are the words of the song.')
    a.sync(), b.sync()
    for x, y in ((a, b), (b, a)):  # the cloud catches up
        shutil.copytree(x.shared.root, y.shared.root, dirs_exist_ok=True)
    b.shared.root = a.shared.root
    a.sync(), b.sync(), a.sync(), b.sync()
    assert a.titles() == b.titles() == ['Close', 'Same']


def test_edits_and_deletes_travel(pair):
    a, b = pair
    a.songs.add('One'), a.songs.add('Two')
    a.sync(), b.sync()
    b.edit('One', 'new words')
    del a.songs.songs[a.key('Two')]
    b.sync(), a.sync(), b.sync()
    assert a.words('One') == 'new words'
    assert a.titles() == b.titles() == ['One']
    assert 'deleted on iMac' in b.state['notes'][0]['text']


def test_changed_on_both_at_once(pair):
    a, b = pair
    a.songs.add('One')
    a.sync(), b.sync()
    a.edit('One', 'from a'), b.edit('One', 'from b')
    a.sync(), b.sync(), a.sync(), b.sync()
    assert a.words('One') == b.words('One') == 'from b'
    assert {'title': 'One', 'words': 'from a'} in a.songs.versions
    assert {'title': 'One', 'words': 'from a'} in b.songs.versions
    assert 'at the same time' in a.state['notes'][0]['text'] and len(a.state['notes']) == 1
    a.edit('One', 'after')  # and the next change is simply newer
    a.sync(), b.sync()
    assert b.words('One') == 'after' and len(b.state['notes']) == 1


def test_an_edit_beats_a_delete(pair):
    a, b = pair
    a.songs.add('One')
    a.sync(), b.sync()
    a.edit('One', 'better')
    del b.songs.songs[b.key('One')]
    a.sync(), b.sync(), a.sync(), b.sync()
    assert a.words('One') == b.words('One') == 'better'


def test_a_deleted_songs_number_used_again(pair):
    a, b = pair
    key = a.songs.add('Old')
    a.sync(), b.sync()
    del a.songs.songs[key]
    a.songs.next = key
    a.songs.add('New')
    a.sync(), b.sync()
    # "made" is the same text here only if the number and computer are: give it another birthday
    assert b.titles() in (['New'], ['New', 'Old'])
    a2 = a.songs.songs[key]
    del a.songs.songs[key]
    a.songs.songs[key] = [{'title': 'Third', 'words': 'x'}, 1.0, a2[2] + ' later']
    a.sync(), b.sync()
    assert 'Third' in b.titles() and 'New' not in b.titles()


@pytest.mark.parametrize('answer', ['send', 'shared'])
def test_an_emptied_library_is_not_passed_on(pair, answer):
    a, b = pair
    for n in range(20):
        a.songs.add(f'Song {n}')
    a.sync(), b.sync()
    b.songs.songs.clear()
    report = b.sync()
    assert '20 songs are gone' in report['question']['text']
    assert b.titles() == []
    a.sync()
    assert len(a.titles()) == 20
    b.state['answer'] = answer
    assert b.sync()['question'] is None
    a.sync()
    assert len(a.titles()) == len(b.titles()) == (0 if answer == 'send' else 20)


def test_a_restored_backup_does_not_undo_everyones_work(pair):
    a, b = pair
    for n in range(20):
        a.songs.add(f'Song {n}', 'old')
    a.sync(), b.sync()
    for n in range(20):
        a.edit(f'Song {n}', 'new words')
    a.state['answer'] = 'send'
    a.sync(), b.sync()
    assert b.words('Song 3') == 'new words'
    for n in range(20):
        b.edit(f'Song {n}', 'old')
    assert 'changed on this computer at once' in b.sync()['question']['text']
    a.sync()
    assert a.words('Song 3') == 'new words'
    b.state['answer'] = 'shared'
    b.sync(), a.sync()
    assert a.words('Song 3') == b.words('Song 3') == 'new words'


def test_plugin_switched_off_deletes_nothing(pair):
    a, b = pair
    a.songs.add('One')
    a.sync(), b.sync()
    b.songs.available = False
    b.sync(), a.sync()
    assert a.titles() == ['One']


def test_nothing_changes_while_the_projector_is_in_use(pair):
    a, b = pair
    a.songs.add('One')
    a.sync(), b.sync()
    a.edit('One', 'fixed'), b.songs.add('Added on Sunday')
    a.sync()
    report = b.sync(busy=True)
    assert [w['title'] for w in report['waiting']] == ['One'] and b.words('One') == 'la la la'
    a.sync()
    assert 'Added on Sunday' in a.titles()  # sending goes on
    b.sync()
    assert b.words('One') == 'fixed'


def test_an_emptied_folder_is_filled_again(pair):
    a, b = pair
    a.songs.add('One')
    a.files.files['Morning'] = b'service'
    a.sync(), b.sync()
    shutil.rmtree(a.shared.root)
    a.sync(), b.sync()
    assert a.titles() == b.titles() == ['One'] and a.shared.files()


def test_folder_gone(pair):
    a, _ = pair
    a.songs.add('One')
    a.sync()
    shutil.rmtree(a.shared.root.parent)
    with pytest.raises(core.Trouble):
        a.sync()
    assert not a.shared.root.parent.exists() and a.titles() == ['One']


def test_waits_for_the_rest_of_the_folder_before_adding(pair):
    a, b = pair
    for n in range(4):
        a.songs.add(f'Song {n}', 'the very same words')
        b.songs.add(f'Song {n}', 'the very same words')
    a.sync()
    records = list((a.shared.root / 'records' / 'songs').iterdir())
    late = records[0].read_text()
    records[0].unlink()
    report = b.sync()
    assert report['joining'] and report['sent'] == 0
    records[0].write_text(late)
    assert not b.sync()['joining']
    a.sync()
    assert len(a.titles()) == len(b.titles()) == 4
    assert len(list((a.shared.root / 'records' / 'songs').iterdir())) == 4


def test_a_half_written_record_is_read_later(pair):
    a, b = pair
    a.songs.add('One')
    a.sync()
    path = next((a.shared.root / 'records' / 'songs').iterdir())
    whole = path.read_text()
    path.write_text(whole[:40])
    b.sync()
    assert b.titles() == []
    path.write_text(whole)
    b.sync()
    assert b.titles() == ['One']


def test_services_and_their_files(pair):
    a, b = pair
    a.files.files['Morning'] = b'one'
    a.sync()
    sha = next(iter(a.shared.files()))
    whole = (a.shared.root / 'files' / sha).read_bytes()
    (a.shared.root / 'files' / sha).write_bytes(b'xxx')  # the right size, but not all there yet
    b.sync()
    assert b.files.files == {}
    (a.shared.root / 'files' / sha).write_bytes(whole)
    b.sync()
    assert b.files.files == {'Morning': b'one'}
    del b.files.files['Morning']  # a tidy-up on one computer stays there
    b.sync(), a.sync(), b.sync()
    assert 'Morning' in a.files.files and b.files.files == {}


def test_both_versions_of_a_service_are_kept(pair):
    a, b = pair
    a.files.files['Morning'] = b'one'
    a.sync(), b.sync()
    a.files.files['Morning'], b.files.files['Morning'] = b'from a', b'from b'
    a.sync(), b.sync(), a.sync(), b.sync(), a.sync()
    assert a.files.files == b.files.files == {'Morning': b'from b', 'Morning (iMac)': b'from a'}


def test_the_open_service_is_not_replaced(pair):
    a, b = pair
    a.files.files['Morning'] = b'one'
    a.sync(), b.sync()
    b.files.open = 'Morning'
    a.files.files['Morning'] = b'two'
    a.sync()
    report = b.sync()
    assert report['held'][0]['title'] == 'Morning' and b.files.files['Morning'] == b'one'
    b.files.open = None
    b.sync()
    assert b.files.files['Morning'] == b'two'


def test_old_services_leave_the_folder_not_the_computers(pair):
    a, b = pair
    a.files.files['Morning'] = b'one'
    a.sync(), b.sync()
    Computer.clock += 200 * 86400
    a.sync()
    a.engine.prune(a.files, 90 * 86400)
    assert a.shared.records('services') == {} and a.shared.files()  # the file itself was used until just now
    a.sync(), b.sync()
    assert a.shared.records('services') == {} or b.files.files == a.files.files


def test_a_newer_allive_is_left_alone(pair):
    a, _ = pair
    a.sync()
    (a.shared.root / 'about.json').write_text('{"format": 2}')
    with pytest.raises(core.Trouble, match='newer'):
        a.sync()


@pytest.mark.parametrize('seed', range(25))
def test_any_order_of_changes_ends_the_same_everywhere(tmp_path, seed):
    """Three computers, random edits, late clouds: they agree in the end, and every text written is still somewhere."""
    rnd = random.Random(seed)
    computers = []
    for n in range(3):
        root = tmp_path / str(n) / 'S'
        root.parent.mkdir()
        computers.append(Computer(root, f'C{n}', n + 1))

    def cloud(some=1.0):
        for x in computers:
            for y in computers:
                if x is y or not x.shared.root.exists():
                    continue
                for path in x.shared.root.rglob('*'):
                    if path.is_file() and path.name.split('.')[-2] == x.shared.device and rnd.random() <= some:
                        target = y.shared.root / path.relative_to(x.shared.root)
                        target.parent.mkdir(parents=True, exist_ok=True)
                        target.write_bytes(path.read_bytes())
    written = set()
    for step in range(40):
        c = rnd.choice(computers)
        c.files.files.clear()
        songs = c.songs.songs
        roll = rnd.random()
        words = f'words {seed} {step} ' + 'abc' * rnd.randint(1, 5)
        if roll < .3 or not songs:
            c.songs.add(f'T{rnd.randint(1, 6)}', words)
            written.add(words)
        elif roll < .6:
            songs[rnd.choice(list(songs))][0]['words'] = words
            written.add(words)
        elif roll < .7:
            c.songs.remove(rnd.choice(list(songs)))
        c.state['answer'] = 'send'
        if rnd.random() < .6:
            c.sync(busy=rnd.random() < .2)
        if rnd.random() < .5:
            cloud(rnd.random())
    for _ in range(6):
        for c in computers:
            c.state['answer'] = 'send'
            c.sync()
        cloud()
    final = [sorted((v[0]['title'], v[0]['words']) for v in c.songs.songs.values()) for c in computers]
    assert final[0] == final[1] == final[2]
    kept = {v['words'] for c in computers for v in c.songs.versions} | {w for _, w in final[0]}
    # what someone overwrote on their own computer between two rounds is theirs to lose; the rest is all kept
    sent = {r['content']['words'] for c in computers for found in c.shared.records('songs').values()
            for r in found if r['content']}
    assert sent <= kept
    for c in computers:
        report = c.sync()
        assert report['sent'] == report['got'] == 0


def test_switched_off_half_way(pair):
    """The record was written but the note of it wasn't: the next change must still count as newer."""
    a, b = pair
    a.songs.add('One')
    a.sync(), b.sync()
    before = json.dumps(a.state)
    a.edit('One', 'two')
    a.sync(), b.sync()
    a.state = json.loads(before)
    a.edit('One', 'three')
    a.sync(), b.sync()
    assert b.words('One') == 'three'


def test_a_file_that_changes_while_it_is_sent(pair):
    a, _ = pair
    a.sync()
    with pytest.raises(core.Changed):
        a.shared.add_file('0' * 64, 3, io.BytesIO(b'abc'))
    assert a.shared.files() == {} and list((a.shared.root / 'files').iterdir()) == []


def test_a_computer_set_up_from_a_copy_of_another(pair):
    a, _ = pair
    first = core.Engine(a.shared, {}, [], 'iMac', now=lambda: 100.0)
    first.run = 'first'
    first.cycle(), first.cycle()
    copy = core.Engine(core.SharedFolder(a.shared.root, a.shared.device), {}, [], 'Copy', now=lambda: 200.0)
    copy.run = 'copy'
    copy.cycle(), copy.cycle()
    with pytest.raises(core.Copied):
        first.cycle()


def test_icloud_files_not_downloaded_yet(pair):
    a, b = pair
    a.songs.add('One')
    a.files.files['Morning'] = b'one'
    a.sync()
    record = next((a.shared.root / 'records' / 'songs').iterdir())
    stub = record.with_name(f'.{record.name}.icloud')
    record.rename(stub)
    b.songs.add('Mine')
    report = b.sync()
    assert report['joining'] and report['sent'] == 0 and str(stub) in b.shared.wanted
    stub.rename(record)
    b.sync()
    assert b.titles() == ['Mine', 'One']
