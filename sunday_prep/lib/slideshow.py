"""
PowerPoint, Keynote and Impress slideshows from the Live screen: NEXT and BACK go through every animation.

These programs draw the slides themselves, and one slide can take several clicks. OpenLP only knows the slide, so:

  * ``step`` also moves on the last slide (its animations) and back on the first one, but never leaves the item: no
    starting over and no next service item, whatever OpenLP's own "slide limits" say. If the program ends its show
    after the last animation, the last slide is put back.
  * ``clicks`` reads from a .pptx how many clicks its first and last slides take, so NEXT can stop when there is
    nothing left. Other formats (.key, .ppt, .odp) can't be read that way: there it is "don't know", and NEXT stays on.
  * ``install`` corrects OpenLP's count: it adds one slide for every click, so after a few animations blanking and
    unblanking the projector jumped to a later slide (or started this slide's animations again). It also started at the
    first slide when the second was chosen; and with Impress it never played the last slide's animations.
"""
import logging
import posixpath
import zipfile
from pathlib import Path
from xml.etree import ElementTree

log = logging.getLogger(__name__)

P = '{http://schemas.openxmlformats.org/presentationml/2006/main}'
R = '{http://schemas.openxmlformats.org/officeDocument/2006/relationships}'
MAX_XML = 20 * 1024 * 1024
DONE = '_sunday_prep_clicks'  # on OpenLP's document: (slide, clicks made on it)
_clicks = {}  # {(path, modified): (first, last)}


# ----- how many clicks a slide takes ------------------------------------------------------------------------------

def _xml(deck, name):
    if deck.getinfo(name).file_size > MAX_XML:
        raise ValueError(f'{name} is too big')
    return ElementTree.fromstring(deck.read(name))


def _slide_clicks(slide):
    """Clicks before the next slide comes: the main sequence only, not shapes that react when clicked themselves."""
    return sum(1 for main in slide.iter(P + 'cTn') if main.get('nodeType') == 'mainSeq'
               for effect in main.iter(P + 'cTn') if effect.get('nodeType') == 'clickEffect')


def read_clicks(path):
    """(clicks on the first slide, clicks on the last slide) of a .pptx, or (None, None) if that can't be told."""
    if Path(path).suffix.lower() not in ('.pptx', '.ppsx', '.pptm'):
        return None, None
    try:
        with zipfile.ZipFile(path) as deck:
            targets = {rel.get('Id'): rel.get('Target') for rel in _xml(deck, 'ppt/_rels/presentation.xml.rels')}
            slides = []
            for entry in _xml(deck, 'ppt/presentation.xml').iter(P + 'sldId'):
                slide = _xml(deck, posixpath.normpath(posixpath.join('/ppt', targets[entry.get(R + 'id')])).lstrip('/'))
                if slide.get('show') not in ('0', 'false'):  # hidden slides are skipped in the show
                    slides.append(slide)
            return _slide_clicks(slides[0]), _slide_clicks(slides[-1])
    except Exception:
        log.debug('Sunday Prep: animations of %s not read', path, exc_info=True)
        return None, None


def _done(doc, slide):
    """
    Clicks already made on this slide (back counts down). The program can report a new slide a moment late, so the
    count is kept with the slide it belongs to.
    """
    at, made = getattr(doc, DONE, (slide, 0))
    return made if at == slide else 0


def clicks(path):
    try:
        key = (str(path), Path(path).stat().st_mtime)
    except OSError:
        return None, None
    if key not in _clicks:
        _clicks[key] = read_clicks(path)
    return _clicks[key]


# ----- the show that is live --------------------------------------------------------------------------------------

def _registry():
    from openlp.core.common.registry import Registry
    return Registry()


def runs_itself(service_item):
    """True for a slideshow drawn by its own program (not PDFs, which are pictures by the time they are live)."""
    from openlp.core.lib.serviceitem import ItemCapabilities
    try:
        return bool(str(service_item.name) == 'presentations' and service_item.is_command()
                    and service_item.is_capable(ItemCapabilities.ProvidesOwnDisplay))
    except Exception:
        return False


def describe(service_item):
    """What the Live screen needs to know: {'first': clicks, 'last': clicks} (None: don't know), or None."""
    if not service_item.slides or not runs_itself(service_item):
        return None
    if Path(str(service_item.get_frame_path(0))).suffix.lower() == '.pdf':
        return None
    first, last = clicks(service_item.get_frame_path(0))
    return {'first': first, 'last': last}


def _show():
    """The handler of the live slideshow (OpenLP's messagelistener.Controller)."""
    plugin = _registry().get('plugin_manager').get_plugin_by_name('presentations')
    return plugin.media_item.message_listener.live_handler


def step(forward):
    """
    One click forward or back in the live slideshow (main thread). Returns False when there was nothing left to show,
    None when no slideshow is live.
    """
    live = _registry().get('live_controller')
    item = live.service_item
    if item is None or not runs_itself(item):
        return None
    show = _show()
    if show.doc is None:
        return None
    doc, count = show.doc, len(item.get_frames())
    slide = (doc.slide_number or live.preview_widget.current_slide_number() + 1) if show.hide_mode is None \
        else live.preview_widget.current_slide_number() + 1
    first, last = clicks(item.get_frame_path(0))
    edge = slide >= count if forward else slide <= 1
    if edge:
        if show.hide_mode is not None:
            return False  # blanked: clicks choose a slide, and there is none further
        done = _done(doc, slide)
        if forward and last is not None and done >= last or not forward and first is not None and done <= -first:
            return False
        if done == 0 and hasattr(doc, 'slide_ended'):
            doc.slide_ended = doc.slide_ended_reverse = False  # Impress: left over from the slide before this one
    was_showing = show.hide_mode is None and doc.is_active()
    past_end = show.next() if forward else show.previous()
    if edge and forward and was_showing and not past_end and not doc.is_active():
        _bring_back(show, count)
        past_end = True
    if past_end:
        return False
    live.update_preview()
    return True


def _bring_back(show, count):
    """The program ended its show after the last animation (a black "end of slide show"): back to the last slide."""
    show.doc.previous_step()
    if not show.doc.is_active():
        show.slide(count - 1)


# ----- OpenLP's own count -----------------------------------------------------------------------------------------

def install():
    """Correct how OpenLP counts slides in a show with animations. Safe to call more than once."""
    from openlp.plugins.presentations.lib.messagelistener import Controller
    if getattr(Controller, '_sunday_prep_slideshow', False):
        return
    Controller._sunday_prep_slideshow = True

    def counted(original, by):
        def move(self, *args, **kwargs):
            doc = self.doc
            before = doc.slide_number if doc else None
            past_end = original(self, *args, **kwargs)
            # OpenLP has just asked the program which slide is showing
            if self.is_live and doc and self.hide_mode is None and doc.slide_number:
                doc.ui_slidenumber = doc.slide_number
                if doc.slide_number == before and not past_end:
                    setattr(doc, DONE, (before, _done(doc, before) + by))
            return past_end
        return move

    def from_the_start(original):
        def choose(self, *args, **kwargs):
            if self.is_live and self.doc:
                setattr(self.doc, DONE, (0, 0))  # a chosen slide starts before its first animation
            return original(self, *args, **kwargs)
        return choose

    def add_handler(self, controller, file, hide_mode, slide_no, unique_id):
        original_add(self, controller, file, hide_mode, slide_no, unique_id)
        if self.is_live and self.hide_mode is None and slide_no == 1:
            self.slide(1)  # counts from 0: OpenLP started at the first slide when the second was chosen

    def unblank(self):
        doc = self.doc
        try:
            stay = bool(self.is_live and doc and doc.is_active() and doc.get_slide_number() == doc.ui_slidenumber)
        except Exception:
            stay = False
        if not stay:
            if self.is_live and doc:
                setattr(doc, DONE, (0, 0))
            return original_unblank(self)
        doc.goto_slide = lambda slide_no: None  # already there: going to it again would restart its animations
        try:
            return original_unblank(self)
        finally:
            del doc.goto_slide

    def animations_ended(self):
        # OpenLP tells its slide list the number counting from 1, so it highlighted the slide after this one
        registry = _registry()
        if self.document.control and not registry.get('main_window').isActiveWindow():
            registry.execute('slidecontroller_live_change', self.document.control.getCurrentSlideIndex())

    original_unblank, original_add = Controller.unblank, Controller.add_handler
    Controller.next, Controller.previous = counted(Controller.next, 1), counted(Controller.previous, -1)
    for name in ('slide', 'first', 'last'):
        setattr(Controller, name, from_the_start(getattr(Controller, name)))
    Controller.unblank, Controller.add_handler = unblank, add_handler
    from openlp.plugins.presentations.lib import impresscontroller
    if hasattr(impresscontroller.SlideShowListener, 'slideAnimationsEnded'):
        impresscontroller.SlideShowListener.slideAnimationsEnded = animations_ended
