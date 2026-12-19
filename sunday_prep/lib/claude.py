"""
Stage 3: Claude features for the Live screen.

    * Ask Claude:        a volunteer asks how to do something; Claude answers from the cheat sheet and the open service
    * Set list:          paste the worship leader's list; Claude finds each song in the library (typos, nicknames)
    * Photo -> song:     a photo of a lyric or chord sheet becomes a song, checked and saved like "Add song from text"
    * Khmer draft:       a first Khmer translation of a library song, for a Khmer speaker to check and fix

The API key lives only in OpenLP's settings on this Mac (Tools > Sunday Prep > Claude API key...). The browser never
sees it: the Live screen asks OpenLP, and OpenLP asks Claude.

This runs inside OpenLP's own bundled Python, where extra packages can't be installed, so it talks to the Claude API
over HTTPS with the `requests` library OpenLP already ships with (the Anthropic SDK isn't available there).
"""
import base64
import json
import logging
import os
import re
import threading
import time
from collections import deque
from pathlib import Path

log = logging.getLogger(__name__)

API_URL = os.environ.get('SUNDAY_PREP_CLAUDE_URL', 'https://api.anthropic.com/v1/messages')  # (tests use a stand-in)
MODEL = 'claude-opus-5-5'
API_VERSION = '2026-10-21'
FALLBACK_BETA = 'server-side-fallback-2026-07-01'
HELP_FILE = Path(__file__).resolve().parent.parent / 'help' / 'OPERATOR-cheat-sheet.md'
MAX_IMAGE_BYTES = 5 * 1024 * 1024
# The Live screen can be opened by anyone on the church Wi-Fi (when OpenLP's remote password is off), so cap how often
# Claude is asked: a stuck page, a curious visitor or a script can't run up the bill.
LIMIT_CALLS, LIMIT_SECONDS = 40, 600
_recent = deque()
_recent_lock = threading.Lock()
IMAGE_TYPES = {'image/jpeg', 'image/png', 'image/gif', 'image/webp'}


class ClaudeError(Exception):
    """Something to tell the volunteer in plain words."""


def _key_problem(key):
    if not key:
        return 'Claude isn\'t set up yet: in OpenLP choose Tools > Sunday Prep > Claude API key...'
    return None


def _count_call(now=None):
    now = time.time() if now is None else now
    with _recent_lock:
        while _recent and now - _recent[0] > LIMIT_SECONDS:
            _recent.popleft()
        if len(_recent) >= LIMIT_CALLS:
            raise ClaudeError('Claude has been asked a lot in the last few minutes. Try again in a little while.')
        _recent.append(now)


def call(key, system, content, effort='low', schema=None, max_tokens=16000, session=None):
    """One request to Claude. Returns the text (or the parsed JSON when a schema is given)."""
    problem = _key_problem(key)
    if problem:
        raise ClaudeError(problem)
    _count_call()
    import requests
    session = session or requests
    output_config = {'effort': effort}
    if schema is not None:
        output_config['format'] = {'type': 'json_schema', 'schema': schema}
    body = {
        'model': MODEL,
        'max_tokens': max_tokens,
        'system': system,
        'messages': [{'role': 'user', 'content': content}],
        'output_config': output_config,
        # If Claude Opus 5.5's safety check declines a request by mistake, the API retries it on another model
        'fallbacks': 'default',
    }
    headers = {'x-api-key': key, 'anthropic-version': API_VERSION, 'anthropic-beta': FALLBACK_BETA,
               'content-type': 'application/json'}
    response = None
    for attempt in range(3):
        try:
            response = session.post(API_URL, json=body, headers=headers, timeout=180)
        except Exception as error:
            log.warning('Sunday Prep Claude: %s', error)
            if attempt == 2:
                raise ClaudeError('Couldn\'t reach Claude. Is the internet connected?')
            time.sleep(2 * (attempt + 1))
            continue
        if response.status_code in (429, 500, 502, 503, 529) and attempt < 2:
            time.sleep(float(response.headers.get('retry-after', 0) or 0) or 3 * (attempt + 1))
            continue
        break
    status = response.status_code
    if status in (401, 403):
        raise ClaudeError('The Claude API key isn\'t working. Check it in Tools > Sunday Prep > Claude API key...')
    if status == 429:
        raise ClaudeError('Claude is busy (or the account has run out of credit). Try again in a minute.')
    if status >= 500:
        raise ClaudeError('Claude is having problems right now. Try again in a minute.')
    try:
        data = response.json()
    except ValueError:
        raise ClaudeError(f'Claude sent an answer that couldn\'t be read (HTTP {status}).')
    if status != 200:
        message = (data.get('error') or {}).get('message', '') if isinstance(data, dict) else ''
        log.warning('Sunday Prep Claude: HTTP %s %s', status, message)
        raise ClaudeError(f'Claude couldn\'t do that ({message or "HTTP " + str(status)}).')
    stop = data.get('stop_reason')
    if stop == 'refusal':
        raise ClaudeError('Claude declined this one. Try wording it differently, or do it by hand in OpenLP.')
    if stop == 'max_tokens':
        raise ClaudeError('That was too long for one go. Try a shorter piece.')
    text = ''.join(block.get('text', '') for block in data.get('content', []) if block.get('type') == 'text').strip()
    if schema is None:
        return text
    try:
        return json.loads(text)
    except ValueError:
        raise ClaudeError('Claude\'s answer wasn\'t in the expected shape. Try again.')


# ----- Ask Claude -------------------------------------------------------------------------------------------------

ASK_SYSTEM = """You help volunteers run the projector at Abundant Life church, usually during a live service. \
They use OpenLP 3.1 on a 2015 iMac (macOS Big Sur), the "Abundant Life Live" screen in Google Chrome (service flow, \
pre-roll, big live slide, BACK/NEXT, display buttons, ⌘F quick find, Libraries) and the Sunday Prep plugin \
(Tools > Sunday Prep). There's a morning English service and an afternoon bilingual Khmer and English service.

Answer in at most 5 short steps or sentences, in plain words, naming the exact buttons or menus. Most questions \
are urgent, so lead with the fix. Use the cheat sheet and the current service below. If you aren't sure, say so \
and suggest the safe fallback (for example: press Blank, then do it in OpenLP's own window). Don't invent buttons \
or settings."""


def ask(key, question, service_summary=''):
    question = (question or '').strip()
    if not question:
        raise ClaudeError('Type a question first.')
    try:
        cheat_sheet = HELP_FILE.read_text(encoding='utf-8')
    except OSError:
        cheat_sheet = ''
    content = (f'<cheat_sheet>\n{cheat_sheet}\n</cheat_sheet>\n\n<current_service>\n{service_summary}\n'
               f'</current_service>\n\nVolunteer\'s question: {question[:2000]}')
    return call(key, ASK_SYSTEM, content, effort='low')


# ----- Set list -> songs ------------------------------------------------------------------------------------------

SETLIST_SYSTEM = """You match a worship leader's set list (often pasted from a group chat, with typos, keys, \
nicknames, Khmer titles or extra notes) to songs in the church's song library. For each song in the set list, in \
order, give the library id of the matching song, or null if the library doesn't have it. Ignore lines that aren't \
songs (greetings, dates, "offering", names). Only use ids from the library list. If two library songs could match, \
pick the closer title and say so in the note. Keep notes very short, or leave them empty."""

SETLIST_SCHEMA = {
    'type': 'object',
    'properties': {
        'songs': {
            'type': 'array',
            'items': {
                'type': 'object',
                'properties': {
                    'line': {'type': 'string', 'description': 'the song as written in the set list'},
                    'id': {'anyOf': [{'type': 'integer'}, {'type': 'null'}]},
                    'note': {'type': 'string'},
                },
                'required': ['line', 'id', 'note'],
                'additionalProperties': False,
            },
        },
    },
    'required': ['songs'],
    'additionalProperties': False,
}


def match_setlist(key, text, library):
    """library: [(id, title, alternate title)]. Returns [{'line', 'id', 'title', 'note'}] in set-list order."""
    text = (text or '').strip()
    if not text:
        raise ClaudeError('Paste the set list first.')
    if not library:
        raise ClaudeError('The song library is empty (or the Songs plugin is switched off).')
    titles = {int(song_id): title for song_id, title, _ in library}
    listing = '\n'.join(f'{song_id}: {title}' + (f' (also: {alternate})' if alternate else '')
                        for song_id, title, alternate in library)
    content = f'<library>\n{listing}\n</library>\n\n<set_list>\n{text[:4000]}\n</set_list>'
    answer = call(key, SETLIST_SYSTEM, content, effort='low', schema=SETLIST_SCHEMA)
    songs = []
    for entry in answer.get('songs', []):
        song_id = entry.get('id')
        if song_id is not None and int(song_id) not in titles:
            song_id = None  # never trust an id that isn't in the library
        songs.append({'line': str(entry.get('line', '')).strip(), 'id': song_id,
                      'title': titles.get(song_id) if song_id is not None else None,
                      'note': str(entry.get('note', '')).strip()})
    return songs


# ----- Photo -> song ----------------------------------------------------------------------------------------------

PHOTO_SYSTEM = """You turn a photo of a song sheet (lyrics, or a chord chart) into plain lyrics for church \
projection software. Write the song's title on the first line, then a blank line, then each section with a heading \
line on its own ("Verse 1", "Pre-Chorus", "Chorus", "Bridge", "Tag", "Ending"), its lyric lines, and a blank line \
between sections. Leave out chords, keys, tempo, "x2" and repeat instructions, page numbers and anything that \
isn't sung. Write each repeated section out once only. If the sheet shows a CCLI number, writers or a copyright \
line, put them at the very end, each on its own line, starting "CCLI Song #", "Writers:" and "©". Copy the words \
exactly as printed (keep Khmer script as Khmer). If part of the photo can't be read, write [unclear] there. \
Reply with the lyrics only."""


def decode_image(data_uri):
    """'data:image/jpeg;base64,...' -> (media_type, base64 text). Checks type and size."""
    match = re.match(r'^data:(image/[a-z+.-]+);base64,(.+)$', data_uri or '', re.S)
    if not match or match.group(1) not in IMAGE_TYPES:
        raise ClaudeError('That doesn\'t look like a photo (JPEG, PNG, GIF or WebP).')
    data = match.group(2).strip()
    try:
        size = len(base64.b64decode(data, validate=True))
    except ValueError:
        raise ClaudeError('That photo couldn\'t be read.')
    if size > MAX_IMAGE_BYTES:
        raise ClaudeError('That photo is too big (over 5 MB). Take it again or crop it.')
    return match.group(1), data


def photo_to_lyrics(key, data_uri):
    media_type, data = decode_image(data_uri)
    content = [{'type': 'image', 'source': {'type': 'base64', 'media_type': media_type, 'data': data}},
               {'type': 'text', 'text': 'Type out this song sheet as described.'}]
    return call(key, PHOTO_SYSTEM, content, effort='medium')


# ----- Khmer draft ------------------------------------------------------------------------------------------------

KHMER_SYSTEM = """You draft Khmer translations of English worship songs for a bilingual Khmer and English \
church service. Translate each section faithfully and reverently, in natural, simple modern Khmer that a \
congregation can read on a projector, keeping each line short and roughly matching the English line breaks. Keep \
names of God consistent with common Khmer Christian usage (for example ព្រះយេស៊ូវ, ព្រះអម្ចាស់). Keep the section \
headings in English exactly as given ("Verse 1", "Chorus"...). First line: the song title in Khmer, followed by the \
English title in brackets. Then a blank line, then the sections. Reply with the translation only. A Khmer speaker \
will check and correct it before it is used."""


def khmer_draft(key, title, sections):
    """sections: [(heading, text)] in library order. Returns the draft as song text (title + sections)."""
    if not sections:
        raise ClaudeError('That song has no lyrics to translate.')
    english = '\n\n'.join(f'{heading}\n{text}' for heading, text in sections)
    content = f'Song title: {title}\n\n{english}'
    return call(key, KHMER_SYSTEM, content, effort='medium')


TAG_HEADINGS = {'v': 'Verse', 'c': 'Chorus', 'b': 'Bridge', 'p': 'Pre-Chorus', 'i': 'Intro', 'e': 'Ending',
                'o': 'Other'}


def heading(tag):
    """'v1' -> 'Verse 1', 'c1' -> 'Chorus 1'."""
    kind, number = (tag[:1] or 'o').lower(), tag[1:] or '1'
    return f'{TAG_HEADINGS.get(kind, "Verse")} {number}'
