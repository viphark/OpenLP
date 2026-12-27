"""
Band view: the service's songs with their chords, for musicians' phones, tablets and laptops (and a copy to take
home). Chords are kept in the song itself as OpenLP inline chords ("[G]Way maker"), which OpenLP hides on the
projector, so one song serves the screen and the band.

Everything here runs on OpenLP's main thread (live_api.on_main).
"""
import logging
import re

log = logging.getLogger(__name__)

# the click's tempo, a line in the song's comments (so it is synced and backed up with the song): 'Tempo: 72 bpm, 4/4'
TEMPO = re.compile(r'^Tempo: *(\d{2,3}) *bpm, *(\d{1,2}/\d{1,2}) *$', re.M | re.I)
TIMES = ('4/4', '3/4', '2/4', '6/8', '12/8')
URL = re.compile(r'https?://[^\s<>"\']+')
TAG_NAMES = {'v': 'Verse', 'c': 'Chorus', 'b': 'Bridge', 'p': 'Pre-Chorus', 'i': 'Intro', 'e': 'Ending', 'o': 'Other'}


def _registry():
    from openlp.core.common.registry import Registry
    return Registry()


def _songs_manager():
    plugin = _registry().get('plugin_manager').get_plugin_by_name('songs')
    if plugin is None or not plugin.is_active():
        return None
    return plugin.manager


def tag_name(tag):
    """'v1' -> 'Verse 1', 'c1' -> 'Chorus', 'c2' -> 'Chorus 2'"""
    tag = str(tag or '').lower()
    letter, number = tag[:1], tag[1:]
    name = TAG_NAMES.get(letter, 'Verse')
    if number and (letter == 'v' or number != '1'):
        name += ' ' + number
    return name


def song_tempo(comments):
    """{'bpm': 72, 'time': '4/4'} from a song's comments, or None."""
    found = TEMPO.search(str(comments or ''))
    if not found or found.group(2) not in TIMES:
        return None
    return {'bpm': int(found.group(1)), 'time': found.group(2)}


def comments_with_tempo(comments, bpm, time):
    """The comments with this tempo (0: without one). Everything else in them stays."""
    bpm = int(bpm or 0)
    if bpm and not 30 <= bpm <= 300:
        raise ValueError('the tempo must be between 30 and 300')
    if bpm and time not in TIMES:
        raise ValueError('that time signature isn\'t one the click knows')
    lines = [line for line in str(comments or '').splitlines() if not TEMPO.match(line)]
    if bpm:
        lines.append(f'Tempo: {bpm} bpm, {time}')
    return '\n'.join(lines)


def song_chart(song):
    """One song for the band: title, key, sections with chords, the order to play them, and a practice link."""
    from openlp.plugins.songs.lib.openlyricsxml import SongXML
    from .live_api import song_key
    verses = []
    try:
        for attrib, text in SongXML().get_verses(song.lyrics):
            tag = f'{attrib.get("type", "v").lower()}{attrib.get("label", "1")}'
            verses.append({'tag': tag, 'name': tag_name(tag), 'lines': str(text).replace('[---]', '').splitlines()})
    except Exception:
        log.exception('Sunday Prep band: could not read "%s"', song.title)
    tags = [v['tag'] for v in verses]
    order = [t.lower() for t in (song.verse_order or '').split() if t.lower() in tags] or tags
    authors = []
    for author_song in getattr(song, 'authors_songs', None) or []:
        author = getattr(author_song, 'author', None)
        if author is not None and author.display_name and str(author.display_name) not in authors:
            authors.append(str(author.display_name))
    practice = URL.search(str(song.comments or ''))
    return {'id': int(song.id), 'title': str(song.title), 'key': song_key(song.lyrics), 'authors': authors,
            'ccli': str(song.ccli_number or ''), 'copyright': str(song.copyright or ''),
            'tempo': song_tempo(song.comments),
            'has_chords': '[' in ''.join(''.join(v['lines']) for v in verses),
            'practice': practice.group(0).rstrip('.,);') if practice else '', 'sections': verses, 'order': order}


def service_set():
    """The open service for the band: songs with their charts, other items as headings ('Announcements')."""
    from openlp.plugins.songs.lib.db import Song
    from . import band_names
    from .live_api import describe_service
    manager = _songs_manager()
    names = band_names.stored()
    service = _registry().get('service_manager').service_items
    described = {d['id']: d for d in describe_service()}
    items = []
    for entry in service:
        service_item = entry['service_item']
        item_id = str(service_item.unique_identifier)
        info = described.get(item_id, {})
        song = None
        if str(service_item.name) == 'songs' and manager is not None:
            try:
                song = manager.get_object(Song, int(service_item.edit_id))
            except Exception:
                song = None
        if song is not None:
            spoken = band_names.find(song.title, names=names)
            items.append(dict(song_chart(song), item=item_id, kind='song',
                              spoken=band_names.version(spoken) if spoken else ''))
        else:
            items.append({'item': item_id, 'kind': info.get('kind', 'other'), 'title': info.get('title', '')})
    return items


def now():
    """{'item': live item id, 'tag': the verse on screen ('c1')}"""
    live = _registry().get('live_controller')
    item = live.service_item
    if item is None:
        return {'item': None, 'tag': None}
    tag = None
    try:
        frame = item.get_frames()[live.selected_row]
        tag = str(frame.get('verse') or '').lower() or None
    except Exception:
        tag = None
    return {'item': str(item.unique_identifier), 'tag': tag}


def save_chart(song_id, text):
    """Replace a song's words with a chord chart (title and writers stay). Returns the song for the band."""
    from openlp.plugins.songs.lib import clean_song
    from openlp.plugins.songs.lib.db import Song
    from openlp.plugins.songs.lib.openlyricsxml import SongXML
    from .lyrics import parse_lyrics
    manager = _songs_manager()
    if manager is None:
        raise ValueError('the Songs plugin is switched off')
    song = manager.get_object(Song, int(song_id))
    if song is None:
        raise ValueError('that song isn\'t in the library')
    parsed = parse_lyrics(text, title=str(song.title), keep_chords=True)
    if not parsed.verses:
        raise ValueError('no words found in the chart')
    xml = SongXML()
    for tag, verse in parsed.verses:
        xml.add_verse_to_lyrics(tag[0], tag[1:], verse)
    song.lyrics = str(xml.extract_xml(), 'utf-8')
    song.verse_order = ' '.join(parsed.order)
    if parsed.ccli_number and not song.ccli_number:
        song.ccli_number = parsed.ccli_number
    if parsed.copyright and not song.copyright:
        song.copyright = parsed.copyright
    clean_song(manager, song)
    manager.save_object(song)
    try:
        _registry().execute('songs_load_list')
    except Exception:
        pass
    return dict(song_chart(song), notes=list(parsed.notes))


def set_practice_link(song_id, url):
    """Keep a practice recording link (YouTube, Spotify...) in the song's comments."""
    from openlp.plugins.songs.lib.db import Song
    manager = _songs_manager()
    song = manager.get_object(Song, int(song_id)) if manager else None
    if song is None:
        raise ValueError('that song isn\'t in the library')
    url = str(url or '').strip()
    if url and not URL.fullmatch(url):
        raise ValueError('that doesn\'t look like a web link')
    lines = [line for line in str(song.comments or '').splitlines() if not line.startswith('Practice: ')]
    if url:
        lines.append('Practice: ' + url)
    song.comments = '\n'.join(lines)
    manager.save_object(song)
    return song_chart(song)


def set_tempo(song_id, bpm, time):
    """Keep the song's tempo for the Band page's click."""
    from openlp.plugins.songs.lib.db import Song
    manager = _songs_manager()
    song = manager.get_object(Song, int(song_id)) if manager else None
    if song is None:
        raise ValueError('that song isn\'t in the library')
    song.comments = comments_with_tempo(song.comments, bpm, time)
    manager.save_object(song)
    return song_chart(song)
