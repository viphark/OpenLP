"""Slideshows with animations: counting clicks in a .pptx, and stepping without leaving the item."""
import types
import zipfile

import pytest

from sunday_prep.lib import slideshow

NS = ('xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
      'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"')


def slide(clicks=0, own=0, with_previous=0, hidden=False):
    def effects(kind, count):
        return f'<p:par><p:cTn nodeType="{kind}"/></p:par>' * count
    return (f'<p:sld {NS} {"show=" + chr(34) + "0" + chr(34) if hidden else ""}><p:timing><p:cTn nodeType="tmRoot">'
            f'<p:seq><p:cTn nodeType="mainSeq">{effects("clickEffect", clicks)}{effects("withEffect", with_previous)}'
            f'</p:cTn></p:seq><p:seq><p:cTn nodeType="interactiveSeq">{effects("clickEffect", own)}</p:cTn></p:seq>'
            '</p:cTn></p:timing></p:sld>')


def deck(path, slides, order=None):
    order = order or range(len(slides))
    with zipfile.ZipFile(path, 'w') as z:
        z.writestr('ppt/presentation.xml', f'<p:presentation {NS}><p:sldIdLst>' + ''.join(
            f'<p:sldId id="{256 + n}" r:id="rId{n}"/>' for n in order) + '</p:sldIdLst></p:presentation>')
        z.writestr('ppt/_rels/presentation.xml.rels', '<Relationships>' + ''.join(
            f'<Relationship Id="rId{n}" Target="{"/ppt/" if n % 2 else ""}slides/slide{n}.xml"/>'
            for n in range(len(slides))) + '</Relationships>')
        for n, xml in enumerate(slides):
            z.writestr(f'ppt/slides/slide{n}.xml', xml)
    return path


def test_counts_clicks_on_the_first_and_last_slide(tmp_path):
    path = deck(tmp_path / 'a.pptx', [slide(1), slide(7), slide(3, own=2, with_previous=4)])
    assert slideshow.clicks(path) == (1, 3)


def test_slides_in_their_shown_order_without_hidden_ones(tmp_path):
    path = deck(tmp_path / 'a.pptx', [slide(1), slide(2), slide(3), slide(4, hidden=True)], order=[2, 0, 1, 3])
    assert slideshow.clicks(path) == (3, 2)


@pytest.mark.parametrize('name, content', [('a.key', b'x'), ('a.ppt', b'x'), ('a.pptx', b'PK not a slideshow')])
def test_unknown_when_it_cannot_be_read(tmp_path, name, content):
    (tmp_path / name).write_bytes(content)
    assert slideshow.clicks(tmp_path / name) == (None, None)
    assert slideshow.clicks(tmp_path / 'gone.pptx') == (None, None)


class Doc:
    """A program that ends its show after the last animation, as PowerPoint on the Mac does."""
    def __init__(self, steps):
        self.steps, self.at, self.slide_number = steps, 0, 1

    def is_active(self):
        return self.at < len(self.steps)

    def move(self, by):
        self.at = max(0, min(len(self.steps), self.at + by))
        if self.is_active():
            self.slide_number = self.steps[self.at]

    def previous_step(self):
        self.move(-1)


@pytest.fixture
def show(monkeypatch):
    def make(steps, clicks):
        doc = Doc(steps)
        handler = types.SimpleNamespace(doc=doc, hide_mode=None, sent=0)

        def go(by):
            before = doc.slide_number
            handler.sent += 1
            doc.move(by)
            if doc.slide_number == before:
                setattr(doc, slideshow.DONE, (before, slideshow._done(doc, before) + by))
            return False
        handler.next, handler.previous = lambda: go(1), lambda: go(-1)
        item = types.SimpleNamespace(get_frames=lambda: [0] * steps[-1], get_frame_path=lambda n: 'x')
        live = types.SimpleNamespace(service_item=item, update_preview=lambda: None,
                                     preview_widget=types.SimpleNamespace(current_slide_number=lambda: 0))
        monkeypatch.setattr(slideshow, '_registry', lambda: {'live_controller': live})
        monkeypatch.setattr(slideshow, 'runs_itself', lambda i: True)
        monkeypatch.setattr(slideshow, '_show', lambda: handler)
        monkeypatch.setattr(slideshow, 'clicks', lambda path: clicks)
        return handler
    return make


def test_plays_the_last_slides_animations_then_stops(show):
    handler = show([1, 2, 2, 2], (0, 2))
    assert [slideshow.step(True) for _ in range(5)] == [True, True, True, False, False]
    assert handler.sent == 3 and handler.doc.is_active()  # the program was never pushed past its end
    assert slideshow.step(False) and slideshow.step(True) and not slideshow.step(True)


def test_brings_the_last_slide_back_when_the_program_ended_its_show(show):
    handler = show([1, 2, 2], (None, None))
    assert [slideshow.step(True) for _ in range(4)] == [True, True, False, False]
    assert handler.doc.is_active() and handler.doc.at == 2


def test_nothing_to_go_back_to_and_nothing_while_blanked(show):
    show([1, 1, 2], (1, 0))
    assert slideshow.step(True) and slideshow.step(False)
    show_one = show([1, 2], (0, 0))
    assert slideshow.step(False) is False and show_one.sent == 0
    handler = show([1, 1], (1, 1))
    handler.hide_mode = 1
    assert slideshow.step(True) is False and handler.sent == 0


def test_no_slideshow_live(monkeypatch):
    live = types.SimpleNamespace(service_item=None)
    monkeypatch.setattr(slideshow, '_registry', lambda: {'live_controller': live})
    assert slideshow.step(True) is None
