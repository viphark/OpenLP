"""Small pure helpers in the Live screen's API (no OpenLP needed)."""
from sunday_prep.lib import live_api
from sunday_prep.lib.live_api import KHMER, TAGS, song_key


def test_key_from_first_chord():
    assert song_key('[G]Bless the Lord [C]O my soul') == 'G'
    assert song_key('{su}x{/su} [Em7]Way maker [C]miracle') == 'Em'
    assert song_key('[F#m]Oceans') == 'F#m'
    assert song_key('[Bb]Holy') == 'Bb'


def test_major_seventh_is_not_minor():
    assert song_key('[Cmaj7]Goodness') == 'C'


def test_no_chords_no_key():
    assert song_key('Amazing grace how sweet the sound') is None
    assert song_key('') is None
    assert song_key(None) is None


def test_card_text_drops_chords_and_formatting():
    assert TAGS.sub('', '[G]Bless the {r}Lord{/r}') == 'Bless the Lord'


def test_khmer_detected():
    assert KHMER.search('ព្រះយេស៊ូ')
    assert not KHMER.search('Way Maker')


def _deck(path, cx, cy):
    import zipfile
    with zipfile.ZipFile(path, 'w') as deck:
        deck.writestr('ppt/presentation.xml',
                      '<?xml version="1.0"?><p:presentation xmlns:p="x"><p:sldIdLst/>'
                      f'<p:sldSz cx="{cx}" cy="{cy}"/><p:notesSz cx="6858000" cy="9144000"/></p:presentation>')
    return path


def test_slide_aspect_widescreen(tmp_path):
    assert live_api.slide_aspect(_deck(tmp_path / 'wide.pptx', 12192000, 6858000)) == round(16 / 9, 4)


def test_slide_aspect_standard(tmp_path):
    assert live_api.slide_aspect(_deck(tmp_path / 'old.pptx', 9144000, 6858000)) == round(4 / 3, 4)


def test_slide_aspect_other_files(tmp_path):
    (tmp_path / 'a.pdf').write_bytes(b'%PDF')
    (tmp_path / 'b.pptx').write_bytes(b'not a zip')
    assert live_api.slide_aspect(tmp_path / 'a.pdf') is None
    assert live_api.slide_aspect(tmp_path / 'b.pptx') is None
    assert live_api.slide_aspect(tmp_path / 'missing.pptx') is None


def test_song_key_ignores_openlp_xml():
    xml = ('<?xml version="1.0"?><song><lyrics><verse type="v" label="1"><![CDATA[I love You Lord]]></verse>'
           '</lyrics></song>')
    assert song_key(xml) is None
    assert song_key(xml.replace('I love', '[Em7]I love')) == 'Em'


def _role(monkeypatch, pins, address, pin=None):
    from flask import Flask
    monkeypatch.setattr(live_api, '_pins', lambda: pins)
    headers = {'X-AL-Pin': pin} if pin else {}
    with Flask(__name__).test_request_context('/', headers=headers, environ_base={'REMOTE_ADDR': address}):
        return live_api.request_role()


def test_roles(monkeypatch):
    assert _role(monkeypatch, ('', ''), '192.168.1.30') == 'operator'          # no PINs: everyone controls
    assert _role(monkeypatch, ('1234', '5678'), '127.0.0.1') == 'operator'     # the church computer itself
    assert _role(monkeypatch, ('1234', '5678'), '192.168.1.30') == 'viewer'
    assert _role(monkeypatch, ('1234', '5678'), '192.168.1.30', '1234') == 'operator'
    assert _role(monkeypatch, ('1234', '5678'), '192.168.1.30', '5678') == 'presenter'
    assert _role(monkeypatch, ('1234', ''), '192.168.1.30', '0000') == 'viewer'
