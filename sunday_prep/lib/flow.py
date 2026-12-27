"""
Full control of the service flow from the Live screen: move one item, several, or a whole section; duplicate; rename;
notes; planned minutes; parts without slides (prayer, offering); a theme for one item; copy items from another
service; and undo / redo.

What ALLive adds to an item is kept in the item's notes, one line each at the top (see live_api: "Section: …",
"Loop: on", "Shown as: …", "Planned: 5 min"), so it is saved in OpenLP's own service file, travels to another computer
with it, and reads sensibly in OpenLP itself.

Section headings sit on the item they are above. To move things about, the service is read as a list of rows
(headings and items), the rows are moved, and the headings are put back on whatever is now under them.

Everything here runs on OpenLP's main thread (live_api.on_main).
"""
import copy
import hashlib
import json
import logging
import zipfile
from contextlib import contextmanager
from pathlib import Path

from . import bible_look, song_edit, speaker

log = logging.getLogger(__name__)

CUE_KEY = 'sunday_prep_cue'
MAX_UNDO = 40
MAX_MINUTES = 600


def _api():
    from . import live_api
    return live_api


def _manager():
    return _api()._registry().get('service_manager')


def _uid(item):
    return str(item.unique_identifier)


# ----- undo and redo ----------------------------------------------------------------------------------------------

_history = {'undo': [], 'redo': [], 'depth': 0}


def _state_of(item):
    """What an undo has to put back on an item (its words are only changed in place for Bible passages of ours)."""
    state = {'notes': item.notes, 'theme': own_theme(item), 'interval': getattr(item, 'timed_slide_interval', 0),
             'words': copy.deepcopy(song_edit.item_words(item))}
    if bible_look.is_ours(item):
        state['bible'] = copy.deepcopy(item.data_string[bible_look.DATA_KEY])
        state['footer'], state['title'] = list(item.raw_footer), item.title
    if is_cue(item):
        state['cue'], state['title'] = dict(item.data_string[CUE_KEY]), item.title
    return state


def _snapshot(manager):
    return [(entry, entry['service_item'], _state_of(entry['service_item'])) for entry in manager.service_items]


def _signature(manager):
    """Tells whether the service is still as ALLive left it (it can also be changed in OpenLP's own window)."""
    out = []
    for entry in manager.service_items:
        item = entry['service_item']
        own = item.data_string.get(bible_look.DATA_KEY) if bible_look.is_ours(item) else \
            [item.title, item.data_string.get(CUE_KEY)] if is_cue(item) else song_edit.item_words(item)
        out.append((_uid(item), str(item.notes or ''), own_theme(item) or '',
                    json.dumps(own, sort_keys=True, default=str)))
    return tuple(out)


def forget():
    """A different service was opened: nothing before this can be undone."""
    _history['undo'].clear()
    _history['redo'].clear()


@contextmanager
def step(label):
    """Everything changed in the service inside this block is one step for Undo."""
    manager = _manager()
    if _history['depth']:  # part of a bigger step
        yield
        return
    before, was = _snapshot(manager), _signature(manager)
    _history['depth'] += 1
    try:
        yield
    finally:
        _history['depth'] -= 1
        now = _signature(manager)
        if now != was:
            _history['undo'].append({'label': label, 'before': before, 'was': was,
                                     'after': _snapshot(manager), 'now': now})
            del _history['undo'][:-MAX_UNDO]
            _history['redo'].clear()


def _put_back(manager, snapshot):
    current = {_uid(entry['service_item']): entry['service_item'] for entry in manager.service_items}
    entries, passages, redrawn = [], [], []
    for entry, item, state in snapshot:
        newer = current.get(_uid(item))
        if newer is not None and newer is not item:
            item = newer  # the song's words were edited since: keep them
        entry['service_item'] = item
        item.notes = state['notes']
        if hasattr(item, 'timed_slide_interval'):
            item.timed_slide_interval = state['interval']
        if own_theme(item) != state['theme']:
            set_theme(item, state['theme'])
            redrawn.append(item)
        if song_edit.item_words(item) != state['words']:
            song_edit.set_words(item, state['words'])
            redrawn.append(item)
        if 'cue' in state and (item.title, item.data_string[CUE_KEY]) != (state['title'], state['cue']):
            item.title, item.data_string[CUE_KEY] = state['title'], dict(state['cue'])
            fill_cue(item)
            redrawn.append(item)
        if 'bible' in state and item.data_string.get(bible_look.DATA_KEY) != state['bible']:
            item.data_string[bible_look.DATA_KEY] = copy.deepcopy(state['bible'])
            item.title, item.raw_footer, item.footer_html = state['title'], list(state['footer']), ''
            bible_look.use_look(item, state['bible'].get('look_name'))
            passages.append(item)
        entries.append(entry)
    manager.service_items[:] = entries
    if passages:
        bible_look.refresh_items(passages)
    changed(manager)
    for item in redrawn:
        show_again(item)


def _undo_or_redo(source, target, look, check):
    manager = _manager()
    if not _history[source]:
        raise ValueError('there is nothing to ' + source)
    done = _history[source][-1]
    if _signature(manager) != done[check]:
        forget()
        raise ValueError('the service was changed in OpenLP since then, so ALLive can\'t ' + source + ' safely')
    _history['depth'] += 1  # putting things back is not a new step
    try:
        _put_back(manager, done[look])
    finally:
        _history['depth'] -= 1
    _history[source].pop()
    _history[target].append(done)
    return done['label']


def undo():
    return _undo_or_redo('undo', 'redo', 'before', 'now')


def redo():
    return _undo_or_redo('redo', 'undo', 'after', 'was')


def history():
    """What Undo and Redo would do now: {'undo': 'Remove 2 items' or None, 'redo': …}."""
    return {name: (_history[name][-1]['label'] if _history[name] else None) for name in ('undo', 'redo')}


# ----- small helpers ------------------------------------------------------------------------------------------------

def changed(manager, index=-1):
    """The service list was changed: OpenLP's own panel and every remote screen show it."""
    if not manager.service_items:
        index = -1
    try:
        manager.repaint_service_list(index, -1)
    except Exception:
        log.debug('Sunday Prep: service list not repainted', exc_info=True)
    manager.set_modified()
    manager.servicemanager_changed.emit()


def _redraw(item):
    try:
        item._clear_slides_cache()
    except Exception:
        pass


def shown_title(item):
    """The name in the flow: the operator's own ("Shown as: …"), or OpenLP's."""
    own = _api().mark_of(item.notes, 'name')
    if own:
        return own
    try:
        return str(item.get_display_title())
    except Exception:
        return str(getattr(item, 'title', '') or 'item')


def is_cue(item):
    return isinstance(getattr(item, 'data_string', None), dict) and bool(item.data_string.get(CUE_KEY))


def _count(n, what='item'):
    return f'{n} {what}' + ('' if n == 1 else 's')


def _what(items):
    return f'“{shown_title(items[0])}”' if len(items) == 1 else _count(len(items))


# ----- the service as rows: ('head', break) and ('item', entry) -------------------------------------------------------

def to_rows(entries):
    rows = []
    for entry in entries:
        brk = _api().section_of(entry['service_item'].notes)
        if brk is not None:
            rows.append(('head', dict(brk, over=_uid(entry['service_item']))))
        rows.append(('item', entry))
    return rows


def from_rows(rows):
    """(entries, names of headings that had nothing left under them). Puts each heading on the item now under it."""
    api = _api()
    entries, lost, pending = [], [], None
    for kind, value in rows:
        if kind == 'head':
            if pending is not None:
                lost.append(pending['title'])
            pending = value
            continue
        item = value['service_item']
        if pending is not None:
            new = api.notes_with_section(item.notes, pending['title'], pending['time'], pending['who'])
        else:
            new = api.notes_without_section(item.notes)
        if new != (item.notes or ''):
            item.notes = new
        pending = None
        entries.append(value)
    if pending is not None:
        lost.append(pending['title'])
    return entries, lost


def _row_of(rows, item_id, under=False):
    """Where to put something before this item: above its section heading, or (under) between heading and item."""
    for index, (kind, value) in enumerate(rows):
        if kind == 'item' and _uid(value['service_item']) == str(item_id):
            if not under and index and rows[index - 1][0] == 'head':
                return index - 1
            return index
    return len(rows)


def _split(rows, ids):
    """(rows without these items, these items' rows in service order)"""
    ids = {str(i) for i in ids}
    kept, taken = [], []
    for row in rows:
        (taken if row[0] == 'item' and _uid(row[1]['service_item']) in ids else kept).append(row)
    return kept, taken


def _write(manager, rows, index=-1):
    entries, lost = from_rows(rows)
    manager.service_items[:] = entries
    changed(manager, index)
    return lost


def _items(ids):
    ids = {str(i) for i in ids}
    return [e['service_item'] for e in _manager().service_items if _uid(e['service_item']) in ids]


# ----- moving, removing, duplicating ------------------------------------------------------------------------------

def move(ids, before=None, under=False):
    """Move these items (kept in their order) to just before another item, or to the end. Section headings stay."""
    manager = _manager()
    ids = [str(i) for i in ids]
    items = _items(ids)
    if not items:
        raise ValueError('those items aren\'t in the service any more')
    rows = to_rows(manager.service_items)
    before = str(before) if before else None
    # the target may be one of the moved items: then the first item after it that stays is the place
    if before in ids:
        order = [_uid(e['service_item']) for e in manager.service_items]
        before = next((i for i in order[order.index(before):] if i not in ids), None)
        under = False
    with step('Move ' + _what(items)):
        kept, taken = _split(rows, ids)
        at = _row_of(kept, before, under) if before else len(kept)
        lost = _write(manager, kept[:at] + taken + kept[at:])
    return {'moved': len(taken), 'lost': lost}


def nudge(ids, by):
    """Move these items one place up (-1) or down (1), across section headings one step at a time."""
    manager = _manager()
    ids = {str(i) for i in ids}
    items = _items(ids)
    if not items:
        raise ValueError('those items aren\'t in the service any more')
    rows = to_rows(manager.service_items)
    positions = [i for i, row in enumerate(rows) if row[0] == 'item' and _uid(row[1]['service_item']) in ids]
    kept, taken = _split(rows, ids)
    if by < 0:
        at = positions[0] - 1
    else:
        at = positions[-1] - len(taken) + 2
    if at < 0 or at > len(kept):
        return {'moved': 0, 'lost': []}
    if at == 0 and kept and kept[0][0] == 'head':
        return {'moved': 0, 'lost': []}  # already first: nothing goes above the first heading by a nudge
    with step('Move ' + _what(items)):
        lost = _write(manager, kept[:at] + taken + kept[at:])
    return {'moved': len(taken), 'lost': lost}


def _section_span(rows, item_id):
    """(start, end) rows of the section this item is in, heading included."""
    at = next((i for i, row in enumerate(rows)
               if row[0] == 'item' and _uid(row[1]['service_item']) == str(item_id)), None)
    if at is None:
        raise ValueError('that section isn\'t in the service any more')
    start = at
    while start > 0 and rows[start][0] != 'head':
        start -= 1
    end = at + 1
    while end < len(rows) and rows[end][0] != 'head':
        end += 1
    return start, end


def move_section(item_id, before=None, by=None):
    """Move the section this item is in, heading and all: before another item's section, to the end, or by -1 / 1."""
    manager = _manager()
    rows = to_rows(manager.service_items)
    if not any(kind == 'head' for kind, _ in rows):
        raise ValueError('name the sections first (Sections…), then they can be moved')
    start, end = _section_span(rows, item_id)
    block, rest = rows[start:end], rows[:start] + rows[end:]
    name = block[0][1]['title'] if block[0][0] == 'head' else 'the items before the first section'
    if by is not None:
        starts = [i for i, row in enumerate(rest) if row[0] == 'head' or i == 0] + [len(rest)]
        starts = sorted(set(starts))
        here = starts.index(start) if start in starts else 0
        at = starts[max(0, min(len(starts) - 1, here + (1 if by > 0 else -1)))]
    elif before:
        inside = {_uid(v['service_item']) for k, v in block if k == 'item'}
        if str(before) in inside:
            return {'moved': 0, 'lost': []}
        at = _section_span(rest, before)[0]
    else:
        at = len(rest)
    if at == start:
        return {'moved': 0, 'lost': []}
    with step(f'Move the section “{name}”'):
        lost = _write(manager, rest[:at] + block + rest[at:])
    return {'moved': len([1 for k, _ in block if k == 'item']), 'lost': lost, 'section': name}


def remove(ids):
    """Take these items out of the service. A heading stays for the items left under it."""
    manager = _manager()
    items = _items(ids)
    if not items:
        raise ValueError('those items aren\'t in the service any more')
    rows = to_rows(manager.service_items)
    index = next(i for i, e in enumerate(manager.service_items) if e['service_item'] is items[0])
    with step('Remove ' + _what(items)):
        kept, taken = _split(rows, ids)
        lost = _write(manager, kept, max(index - 1, 0))
    return {'removed': len(taken), 'lost': lost}


def remove_section(item_id):
    """Take a whole section out: its heading and everything under it."""
    manager = _manager()
    rows = to_rows(manager.service_items)
    start, end = _section_span(rows, item_id)
    name = rows[start][1]['title'] if rows[start][0] == 'head' else 'the items before the first section'
    with step(f'Remove the section “{name}”'):
        _write(manager, rows[:start] + rows[end:])
    return {'removed': len([1 for k, _ in rows[start:end] if k == 'item']), 'section': name, 'lost': []}


def copy_item(item):
    """A second, separate item with the same slides, notes and settings."""
    new = copy.copy(item)
    for name in ('slides', 'data_string', 'metadata', 'raw_footer', 'capabilities', 'background_audio'):
        value = getattr(item, name, None)
        if isinstance(value, (list, dict)):
            try:
                setattr(new, name, copy.deepcopy(value))
            except Exception:
                setattr(new, name, copy.copy(value))
    for name in ('_rendered_slides', '_display_slides', '_print_slides'):
        if hasattr(new, name):
            setattr(new, name, None)
    if hasattr(new, '_creating_slides'):
        new._creating_slides = False
    new._new_item()  # its own id
    return new


def _insert(manager, items, index):
    """Put ready-made items in the service at an index (as OpenLP's own add does), without its drag state."""
    expand = bool(_api()._registry().get('settings').value('advanced/expand service item'))
    entries = []
    for item in items:
        item.from_service = True
        entries.append({'service_item': item, 'order': 0, 'expanded': expand, 'selected': False})
    manager.service_items[index:index] = entries
    changed(manager, index)


def duplicate(ids):
    """A copy of each item, straight after the last of them (the copies carry no section heading)."""
    manager = _manager()
    items = _items(ids)
    if not items:
        raise ValueError('those items aren\'t in the service any more')
    last = max(i for i, e in enumerate(manager.service_items) if e['service_item'] in items)
    copies = []
    for item in items:
        new = copy_item(item)
        new.notes = _api().notes_without_section(new.notes)
        copies.append(new)
    with step('Duplicate ' + _what(items)):
        _insert(manager, copies, last + 1)
    return {'ids': [_uid(i) for i in copies]}


# ----- where new things go ----------------------------------------------------------------------------------------

_queue = {'anchor': None, 'added': []}


def place_index(where):
    """
    The position for something new: 'next' (after the live item), 'end', 'at:3', 'after:<id>', 'before:<id>' or
    'under:<id>' (first in that item's section). -1 is the end.

    Adding several things "next" (or after the same item) one by one keeps them in the order they were added: each
    goes after the ones already queued there, not in front of them.
    """
    api, manager = _api(), _manager()
    items = [_uid(e['service_item']) for e in manager.service_items]
    where = str(where or 'next')
    if where.startswith('at:'):
        return min(max(0, int(where[3:])), len(items))
    if where.startswith(('before:', 'under:')):
        item_id = where.split(':', 1)[1]
        return items.index(item_id) if item_id in items else -1
    if where in ('next', 'now'):
        live = api._live_index()
        if live < 0:
            return -1
        anchor = items[live]
    elif where.startswith('after:'):
        anchor = where[6:]
        if anchor not in items:
            return -1
    else:
        return -1
    if _queue['anchor'] != anchor or where == 'now':
        _queue['anchor'], _queue['added'] = anchor, []
    index = items.index(anchor) + 1
    while index < len(items) and items[index] in _queue['added']:
        index += 1
    return index


def added(ids, where):
    """Remember what was just queued after an item, so the next one goes after it (place_index). 'under:' also takes
    the section heading for the new item."""
    if where in ('next', 'now') or str(where).startswith('after:'):
        _queue['added'].extend(ids)
    if str(where).startswith('under:'):
        _take_heading(str(where).split(':', 1)[1], ids)


def _take_heading(from_id, ids):
    api = _api()
    _, old = api._find(from_id)
    _, first = api._find(ids[0]) if ids else (-1, None)
    brk = api.section_of(old.notes) if old is not None else None
    if brk is None or first is None:
        return
    old.notes = api.notes_without_section(old.notes)
    first.notes = api.notes_with_section(first.notes, brk['title'], brk['time'], brk['who'])
    changed(_manager())


def add_items(add, where, label):
    """Run add(position), which puts things in the service; returns the new items' ids, in service order."""
    manager = _manager()
    before = {_uid(e['service_item']) for e in manager.service_items}
    with step(label):
        add(place_index(where))
        new = [_uid(e['service_item']) for e in manager.service_items if _uid(e['service_item']) not in before]
        added(new, where)
    return new


# ----- parts without slides ---------------------------------------------------------------------------------------

def make_cue(title, show=False):
    """An item for a part with nothing to project (prayer, offering, greeting): a plain slide of the service theme,
    with the title on it if ``show``."""
    from openlp.core.lib.serviceitem import ItemCapabilities, ServiceItem
    plugin = _api()._registry().get('plugin_manager').get_plugin_by_name('custom')
    item = ServiceItem(plugin)
    item.name = 'custom'
    item.add_icon()
    item.title = title
    for capability in (ItemCapabilities.CanPreview, ItemCapabilities.CanEditTitle, ItemCapabilities.CanSoftBreak):
        item.add_capability(capability)
    item.data_string = {CUE_KEY: {'show': bool(show)}}
    fill_cue(item)
    return item


def fill_cue(item):
    was = item.unique_identifier
    item.slides = []
    item.add_from_text(item.title if item.data_string[CUE_KEY].get('show') else ' ')
    if was:
        item.unique_identifier = was  # adding a slide gives an item a new id: it is still the same item
    _redraw(item)


def add_cue(title, where='next', show=False, minutes=None, notes='', words=''):
    api = _api()
    title = ' '.join(str(title or '').split())[:120]
    if not title:
        raise ValueError('type what this part is, e.g. Prayer')
    item = make_cue(title, show)
    item.notes = speaker.with_words(api.notes_with_user(item.notes, notes), words)
    if minutes:
        item.notes = api.notes_with_mark(item.notes, 'minutes', f'{_minutes(minutes)} min')
    manager = _manager()

    def add(position):
        _insert(manager, [item], position if position >= 0 else len(manager.service_items))
    new = add_items(add, where, f'Add “{title}”')
    return {'ids': new}


# ----- one item's own settings ------------------------------------------------------------------------------------

def _minutes(value):
    try:
        return max(0, min(MAX_MINUTES, int(round(float(value)))))
    except (TypeError, ValueError):
        raise ValueError('the length must be a number of minutes')


def _one(item_id):
    index, item = _api()._find(item_id)
    if item is None:
        raise ValueError('that item isn\'t in the service any more')
    return index, item


def change(item_id, fields):
    """Rename an item in the flow (title), its notes, the words for the MC or speaker, planned minutes, or its own
    theme. Only what is given changes."""
    api = _api()
    index, item = _one(item_id)
    name = shown_title(item)
    redraw = False
    with step(f'Change “{name}”'):
        if 'title' in fields:
            title = ' '.join(str(fields.get('title') or '').split())[:120]
            if is_cue(item):
                if not title:
                    raise ValueError('this part needs a name')
                item.title = title
                item.notes = api.notes_with_mark(item.notes, 'name', '')
                redraw = bool(item.data_string[CUE_KEY].get('show'))
            else:
                own = '' if title == str(item.get_display_title()) else title
                item.notes = api.notes_with_mark(item.notes, 'name', own)
        if 'show' in fields and is_cue(item):
            item.data_string[CUE_KEY] = {'show': bool(fields['show'])}
            redraw = True
        if 'notes' in fields:
            item.notes = api.notes_with_user(item.notes, fields.get('notes'))
        if 'speaker' in fields:
            item.notes = speaker.with_words(item.notes, fields.get('speaker'))
        if 'minutes' in fields:
            minutes = _minutes(fields.get('minutes') or 0)
            item.notes = api.notes_with_mark(item.notes, 'minutes', f'{minutes} min' if minutes else '')
        if 'theme' in fields:
            set_theme(item, fields.get('theme') or None)
        if redraw:
            fill_cue(item)
        changed(_manager(), index)
    if redraw or 'theme' in fields:
        show_again(item)
    return {'id': str(item_id)}


def set_theme(item, theme):
    """A theme for this item alone, whatever OpenLP's theme level is (None: like the rest of the service)."""
    from openlp.core.lib.serviceitem import ItemCapabilities
    if not item.is_text() or bible_look.is_ours(item):
        raise ValueError('only songs and slides with words can have their own theme')
    if theme is not None and theme not in _api()._registry().get('theme_manager').get_theme_names():
        raise ValueError('there is no theme called ' + str(theme))
    if theme is None:
        if ItemCapabilities.ProvidesOwnTheme in item.capabilities:
            item.capabilities.remove(ItemCapabilities.ProvidesOwnTheme)
        item.theme = None
    else:
        item.theme = theme
        if ItemCapabilities.ProvidesOwnTheme not in item.capabilities:
            item.add_capability(ItemCapabilities.ProvidesOwnTheme)
    _redraw(item)


def own_theme(item):
    if bible_look.is_ours(item) or not getattr(item, 'capabilities', None):
        return None
    from openlp.core.lib.serviceitem import ItemCapabilities
    if ItemCapabilities.ProvidesOwnTheme not in item.capabilities:
        return None
    return str(item.theme or '') or None


def show_again(item):
    """If this item is on the projector, show it as it is now."""
    live = _api()._registry().get('live_controller')
    current = getattr(live, 'service_item', None)
    if current is not None and _uid(current) == _uid(item):
        try:
            live.refresh_service_item(item)
        except Exception:
            log.exception('Sunday Prep: the live item was not redrawn')


def replace_item(old, new):
    """Put a newly made item in the place of an old one: same id, notes, place, and own theme."""
    from openlp.core.lib.serviceitem import ItemCapabilities
    manager = _manager()
    theme, wanted = new.theme, own_theme(old)
    new.merge(old)  # its notes; OpenLP also copies the old theme, and then gives the item a new id
    new.unique_identifier = old.unique_identifier
    new.theme = wanted or theme
    if wanted and ItemCapabilities.ProvidesOwnTheme not in new.capabilities:
        new.add_capability(ItemCapabilities.ProvidesOwnTheme)
    new.from_service = True
    for index, entry in enumerate(manager.service_items):
        if entry['service_item'] is old:
            entry['service_item'] = new
            changed(manager, index)
    _api()._registry().get('live_controller').replace_service_manager_item(new)


# ----- items from another service ---------------------------------------------------------------------------------

def file_id(path):
    """A name for a service file that stays the same however the list of files is sorted."""
    return hashlib.md5(str(path).encode('utf-8')).hexdigest()[:12]


def service_file(wanted):
    from .control import recent_services
    return next((p for p in recent_services() if file_id(p) == str(wanted)), None)


def _read_service(path):
    """(items as saved, format version) of a service file, without opening it."""
    from openlp.core.common.json import OpenLPJSONDecoder
    try:
        with zipfile.ZipFile(str(path)) as archive:
            name = next((n for n in archive.namelist() if n.endswith('.osj')), None)
            if name is None:
                raise ValueError('that isn\'t an OpenLP service')
            data = json.loads(archive.read(name), cls=OpenLPJSONDecoder)
    except (OSError, zipfile.BadZipFile, KeyError):
        raise ValueError('that service couldn\'t be read')
    version, lite = 2, False
    for entry in data:
        if 'openlp_core' in entry:
            version = entry['openlp_core'].get('openlp-servicefile-version', 2) or 2
            lite = bool(entry['openlp_core'].get('lite-service'))
    return [entry for entry in data if 'serviceitem' in entry], version, lite


KINDS = {'songs': 'song', 'bibles': 'bible', 'custom': 'custom', 'images': 'images', 'media': 'video',
         'presentations': 'presentation'}


def look_inside(wanted):
    """What is in another service: [{index, title, kind, section}]."""
    api = _api()
    path = service_file(wanted)
    if path is None:
        raise ValueError('that service isn\'t there any more')
    out = []
    for index, entry in enumerate(_read_service(path)[0]):
        header = entry['serviceitem'].get('header', {})
        notes = header.get('notes', '')
        title = api.mark_of(notes, 'name') or str(header.get('title') or '')
        slides = entry['serviceitem'].get('data') or []
        if header.get('name') in ('media', 'presentations') and len(slides) == 1 and isinstance(slides[0], dict):
            title = api.mark_of(notes, 'name') or str(slides[0].get('title') or title)
        data = header.get('data')
        kind = 'cue' if isinstance(data, dict) and data.get(CUE_KEY) else KINDS.get(header.get('name'), 'other')
        out.append({'index': index, 'title': title, 'kind': kind, 'section': api.section_of(notes)})
    return {'name': path.name, 'items': out}


def copy_from(wanted, indexes, where='end', sections=True):
    """Bring items (and their pictures and videos) from another service into this one."""
    from openlp.core.lib.serviceitem import ItemCapabilities, ServiceItem
    api, manager = _api(), _manager()
    path = service_file(wanted)
    if path is None:
        raise ValueError('that service isn\'t there any more')
    entries, version, lite = _read_service(path)
    chosen = [entries[i] for i in sorted(set(int(i) for i in indexes)) if 0 <= int(i) < len(entries)]
    if not chosen:
        raise ValueError('choose what to copy')
    if not lite:
        with zipfile.ZipFile(str(path)) as archive:
            folder = Path(str(manager.service_path))
            for info in archive.infolist():
                if info.filename.endswith('.osj'):
                    continue
                if version < 3:
                    info.filename = Path(info.filename.replace('\\', '/')).name
                if not (folder / info.filename).exists():
                    archive.extract(info, str(folder))
    items, failed = [], 0
    for entry in chosen:
        try:
            item = ServiceItem()
            if lite:
                item.set_from_service(entry, version=version)
            else:
                item.set_from_service(entry, manager.service_path, version)
            item.validate_item(manager.suffixes)
            if item.is_capable(ItemCapabilities.OnLoadUpdate):
                item = api._registry().get(item.name).service_load(item) or item
            if not sections:
                item.notes = api.notes_without_section(item.notes)
            items.append(item)
        except Exception:
            log.exception('Sunday Prep: an item could not be copied from %s', path.name)
            failed += 1
    if not items:
        raise ValueError('those items couldn\'t be read')

    def add(position):
        _insert(manager, items, position if position >= 0 else len(manager.service_items))
    new = add_items(add, where, f'Copy {_count(len(items))} from “{path.stem}”')
    return {'ids': new, 'failed': failed, 'name': path.stem}


# ----- the web route's one entry point ----------------------------------------------------------------------------

def run(data):
    """{'action': …} from the Live screen. Returns what changed, with what Undo and Redo would do now."""
    action = str(data.get('action', ''))
    ids = [str(i) for i in data.get('ids') or []][:500]
    where = str(data.get('where') or 'end')
    if action == 'move':
        result = move(ids, data.get('before'), bool(data.get('under')))
    elif action == 'nudge':
        result = nudge(ids, -1 if int(data.get('by') or 1) < 0 else 1)
    elif action == 'move-section':
        by = data.get('by')
        result = move_section(str(data.get('id')), data.get('before'), int(by) if by is not None else None)
    elif action == 'remove':
        result = remove(ids)
    elif action == 'remove-section':
        result = remove_section(str(data.get('id')))
    elif action == 'duplicate':
        result = duplicate(ids)
    elif action == 'change':
        result = change(str(data.get('id')), data.get('fields') or {})
    elif action == 'cue':
        result = add_cue(data.get('title'), where, bool(data.get('show')), data.get('minutes'), data.get('notes'),
                         data.get('speaker'))
    elif action == 'copy-from':
        result = copy_from(str(data.get('file')), data.get('indexes') or [], where, data.get('sections', True))
    elif action == 'undo':
        result = {'undone': undo()}
    elif action == 'redo':
        result = {'redone': redo()}
    else:
        raise ValueError('ALLive doesn\'t know how to ' + (action or 'do that'))
    return dict(result, history=history())
