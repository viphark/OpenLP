"""
Words for the person speaking: what the MC says (welcome, announcements, tithes and offerings, communion), or a
preacher's notes. Written per service item in ALLive, shown on the MC screen (live/mc.html) and on the stage screen
(live/confidence.html), and never on the projector.

They are kept at the end of the item's notes, under a line of their own, so they are saved in the service file, move
and copy with the item, and read sensibly in OpenLP's own Notes. A line starting with "# " is the topic of a point
(live/speaker-points.js). The notes for the team stay above that line.
"""
import logging
import time

log = logging.getLogger(__name__)

SPEAKER_LINE = '--- Words for the MC or speaker ---'
MAX_WORDS = 20000
STAGE_KEY = 'sunday_prep/speaker notes on stage'
SCREENS = ('mc', 'stage')

_live = {'id': None, 'since': 0.0}  # the live item, and when it went live
_place = {'id': None}               # the last item of this service that was live
_pages = {}                         # {'mc': {'key', 'page'}, 'stage': {...}}: which point, and page of it, is showing


# ----- in the notes ----------------------------------------------------------------------------------------------

def split(notes):
    """(the notes without the speaker's words, the speaker's words)"""
    lines = str(notes or '').split('\n')
    for n, line in enumerate(lines):
        if line.strip() == SPEAKER_LINE:
            return '\n'.join(lines[:n]), '\n'.join(lines[n + 1:]).strip()
    return '\n'.join(lines), ''


def words_of(notes):
    return split(notes)[1]


def join(rest, words):
    """Notes with the speaker's words under them (none: just the notes)."""
    words = _clean(words)
    if not words:
        return rest
    return (rest + '\n' if rest else '') + SPEAKER_LINE + '\n' + words


def with_words(notes, words):
    return join(split(notes)[0], words)


def _clean(text):
    lines = str(text or '').replace('\r\n', '\n').replace('\r', '\n').split('\n')
    return '\n'.join(line.rstrip() for line in lines if line.strip() != SPEAKER_LINE).strip()[:MAX_WORDS]


# ----- for the screens (main thread) -----------------------------------------------------------------------------

def _slide_notes(live_controller, item):
    """The notes PowerPoint, Keynote or Impress keeps with the slide that is showing ('' when there are none)."""
    try:
        from openlp.core.lib.serviceitem import ItemCapabilities
        if not item.is_capable(ItemCapabilities.HasNotes):
            return ''
        return _clean(item.slides[max(0, int(live_controller.selected_row or 0))].get('notes'))
    except Exception:
        return ''


def state():
    """The service in order with the words for each part, what is live, and for how long."""
    from . import flow, live_api
    registry = live_api._registry()
    controller = registry.get('live_controller')
    live_item = controller.service_item
    live_id = str(live_item.unique_identifier) if live_item is not None else None
    if live_id != _live['id']:
        _live.update(id=live_id, since=time.monotonic())
        start_again(live_id)
    items = []
    for entry in registry.get('service_manager').service_items:
        item = entry['service_item']
        items.append({'id': str(item.unique_identifier), 'title': str(flow.shown_title(item)),
                      'kind': live_api.item_kind(item), 'minutes': live_api.planned_minutes(item.notes),
                      'section': live_api.section_of(item.notes), 'words': words_of(item.notes)})
    ids = {item['id'] for item in items}
    if live_id in ids:
        _place['id'] = live_id
    elif _place['id'] not in ids:
        _place['id'] = None
    live = None
    if live_item is not None:
        live = {'id': live_id, 'title': str(flow.shown_title(live_item)), 'kind': live_api.item_kind(live_item),
                'slide': int(controller.selected_row or 0), 'slide_notes': _slide_notes(controller, live_item),
                'words': words_of(live_item.notes), 'seconds': int(time.monotonic() - _live['since'])}
        # The live item is a copy: a PDF's has lost its notes, and any other's is as old as the moment it went live.
        # The one in the service has the words as they are now.
        kept = next((item for item in items if item['id'] == live_id), None)
        if kept is not None:
            live.update(title=kept['title'], kind=kept['kind'], words=kept['words'])
    return {'items': items, 'live': live, 'place': _place['id'], 'pages': dict(_pages),
            'on_stage': bool(registry.get('settings').value(STAGE_KEY))}


def turn_page(screen, key, page, point=0):
    """Show another point of the MC's words, or another page of long words, on every copy of that screen."""
    if screen not in SCREENS:
        raise ValueError('no such screen')
    _pages[screen] = {'key': str(key or '')[:200], 'page': max(0, min(500, int(page))),
                      'point': max(0, min(500, int(point or 0)))}
    return _pages[screen]


def start_again(live_id):
    """An item that goes live starts at its first point, also when it was gone through before (a rehearsal)."""
    for screen in SCREENS:
        if live_id and _pages.get(screen, {}).get('key', '').split(':')[0] == live_id:
            del _pages[screen]


def add_routes(views, active, on_main):
    from flask import jsonify, request
    from openlp.core.api.lib import login_required

    @views.route('/speaker')
    def speaker_state():
        active()
        return jsonify(on_main(state))

    @views.route('/speaker/page', methods=['POST'])
    @login_required
    def speaker_page():
        active()
        data = request.get_json(silent=True) or {}
        try:
            return jsonify(turn_page(str(data.get('screen', '')), data.get('key'), data.get('page'),
                                     data.get('point')))
        except (ValueError, TypeError) as error:
            return jsonify({'error': str(error)}), 400
