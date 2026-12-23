/*
 * Abundant Life Live: the Bible window (Libraries → Bible, or ⌘B / Ctrl+B).
 *
 * Pick a version from the Bibles installed in OpenLP, browse the 66 books by Old and New Testament, type a
 * reference ("John 3:16-4:2; Rom 8:28") or search for words, open a chapter to read it like a Bible app, click verses
 * to choose them (in several chapters if you like), and set up the slides (verses per slide, verse numbers, up to
 * three versions stacked or side by side) before adding them. The words on each slide can be changed before or after
 * they are added, a passage in the service can get other verses or another version, and Look… sets the fonts
 * (English and Khmer separately), sizes, colours and background: one usual look, and others saved for some passages.
 */
(() => {
  'use strict';
  const app = window.AbundantLife;
  if (!app) return;
  const { api, post, toast, el, store } = app;
  const $ = (id) => document.getElementById(id);

  // English names by OpenLP's book number, so typing "John" finds the book whatever language the Bible is in
  const ENGLISH = [null, 'Genesis', 'Exodus', 'Leviticus', 'Numbers', 'Deuteronomy', 'Joshua', 'Judges', 'Ruth',
    '1 Samuel', '2 Samuel', '1 Kings', '2 Kings', '1 Chronicles', '2 Chronicles', 'Ezra', 'Nehemiah', 'Esther', 'Job',
    'Psalms', 'Proverbs', 'Ecclesiastes', 'Song of Solomon', 'Isaiah', 'Jeremiah', 'Lamentations', 'Ezekiel', 'Daniel',
    'Hosea', 'Joel', 'Amos', 'Obadiah', 'Jonah', 'Micah', 'Nahum', 'Habakkuk', 'Zephaniah', 'Haggai', 'Zechariah',
    'Malachi', 'Matthew', 'Mark', 'Luke', 'John', 'Acts', 'Romans', '1 Corinthians', '2 Corinthians', 'Galatians',
    'Ephesians', 'Philippians', 'Colossians', '1 Thessalonians', '2 Thessalonians', '1 Timothy', '2 Timothy', 'Titus',
    'Philemon', 'Hebrews', 'James', '1 Peter', '2 Peter', '1 John', '2 John', '3 John', 'Jude', 'Revelation'];
  const SHORT = { jn: 43, jhn: 43, mt: 40, mk: 41, mrk: 41, lk: 42, ps: 19, psa: 19, pss: 19, sos: 22, song: 22,
    jas: 59, phil: 50, php: 50, phm: 57, ez: 26, eze: 26, jdg: 7, jg: 7, rev: 66, ac: 44, ro: 45, gn: 1, ex: 2, dt: 5 };
  const PER_SLIDE = [[0, 'Fit to screen'], [1, '1 verse'], ...[2, 3, 4, 5, 6, 8, 10, 12].map((n) => [n, n + ' verses'])];
  const KM_DIGITS = '០១២៣៤៥៦៧៨៩';
  // for the Look preview when no verses are chosen: the KJV (public domain) and a short Khmer line
  const SAMPLE = { en: [[1, 'In the beginning was the Word, and the Word was with God, and the Word was God.'], [2, 'The same was in the beginning with God.']],
    km: [[1, 'ព្រះអង្គជាពន្លឺនៃពិភពលោក ហើយពន្លឺនោះភ្លឺក្នុងទីងងឹត។'], [2, 'ចូរអរសប្បាយក្នុងព្រះអម្ចាស់ជានិច្ច។']] };
  const RECENT_KEY = 'al-bible-recent';
  const OPTIONS_KEY = 'al-bible-options';

  const bible = {
    open: false, versions: [], version: null, books: [], view: 'books', book: null, chapter: null, data: null,
    // the verses chosen: [{ book, chapter, verses: Set }], in the order they are shown. Opening another chapter starts
    // again, unless "Add from another chapter" is on (keep)
    parts: [], keep: false, anchor: null, chapters: new Map(), words: new Map(), options: readOptions(), query: '', seq: 0,
    look: null, slides: [], edits: null, current: 0, buildSeq: 0, editing: null,
    refText: '', replace: null,  // the reference as the operator wrote it; the passage in the service being changed
  };

  function readOptions() {
    const base = { perSlide: 0, numbers: true, second: '', third: '', layout: '', order: '', reference: '', lines: null, look: '' };
    try { return Object.assign(base, JSON.parse(store.get(OPTIONS_KEY) || '{}')); } catch (e) { return base; }
  }
  // (not while changing one passage in the service: its settings are its own)
  function saveOptions() { if (!bible.replace) store.set(OPTIONS_KEY, JSON.stringify(bible.options)); }
  const squash = (text) => String(text || '').toLowerCase().replace(/[^a-z0-9ក-៿]/g, '');

  // ----- data ------------------------------------------------------------------------------------------------------
  async function loadVersions() {
    const data = await api('/api/sunday-prep/bible/versions');
    bible.versions = data.versions || [];
    const saved = store.get('al-bible-version');
    bible.version = bible.versions.some((v) => v.name === saved) ? saved : data.primary;
    renderVersions();
  }

  async function loadBooks() {
    if (!bible.version) { bible.books = []; return; }
    bible.books = await api('/api/sunday-prep/bible/books?version=' + encodeURIComponent(bible.version));
  }

  async function loadChapter(bookId, chapter, version = bible.version) {
    const key = version + '|' + bookId + '|' + chapter;
    if (!bible.chapters.has(key)) {
      bible.chapters.set(key, api('/api/sunday-prep/bible/chapter?version=' + encodeURIComponent(version) + '&book=' + bookId + '&chapter=' + chapter)
        .catch((e) => { bible.chapters.delete(key); throw e; }));
    }
    return bible.chapters.get(key);
  }

  // ----- the verses chosen, in every version shown -------------------------------------------------------------------
  const extraVersions = (o = bible.options) => [o.second, o.second && o.third !== o.second ? o.third : ''].filter((v) => v && v !== bible.version);
  const wordsOf = (version, part) => bible.words.get(version + '|' + part.book.id + '|' + part.chapter) || null;
  const partHere = () => bible.parts.find((p) => bible.book && p.book.id === bible.book.id && p.chapter === bible.chapter) || null;
  const numbersOf = (part) => {  // only verses this version really has
    const data = wordsOf(bible.version, part);
    return [...part.verses].filter((n) => !data || data.verses.some((v) => v.n === n)).sort((a, b) => a - b);
  };
  const verseTotal = () => bible.parts.reduce((sum, part) => sum + numbersOf(part).length, 0);
  // Get every chapter chosen, in every version (null where a version has no such chapter)
  async function loadWords(parts = bible.parts, versions = [bible.version, ...extraVersions()]) {
    await Promise.all(parts.flatMap((part) => versions.map(async (version) => {
      const key = version + '|' + part.book.id + '|' + part.chapter;
      if (bible.words.get(key)) return;
      try { bible.words.set(key, await loadChapter(part.book.id, part.chapter, version)); } catch (e) { bible.words.set(key, null); }
    })));
  }

  async function loadLook(force) {
    if (!bible.look || force) {
      try { bible.look = await api('/api/sunday-prep/bible/look'); } catch (e) { /* keep the last */ }
    }
    const look = bible.look && bible.look.look;
    if (look) {
      if (!bible.options.layout) bible.options.layout = look.layout;
      if (!bible.options.order) bible.options.order = look.order;
      if (!bible.options.reference) bible.options.reference = look.reference;
      if (bible.options.lines === null) bible.options.lines = !!look.verse_lines;
    }
    return bible.look;
  }
  // a look saved for some passages (Look…), or null for the usual one
  const savedLook = (name) => (name && bible.look && (bible.look.saved || []).find((l) => l.name === name)) || null;
  const usualLook = () => (bible.look && bible.look.look) || { size: 54, color: '#ffffff', align: 'center', valign: 'middle', background: 'theme', bg_color: '#101820', km_digits: true };

  const currentLook = () => (savedLook(bible.options.look) || {}).look || usualLook();

  // ----- finding books and references ----------------------------------------------------------------------------
  // "John 3:16-18", "1 cor 13", "ps 23", "Gen" → { words, chapter, from, to }
  function parse(text) {
    const match = /^\s*((?:[1-3]\s*)?[^\d:]*?)\s*(\d+)?(?:\s*[:.]\s*(\d+)(?:\s*[-–]\s*(\d+))?)?\s*$/.exec(text || '');
    if (!match) return null;
    return { words: squash(match[1]), chapter: match[2] ? +match[2] : null, from: match[3] ? +match[3] : null, to: match[4] ? +match[4] : null };
  }

  function matchBooks(words) {
    if (!words) return [];
    const scored = [];
    for (const book of bible.books) {
      const names = [squash(book.name), squash(ENGLISH[book.id] || '')];
      const plain = names.map((n) => n.replace(/^[1-3]/, ''));
      let score = -1;
      if (names.some((n) => n === words)) score = 0;
      else if (SHORT[words] === book.id) score = 1;
      else if (names.some((n) => n.startsWith(words))) score = 2;
      else if (plain.some((n) => n.startsWith(words))) score = 3;  // "cor" → 1 and 2 Corinthians, "john" → 1-3 John
      if (score >= 0) scored.push([score, book]);
    }
    return scored.sort((a, b) => a[0] - b[0] || a[1].id - b[1].id).map((x) => x[1]).slice(0, 6);
  }

  // ----- drawing ---------------------------------------------------------------------------------------------------
  function renderVersions() {
    const select = $('bible-version');
    // short names (ESV, KSV, KCB…), the full name when hovered
    select.replaceChildren(...bible.versions.map((v) => el('option', { value: v.name, text: v.abbr || v.name, title: v.label })));
    select.value = bible.version || '';
    select.title = labelOf(bible.version);
    if (bible.options.second === bible.version) bible.options.second = '';
    if ([bible.version, bible.options.second].includes(bible.options.third) || !bible.options.second) bible.options.third = '';
    const list = (node, none, without, value) => {
      node.replaceChildren(el('option', { value: '', text: none }),
        ...bible.versions.filter((v) => !without.includes(v.name)).map((v) => el('option', { value: v.name, text: v.abbr || v.name, title: v.label })));
      node.value = value || '';
    };
    list($('bible-second'), 'No second version', [bible.version], bible.options.second);
    list($('bible-third'), 'No third version', [bible.version, bible.options.second], bible.options.third);
    $('bible-third-label').hidden = !bible.options.second || bible.versions.length < 3;
  }

  function bookButton(book) {
    return el('button', { type: 'button', class: 'bb-book', title: book.chapters + ' chapter' + (book.chapters === 1 ? '' : 's'), onclick: () => openBook(book) }, book.name);
  }

  function chapterGrid(book, current) {
    const grid = el('div', { class: 'bb-chapters' });
    for (let n = 1; n <= book.chapters; n += 1) {
      grid.append(el('button', { type: 'button', class: 'bb-ch' + (n === current ? ' sel' : ''), 'aria-label': book.name + ' ' + n, onclick: () => openChapter(book, n) }, String(n)));
    }
    return grid;
  }

  function render() {
    const body = $('bible-body');
    body.replaceChildren();
    $('bible-foot').hidden = bible.view !== 'read';
    $('bible-crumb').replaceChildren();
    if (!bible.versions.length) {
      body.append(el('div', { class: 'bb-empty' },
        el('b', { text: 'There is no Bible on this computer yet.' }),
        el('p', { text: 'Get a free one (King James, World English and others), or add one from a file you are allowed to use.' }),
        el('button', { type: 'button', class: 'bbtn bible-add', onclick: () => $('bible-manage').click() }, 'Add a Bible…')));
      return;
    }
    if (bible.view === 'read') return renderChapter(body);
    if (bible.view === 'chapters' && bible.book) {
      crumbs([{ text: 'Books', onclick: () => showBooks() }, { text: bible.book.name }]);
      body.append(el('h2', { class: 'bb-title', text: bible.book.name }), chapterGrid(bible.book));
      return;
    }
    const query = parse(bible.query);
    const found = query && query.words ? matchBooks(query.words) : [];
    if (bible.query.trim()) {
      const typed = bible.query.trim();
      if (!found.length || /^["“]/.test(typed)) {
        // "John 3:16-4:2; Rom 8:28", or words to look for
        const place = el('div', { class: 'bb-results' }, el('p', { class: 'muted', text: 'Looking…' }));
        body.append(place);
        clearTimeout(bible.findTimer);
        bible.findTimer = setTimeout(() => lookUp(typed, place), 350);
        return;
      }
      if (query.chapter && found[0].chapters >= query.chapter) {
        const book = found[0];
        const label = book.name + ' ' + query.chapter + (query.from ? ':' + query.from + (query.to ? '–' + query.to : '') : '');
        body.append(el('button', { type: 'button', class: 'bb-go', onclick: () => openChapter(book, query.chapter, query.from, query.to) },
          el('span', { text: 'Open ' + label }), el('kbd', { text: 'Enter' })));
      }
      found.forEach((book) => body.append(el('section', { class: 'bb-match' },
        el('h3', {}, el('button', { type: 'button', class: 'bb-link', onclick: () => openBook(book) }, book.name)),
        chapterGrid(book, found[0] === book ? query.chapter : null))));
      if (!query.chapter && typed.length > 2) {
        body.append(el('button', { type: 'button', class: 'bb-words', onclick: (e) => { const place = el('div', { class: 'bb-results' }); e.currentTarget.replaceWith(place); findWords(typed, place); } }, 'Find the words “' + typed + '” in the Bible'));
      }
      return;
    }
    for (const [key, title] of [['old', 'Old Testament'], ['new', 'New Testament'], ['other', 'Other books']]) {
      const books = bible.books.filter((b) => b.testament === key);
      if (books.length) body.append(el('section', { class: 'bb-testament' }, el('h3', { text: title }), el('div', { class: 'bb-books' }, books.map(bookButton))));
    }
  }

  // a reference with several parts, or else words
  async function lookUp(typed, place) {
    if (/\d/.test(typed) && !/^["“]/.test(typed)) {
      const got = await passageOf(typed);
      if (!place.isConnected) return;
      if (got.parts) {
        place.replaceChildren(el('button', { type: 'button', class: 'bb-go', onclick: () => openParts(got.parts) }, el('span', { text: 'Open ' + got.reference }), el('kbd', { text: 'Enter' })));
        return;
      }
      if (/\d\s*[:.]\s*\d/.test(typed)) { place.replaceChildren(el('div', { class: 'bb-empty', text: 'Couldn’t read “' + typed + '”: ' + got.error + '.' })); return; }
    }
    findWords(typed, place);
  }
  async function passageOf(typed, version = bible.version) {
    try { return await api('/api/sunday-prep/bible/passage?version=' + encodeURIComponent(version) + '&text=' + encodeURIComponent(typed)); } catch (e) { return { error: 'OpenLP did not answer' }; }
  }
  async function findWords(typed, place) {
    place.replaceChildren(el('p', { class: 'muted', text: 'Looking…' }));
    let got;
    try { got = await api('/api/sunday-prep/bible/find?version=' + encodeURIComponent(bible.version) + '&text=' + encodeURIComponent(typed)); } catch (e) { got = { verses: [], error: 'OpenLP did not answer' }; }
    if (!place.isConnected) return;
    if (!got.verses.length) {
      place.replaceChildren(el('div', { class: 'bb-empty', text: got.error ? 'Couldn’t search: ' + got.error + '.' : 'No book or verse in ' + abbrOf(bible.version) + ' matches “' + typed + '”. Type a reference (John 3:16), some words, or an exact phrase in "quotes".' }));
      return;
    }
    const words = (got.words || []).map((w) => w.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')).sort((a, b) => b.length - a.length);
    const cutter = words.length ? new RegExp('(' + words.join('|') + ')', 'gi') : null;
    place.replaceChildren(el('p', { class: 'muted', text: (got.count || got.verses.length) + ' verse' + (got.verses.length === 1 ? '' : 's') + (got.more ? ', the first ' + got.verses.length + ' shown' : '') + ' in ' + abbrOf(bible.version) }),
      ...got.verses.map((v) => el('button', { type: 'button', class: 'bb-hit', onclick: () => { const book = bible.books.find((b) => b.id === v.book); if (book) openChapter(book, v.chapter, v.verse); } },
        el('b', { text: v.book_name + ' ' + v.chapter + ':' + v.verse }), el('span', {}, cutter ? v.text.split(cutter).map((part, i) => (i % 2 ? el('mark', { text: part }) : part)) : v.text))));
  }
  // parts from the server ({book: number, …}) as the window keeps them
  const partsFrom = (parts) => parts.map((p) => ({ book: bible.books.find((b) => b.id === p.book), chapter: p.chapter, verses: new Set(p.verses) })).filter((p) => p.book);
  async function openParts(given) {
    const parts = partsFrom(given);
    if (!parts.length) return;
    bible.parts = parts;
    bible.keep = true;  // so that opening the chapter keeps them
    await openChapter(parts[0].book, parts[0].chapter);
    bible.keep = parts.length > 1;
    const first = $('bible-body').querySelector('.bb-verse.sel');
    if (first) first.scrollIntoView({ block: 'center' });
    renderFoot();
  }

  function crumbs(parts) {
    $('bible-crumb').replaceChildren(...parts.flatMap((part, i) => [
      i ? el('span', { class: 'sep', text: '›' }) : null,
      part.onclick ? el('button', { type: 'button', class: 'crumb-link', onclick: part.onclick }, part.text) : el('b', { text: part.text }),
    ].filter(Boolean)));
  }

  function renderChapter(body) {
    const { book, chapter, data } = bible;
    crumbs([{ text: 'Books', onclick: () => showBooks() }, { text: book.name, onclick: () => openBook(book) }, { text: 'Chapter ' + chapter }]);
    if (!data) { body.append(el('div', { class: 'bb-empty', text: 'Loading…' })); return; }
    const chosen = (partHere() || { verses: new Set() }).verses;
    const page = el('article', { class: 'bb-page' },
      el('h2', { class: 'bb-chapter-title', text: book.name + ' ' + chapter }),
      el('p', { class: 'bb-hint muted', text: 'Click verses to choose them (Shift-click for a range). Then choose how the slides look below.' }));
    const text = el('div', { class: 'bb-text', role: 'list' });
    data.verses.forEach((verse) => {
      text.append(el('span', { class: 'bb-verse' + (chosen.has(verse.n) ? ' sel' : ''), role: 'listitem', tabindex: '0', 'data-n': verse.n,
        'aria-pressed': chosen.has(verse.n) ? 'true' : 'false',
        onclick: (e) => pick(verse.n, e.shiftKey), onkeydown: (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); pick(verse.n, e.shiftKey); } } },
      el('sup', { text: String(verse.n) }), verse.text + ' '));
    });
    page.append(text);
    if (data.copyright) page.append(el('p', { class: 'bb-copy muted', text: data.copyright }));
    const prev = previousChapter();
    const next = nextChapter();
    body.append(el('div', { class: 'bb-reader' },
      el('button', { type: 'button', class: 'bb-turn', 'aria-label': prev ? 'Previous chapter: ' + prev.book.name + ' ' + prev.chapter : 'No previous chapter', disabled: !prev, onclick: () => prev && openChapter(prev.book, prev.chapter) }, '‹'),
      page,
      el('button', { type: 'button', class: 'bb-turn', 'aria-label': next ? 'Next chapter: ' + next.book.name + ' ' + next.chapter : 'No next chapter', disabled: !next, onclick: () => next && openChapter(next.book, next.chapter) }, '›')));
    renderFoot();
  }

  function previousChapter() {
    if (bible.chapter > 1) return { book: bible.book, chapter: bible.chapter - 1 };
    const i = bible.books.indexOf(bible.book);
    return i > 0 ? { book: bible.books[i - 1], chapter: bible.books[i - 1].chapters } : null;
  }
  function nextChapter() {
    if (bible.chapter < bible.book.chapters) return { book: bible.book, chapter: bible.chapter + 1 };
    const i = bible.books.indexOf(bible.book);
    return i >= 0 && i < bible.books.length - 1 ? { book: bible.books[i + 1], chapter: 1 } : null;
  }

  // the chosen verses as a reference: "John 1:1–5, 9", "John 3:36–4:2", "John 3:16; Romans 8:28" (as bible_ref.py writes it)
  function reference() {
    const spans = [];
    for (const part of bible.parts) {
      const found = [];
      for (const n of numbersOf(part)) {
        const last = found[found.length - 1];
        if (last && n === last[1] + 1) last[1] = n; else found.push([n, n]);
      }
      if (!found.length) continue;
      const data = wordsOf(bible.version, part);
      const end = data && data.verses.length ? data.verses[data.verses.length - 1].n : Infinity;
      const before = spans[spans.length - 1];
      const last = found[found.length - 1][1];
      if (before && before.book === part.book && part.chapter === before.to + 1 && found.length === 1 && found[0][0] === 1 && before.open) {
        Object.assign(before, { to: part.chapter, last, open: last >= end });
      } else spans.push({ book: part.book, from: part.chapter, to: part.chapter, found, last, open: last >= end });
    }
    let book = null;
    return spans.map((span) => {
      const pieces = span.found.map(([a, b]) => (a === b ? String(a) : a + '–' + b));
      if (span.to !== span.from) pieces[pieces.length - 1] = span.found[span.found.length - 1][0] + '–' + span.to + ':' + span.last;
      const text = (span.book === book ? '' : span.book.name + ' ') + span.from + ':' + pieces.join(', ');
      book = span.book;
      return text;
    }).join('; ');
  }

  const labelOf = (name) => { const v = bible.versions.find((x) => x.name === name); return v ? v.label : name; };
  const abbrOf = (name) => { const v = bible.versions.find((x) => x.name === name); return v ? (v.abbr || v.name) : name; };
  const langOf = (name) => { const v = bible.versions.find((x) => x.name === name); return v && v.lang === 'km' ? 'km' : 'en'; };
  const versionLabel = () => labelOf(bible.version);
  const shownVersions = () => [bible.version].concat(extraVersions().filter((v) => bible.parts.some((p) => wordsOf(v, p))));
  const shownReference = () => bible.refText.trim() || fullReference();  // what goes on the slides
  const fullReference = () => reference() + ' (' + shownVersions().map(abbrOf).join(' · ') + ')';

  // ----- slides: the same text and tags OpenLP keeps, drawn here with the look's HTML -------------------------------
  const escapeText = (text) => String(text || '').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/\{/g, '(').replace(/\}/g, ')');

  // as bible_look.block_text: [[12]] verse numbers, [b] [i] [u] [hl], and the operator's own line breaks
  const FORMATS = { b: 'albd', i: 'alit', u: 'alul', hl: 'alhl' };
  function balanced(text) {
    const open = [];
    const body = text.replace(/\[(\/?)(b|i|u|hl)\]/g, (all, closing, name) => {
      if (!closing) { if (open.includes(name)) return ''; open.push(name); return '[' + name + ']'; }
      if (!open.includes(name)) return '';
      let out = '';
      while (open.length) { const last = open.pop(); out += '[/' + last + ']'; if (last === name) break; }
      return out;
    });
    return body + open.reverse().map((name) => '[/' + name + ']').join('');
  }
  const tidy = (text) => String(text || '').split('\n').map((line) => line.replace(/\s+/g, ' ').trim()).join('\n').replace(/\n{3,}/g, '\n\n').trim();
  function blockRaw(block, look) {
    const lang = block.lang === 'km' ? 'km' : 'en';
    const body = balanced(tidy(block.text)).split('\n').map((line) => line.split(/\[\[(\d{1,3}(?::\d{1,3})?)\]\]/).map((part, i) => {
      if (!(i % 2)) return escapeText(part);
      const n = lang === 'km' && look.km_digits ? part.replace(/\d/g, (d) => KM_DIGITS[+d]) : part;
      return '{aln}' + n + '{/aln}';
    }).join('').replace(/\s*(\{aln\})/g, ' $1').trim()).join('{br}')
      .replace(/\[(\/?)(b|i|u|hl)\]/g, (all, closing, name) => '{' + closing + FORMATS[name] + '}');
    return '{al' + lang + '}' + body + ' {/al' + lang + '}';
  }

  function slideRaw(slide, layout, ref, look) {
    const wrapper = layout === 'side' ? 'albs' : 'alb';
    let body = (slide.blocks || []).filter((b) => String(b.text || '').trim()).map((b) => blockRaw(b, look)).join('');
    if (ref) {
      const line = '{alref}' + escapeText(ref) + '{/alref}';
      body = look.ref_place === 'above' && layout !== 'side' ? line + body : body + line;
    }
    return '{' + wrapper + '}' + body + '{/' + wrapper + '}';
  }

  function toHtml(raw, tags) {
    let html = raw.split('{br}').join('<br>');
    Object.keys(tags || {}).sort((a, b) => b.length - a.length).forEach((name) => {
      html = html.split('{' + name + '}').join(tags[name][0]).split('{/' + name + '}').join(tags[name][1]);
    });
    return html;
  }

  // only the markup our tags make (and simple formatting): anything else becomes plain words
  const ALLOWED = new Set(['DIV', 'SUP', 'SPAN', 'BR', 'B', 'I', 'EM', 'STRONG', 'SUB', 'P', 'U']);
  function sanitize(html) {
    const doc = new DOMParser().parseFromString('<div>' + html + '</div>', 'text/html');
    const clean = (node) => {
      Array.from(node.childNodes).forEach((child) => {
        if (child.nodeType === 3) return;
        if (child.nodeType !== 1 || !ALLOWED.has(child.tagName)) { child.replaceWith(document.createTextNode(child.textContent || '')); return; }
        Array.from(child.attributes).forEach((a) => {
          const value = a.value.toLowerCase();
          if (!['class', 'style', 'lang'].includes(a.name) || value.includes('url(') || value.includes('expression')) child.removeAttribute(a.name);
        });
        clean(child);
      });
    };
    const root = doc.body.firstChild;
    clean(root);
    return root.innerHTML;
  }

  // A 1920×1080 picture of a slide (as the projector draws it), scaled to whatever box it sits in.
  const sizing = typeof ResizeObserver === 'function' ? new ResizeObserver((entries) => {
    entries.forEach((entry) => scaleStage(entry.target));
  }) : null;
  function scaleStage(wrap) {
    const frame = wrap.firstChild;
    if (!frame || !wrap.clientWidth) return;
    frame.style.transform = 'scale(' + (wrap.clientWidth / 1920) + ')';
    if (window.alBibleFit) window.alBibleFit();
  }

  function stage(html, opts = {}) {
    const look = opts.look || currentLook();
    const theme = bible.look && bible.look.theme;
    const wrap = el('div', { class: 'al-stage' + (opts.class ? ' ' + opts.class : '') });
    const frame = el('div', { class: 'al-frame' });
    const area = theme && theme.override ? theme : { x: 10, y: 10, width: 1900, height: 950 };
    const main = el('div', { class: 'al-main' });
    Object.assign(main.style, {
      left: area.x + 'px', top: area.y + 'px', width: area.width + 'px', height: area.height + 'px',
      fontSize: look.size + 'pt', color: look.color, textAlign: look.align === 'justify' ? 'justify' : look.align,
      justifyContent: { top: 'flex-start', middle: 'center', bottom: 'flex-end' }[look.valign] || 'center',
    });
    if (look.background === 'color') frame.style.background = look.bg_color;
    if (look.background === 'image' && look.bg_image) frame.style.background = 'center / cover no-repeat url("/api/sunday-prep/library-picture?w=960&id=' + encodeURIComponent(look.bg_image) + '")';
    main.innerHTML = sanitize(html);
    frame.append(main);
    if (opts.footer) frame.append(el('div', { class: 'al-foot', text: opts.footer }));
    wrap.append(frame);
    if (sizing) sizing.observe(wrap); else setTimeout(() => scaleStage(wrap), 0);
    requestAnimationFrame(() => scaleStage(wrap));
    return wrap;
  }

  function slideHtml(slide, opts = {}) {
    const look = opts.look || currentLook();
    const saved = opts.look ? null : savedLook(bible.options.look);
    const tags = opts.tags || (saved && saved.tags) || (bible.look && bible.look.tags) || {};
    const layout = opts.layout || bible.options.layout || 'stacked';
    const refMode = opts.reference || bible.options.reference || 'footer';
    return toHtml(slideRaw(slide, layout, refMode === 'slide' ? opts.ref : null, look), tags);
  }

  // verses: [{ part, n }], the words of one slide
  function blocksFor(verses, options = bible.options, all = bible.parts) {
    const starts = new Map(all.slice(1).map((part) => [part, numbersOf(part)[0]]));  // another chapter says which: 4:1
    const blocks = [];
    [bible.version, ...extraVersions(options)].forEach((name) => {
      const words = verses.map(({ part, n }) => {
        const data = wordsOf(name, part);
        const verse = data && data.verses.find((v) => v.n === n);
        return verse ? { mark: starts.get(part) === n ? part.chapter + ':' + n : n, text: String(verse.text).replace(/\s+/g, ' ').trim() } : null;
      }).filter(Boolean);
      if (words.length) blocks.push({ lang: langOf(name), text: words.map((v) => (options.numbers ? '[[' + v.mark + ']] ' : '') + v.text).join(options.lines ? '\n' : ' ') });
    });
    const first = options.order || 'en';
    return blocks.sort((a, b) => (a.lang === first ? 0 : 1) - (b.lang === first ? 0 : 1));
  }

  // an invisible full-size slide to try groups of verses on, for "Fit to screen"
  let measurer = null;
  function fits(slide) {
    if (!measurer) {
      measurer = el('div', { class: 'al-measure', 'aria-hidden': 'true' });
      document.body.append(measurer);
    }
    measurer.replaceChildren(stage(slideHtml(slide, { ref: shownReference() })));
    const main = measurer.querySelector('.al-main');
    const block = measurer.querySelector('.al-bible');
    if (block) block.style.fontSize = '';
    return !block || (block.offsetHeight <= main.clientHeight && block.scrollWidth <= main.clientWidth + 1);
  }

  // what decides the words: if any of these change, edited slides no longer match and start again
  const slideKey = () => JSON.stringify([bible.version, extraVersions(), bible.parts.map((p) => [p.book.id, p.chapter, numbersOf(p)]),
    bible.options.perSlide, bible.options.numbers, bible.options.order, !!bible.options.lines]);

  async function buildSlides() {
    const seq = ++bible.buildSeq;
    await loadWords();
    if (seq !== bible.buildSeq) return;
    const verses = bible.parts.flatMap((part) => numbersOf(part).map((n) => ({ part, n })));
    if (!verses.length) { bible.slides = []; return; }
    if (bible.edits && bible.edits.key === slideKey()) { bible.slides = bible.edits.slides; return; }
    bible.edits = null;
    const per = bible.options.perSlide;
    const groups = [];
    if (per > 0) {
      for (let i = 0; i < verses.length; i += per) groups.push(verses.slice(i, i + per));
    } else {
      try { await Promise.race([document.fonts.ready, new Promise((r) => setTimeout(r, 1500))]); } catch (e) { /* fonts load as they can */ }
      if (seq !== bible.buildSeq) return;
      let group = [];
      for (const verse of verses) {
        const trial = group.concat([verse]);
        if (!group.length || fits({ blocks: blocksFor(trial) })) group = trial;
        else { groups.push(group); group = [verse]; }
      }
      if (group.length) groups.push(group);
    }
    if (seq !== bible.buildSeq) return;
    bible.slides = groups.map((g) => ({ blocks: blocksFor(g) }));
  }

  async function renderFoot() {
    await loadWords();
    const total = verseTotal();
    const has = total > 0;
    const { perSlide, numbers, second, layout, order, reference: refMode, lines, look } = bible.options;
    ['bible-now', 'bible-next', 'bible-end', 'bible-edit-open'].forEach((id) => { $(id).disabled = !has; });
    $('bible-clear').hidden = !has;
    $('bible-per-slide').value = String(perSlide);
    $('bible-numbers').checked = numbers;
    $('bible-lines').checked = !!lines;
    $('bible-order').value = order || 'en';
    $('bible-reference').value = refMode || 'footer';
    const saved = (bible.look && bible.look.saved) || [];
    if (look && !savedLook(look)) bible.options.look = '';
    $('bible-look-pick').replaceChildren(el('option', { value: '', text: 'Usual look' }), ...saved.map((l) => el('option', { value: l.name, text: l.name })));
    $('bible-look-pick').value = bible.options.look;
    $('bible-look-label').hidden = !saved.length;
    $('bible-layout').querySelectorAll('button').forEach((b) => b.setAttribute('aria-checked', String(b.dataset.layout === (layout || 'stacked'))));
    const shown = shownVersions();
    $('bible-layout').classList.toggle('off', shown.length < 2);
    $('bible-order').disabled = shown.length < 2;
    $('bible-ref').textContent = has ? fullReference() : 'No verses chosen';
    $('bible-ref-text').placeholder = has ? fullReference() : 'as the Bible says it';
    if ($('bible-ref-text').value !== bible.refText) $('bible-ref-text').value = bible.refText;
    $('bible-keep').hidden = !has;
    $('bible-keep').setAttribute('aria-pressed', String(bible.keep));
    // several chapters: each can be taken out
    $('bible-parts').replaceChildren(...(bible.parts.length > 1 ? bible.parts : []).map((part) => el('span', { class: 'bb-part' },
      el('button', { type: 'button', class: 'bb-part-open', title: 'Open this chapter', onclick: () => { bible.keep = true; openChapter(part.book, part.chapter); } }, part.book.name + ' ' + part.chapter + ':' + short(numbersOf(part))),
      el('button', { type: 'button', 'aria-label': 'Take out ' + part.book.name + ' ' + part.chapter, onclick: () => { bible.parts = bible.parts.filter((p) => p !== part); markVerses(); } }, '×'))));
    const replacing = !!bible.replace;
    const place = app.placeNext ? app.placeNext() : { where: 'next' };
    $('bible-next').textContent = replacing ? 'Put it in the service' : place.where === 'next' ? 'Add after live' : 'Add here';
    $('bible-next').title = replacing ? 'In the place of ' + bible.replace.title : 'Add ' + (place.words || 'after the live item');
    ['bible-now', 'bible-end'].forEach((id) => { $(id).hidden = replacing; });
    $('bible-replacing').hidden = !replacing;
    if (replacing) $('bible-replacing-what').textContent = bible.replace.title;
    await buildSlides();
    const slides = bible.slides;
    const missing = second ? extraVersions().filter((v) => !shown.includes(v)) : [];
    $('bible-count').textContent = !has ? 'Click verses in the chapter above'
      : total + ' verse' + (total === 1 ? '' : 's') + ' → ' + slides.length + ' slide' + (slides.length === 1 ? '' : 's')
        + (bible.edits ? ' · edited' : '') + (missing.length ? ' · ' + missing.map(abbrOf).join(' and ') + (missing.length > 1 ? ' have' : ' has') + ' no ' + bible.parts[0].book.name + ' ' + bible.parts[0].chapter : '');
    if (bible.current >= slides.length) bible.current = 0;
    drawPreview();
  }
  function short(numbers) {
    const out = [];
    numbers.forEach((n) => { const last = out[out.length - 1]; if (last && n === last[1] + 1) last[1] = n; else out.push([n, n]); });
    return out.map(([a, b]) => (a === b ? a : a + '–' + b)).join(', ');
  }

  function drawPreview() {
    const slides = bible.slides;
    const preview = $('bible-preview');
    const strip = $('bible-strip');
    const ref = shownReference();
    const footer = bible.options.reference === 'footer' ? ref : '';
    if (!slides.length) {
      preview.replaceChildren(el('div', { class: 'bb-preview-empty', text: 'Slide preview' }));
      strip.replaceChildren();
      return;
    }
    preview.replaceChildren(stage(slideHtml(slides[bible.current], { ref }), { footer }));
    strip.replaceChildren(...slides.map((slide, i) => el('button', {
      type: 'button', class: 'bb-thumb' + (i === bible.current ? ' sel' : ''), role: 'listitem',
      title: 'Slide ' + (i + 1) + ' · double-click to edit', 'aria-label': 'Slide ' + (i + 1),
      onclick: () => { bible.current = i; drawPreview(); }, ondblclick: () => openEditor(i),
    }, stage(slideHtml(slide, { ref })), el('span', { text: String(i + 1) }))));
    const sel = strip.children[bible.current];
    if (sel) sel.scrollIntoView({ block: 'nearest', inline: 'nearest' });
  }

  // ----- actions ---------------------------------------------------------------------------------------------------
  function showBooks() { bible.view = 'books'; bible.book = null; render(); $('bible-search').focus(); }
  function openBook(book) {
    if (book.chapters === 1) return openChapter(book, 1);  // Obadiah, Jude...: straight to the text
    bible.view = 'chapters'; bible.book = book; render();
  }

  async function openChapter(book, chapter, from, to) {
    const seq = ++bible.seq;
    bible.view = 'read'; bible.book = book; bible.chapter = chapter; bible.data = null;
    if (!bible.keep) { bible.parts = []; bible.refText = ''; }
    bible.anchor = null;
    render();
    try {
      const data = await loadChapter(book.id, chapter);
      if (seq !== bible.seq) return;
      bible.data = data;
      bible.words.set(bible.version + '|' + book.id + '|' + chapter, data);
      bible.current = 0;
      if (from) {
        const last = Math.min(to || from, data.verses.length ? data.verses[data.verses.length - 1].n : from);
        for (let n = from; n <= last; n += 1) choose(n, true);
        bible.anchor = from;
      }
      render();
      const target = $('bible-body').querySelector(from ? '.bb-verse.sel' : '.bb-page');
      if (target) target.scrollIntoView({ block: from ? 'center' : 'start' });
      else $('bible-body').scrollTop = 0;
    } catch (e) {
      if (seq !== bible.seq) return;
      $('bible-body').replaceChildren(el('div', { class: 'bb-empty', text: 'Couldn’t open ' + book.name + ' ' + chapter + ' in ' + versionLabel() + '.' }));
    }
  }

  function choose(n, on) {
    let part = partHere();
    if (!part) {
      if (!on) return;
      part = { book: bible.book, chapter: bible.chapter, verses: new Set() };
      bible.parts.push(part);
    }
    if (on) part.verses.add(n); else part.verses.delete(n);
    if (!part.verses.size) bible.parts = bible.parts.filter((p) => p !== part);
  }
  function pick(n, range) {
    if (range && bible.anchor !== null) {
      const [a, b] = [Math.min(bible.anchor, n), Math.max(bible.anchor, n)];
      bible.data.verses.forEach((v) => { if (v.n >= a && v.n <= b) choose(v.n, true); });
    } else {
      const part = partHere();
      choose(n, !(part && part.verses.has(n)));
      bible.anchor = n;
    }
    markVerses();
  }
  function clearChosen() {
    bible.parts = [];
    bible.keep = false;
    bible.anchor = null;
    bible.edits = null;
    bible.refText = '';
  }

  function markVerses() {
    const chosen = (partHere() || { verses: new Set() }).verses;
    $('bible-body').querySelectorAll('.bb-verse').forEach((node) => {
      const on = chosen.has(+node.dataset.n);
      node.classList.toggle('sel', on);
      node.setAttribute('aria-pressed', on ? 'true' : 'false');
    });
    renderFoot();
  }

  const passageNow = () => ({ version: bible.version, versions: extraVersions(), parts: bible.parts.map((p) => ({ book: p.book.id, chapter: p.chapter, verses: numbersOf(p) })).filter((p) => p.verses.length) });
  async function add(where) {
    if (!verseTotal()) return;
    await buildSlides();
    const passage = passageNow();
    const label = fullReference();
    const buttons = ['bible-now', 'bible-next', 'bible-end'].map($);
    buttons.forEach((b) => { b.disabled = true; });
    const { perSlide, numbers, layout, order, reference: refMode, lines, look } = bible.options;
    const place = app.placeNext ? app.placeNext() : { where: 'next', words: 'after the live item' };
    const replacing = bible.replace;
    try {
      await post('/api/sunday-prep/bible/add', Object.assign({
        where: where === 'next' ? place.where : where, per_slide: perSlide, numbers, layout, order, reference: refMode, reference_text: bible.refText.trim(),
        verse_lines: !!lines, look: look || null, slides: bible.slides, replace: replacing ? replacing.id : null,
      }, passage));
      remember(Object.assign({ label }, passage));
      clearChosen();
      if (app.reloadLive) app.reloadLive(); else app.refreshService();
      const undo = window.AbundantFlow && window.AbundantFlow.undoChoice();
      if (replacing) { toast('“' + replacing.title + '” is now ' + label, undo); close(); return; }
      if (where === 'now') { toast(label + ' is on the projector'); close(); return; }
      toast('Added ' + label + ' ' + (where === 'end' ? 'to the end of the service' : place.words), undo);
      markVerses();
    } catch (e) {
      if (e.message !== 'login') toast('Couldn’t add ' + label + '. Is the Bibles plugin on in OpenLP?');
      buttons.forEach((b) => { b.disabled = false; });
    }
  }

  // ----- editing the words on each slide -------------------------------------------------------------------------
  // In the editor verse numbers are little boxes that can be deleted but not typed into; the text is read back
  // with [[n]] marks where they are, which the server turns into verse-number tags. Lines, bold, italic, underline and
  // the highlight colour are kept as \n and [b] [i] [u] [hl].
  const MARK_TAGS = { b: 'b', i: 'i', u: 'u', hl: 'mark' };
  const MARK_OF = { B: 'b', STRONG: 'b', I: 'i', EM: 'i', U: 'u', MARK: 'hl' };
  function editorFor(block) {
    const box = el('div', { class: 'bp-text', contenteditable: 'true', spellcheck: 'false', lang: block.lang,
      'aria-label': (block.lang === 'km' ? 'Khmer' : 'English') + ' words' });
    const look = usualLook();
    box.style.fontFamily = "'" + (block.lang === 'km' ? look.km_font : look.en_font) + "', " + (block.lang === 'km' ? "'Khmer Sangam MN', 'Khmer MN', sans-serif" : 'system-ui, sans-serif');
    const stack = [box];
    balanced(tidy(block.text)).split(/(\[\[\d{1,3}(?::\d{1,3})?\]\]|\[\/?(?:b|i|u|hl)\]|\n)/).forEach((part) => {
      const into = stack[stack.length - 1];
      const number = /^\[\[(.+)\]\]$/.exec(part);
      const mark = /^\[(\/?)(b|i|u|hl)\]$/.exec(part);
      if (number) into.append(el('sup', { contenteditable: 'false', 'data-n': number[1], text: number[1] }));
      else if (mark && !mark[1]) { const node = document.createElement(MARK_TAGS[mark[2]]); into.append(node); stack.push(node); }
      else if (mark) stack.pop();
      else if (part === '\n') into.append(document.createElement('br'));
      else if (part) into.append(document.createTextNode(part));
    });
    box.addEventListener('paste', (e) => {  // plain words only
      e.preventDefault();
      document.execCommand('insertText', false, (e.clipboardData || window.clipboardData).getData('text/plain'));
    });
    box.addEventListener('keydown', (e) => {
      if (e.key === 'Enter') { e.preventDefault(); if ((e.metaKey || e.ctrlKey) && bible.editing) splitSlide(); else document.execCommand('insertLineBreak'); }
    });
    box.addEventListener('focus', () => { editorBox = box; });
    return box;
  }
  let editorBox = null;  // the box the cursor was in last, for the buttons above the slides

  function readEditor(box) {
    let out = '';
    const walk = (node) => {
      node.childNodes.forEach((child) => {
        if (child.nodeType === 3) out += child.nodeValue.replace(/\s+/g, ' ');
        else if (child.nodeType !== 1) return;
        else if (child.dataset && child.dataset.n) out += ' [[' + child.dataset.n + ']] ';
        else if (child.tagName === 'BR') out += '\n';
        else if (MARK_OF[child.tagName]) { out += '[' + MARK_OF[child.tagName] + ']'; walk(child); out += '[/' + MARK_OF[child.tagName] + ']'; }
        else if (/^(DIV|P)$/.test(child.tagName)) { if (out && !out.endsWith('\n')) out += '\n'; walk(child); }
        else walk(child);
      });
    };
    walk(box);
    return tidy(out.replace(/\u00a0/g, ' ').replace(/\[(b|i|u|hl)\]\[\/\1\]/g, ''));
  }

  function readEditorSlides(keepEmpty) {
    const slides = Array.from($('bible-edit-list').querySelectorAll('.bp-slide')).map((row) => ({
      blocks: Array.from(row.querySelectorAll('.bp-text')).map((box) => ({ lang: box.lang, text: readEditor(box) })).filter((b) => keepEmpty || b.text),
    }));
    return keepEmpty ? slides : slides.filter((slide) => slide.blocks.length);
  }
  // what the editor shows with: the passage's own look, or the one picked for the passage being made
  const editingLook = () => { const saved = savedLook(bible.editing.look); return saved ? { look: saved.look, tags: saved.tags } : { look: usualLook(), tags: bible.look && bible.look.tags }; };

  // Every change to the slides themselves can be undone (typing has its own undo)
  function changeSlides(change, focus) {
    const before = readEditorSlides(true);
    const slides = JSON.parse(JSON.stringify(before));
    const at = change(slides);
    if (at === false) return;
    bible.editing.undo.push(before);
    bible.editing.changed = true;
    drawEditor(slides, focus === undefined ? at : focus);
  }

  function drawEditor(slides, focus) {
    const list = $('bible-edit-list');
    const editing = bible.editing;
    $('bible-edit-undo').disabled = !editing.undo.length;
    const top = list.scrollTop;
    list.replaceChildren(...slides.map((slide, i) => {
      const thumb = el('div', { class: 'bp-thumb' });
      const refresh = () => { if (bible.editing !== editing) return; const { look, tags } = editingLook(); thumb.replaceChildren(stage(slideHtml(readSlide(), { ref: editing.reference, layout: editing.layout, reference: editing.refMode, look, tags }), { look, footer: editing.refMode === 'footer' ? editing.reference : '' })); };
      const blocks = slide.blocks.map((block) => {
        const box = editorFor(block);
        box.addEventListener('input', () => { editing.changed = true; clearTimeout(box.timer); box.timer = setTimeout(refresh, 250); });
        return el('div', { class: 'bp-block' }, el('span', { class: 'bp-lang muted', text: block.lang === 'km' ? 'Khmer' : 'English' }), box);
      });
      const tool = (text, title, action, off) => el('button', { type: 'button', class: 'link-btn small', disabled: off, title, onclick: action }, text);
      const row = el('div', { class: 'bp-slide', 'data-i': i },
        el('div', { class: 'bp-num', text: String(i + 1) }), thumb, el('div', { class: 'bp-blocks' }, blocks),
        el('div', { class: 'bp-tools' },
          tool('↑ Up', 'Move this slide up', () => changeSlides((all) => { all.splice(i - 1, 0, all.splice(i, 1)[0]); return i - 1; }), i === 0),
          tool('↓ Down', 'Move this slide down', () => changeSlides((all) => { all.splice(i + 1, 0, all.splice(i, 1)[0]); return i + 1; }), i === slides.length - 1),
          tool('Duplicate', 'A copy of this slide after it', () => changeSlides((all) => { all.splice(i + 1, 0, JSON.parse(JSON.stringify(all[i]))); return i + 1; })),
          tool('Join with next', 'Put the next slide’s words on this one', () => joinNext(i), i === slides.length - 1),
          tool('Delete slide', 'Take this slide out', () => changeSlides((all) => { all.splice(i, 1); return Math.max(0, i - 1); }), slides.length === 1)));
      const readSlide = () => ({ blocks: Array.from(row.querySelectorAll('.bp-text')).map((box) => ({ lang: box.lang, text: readEditor(box) })) });
      row.refresh = refresh;
      refresh();
      return row;
    }));
    list.scrollTop = top;
    if (focus != null && list.children[focus]) list.children[focus].scrollIntoView({ block: 'nearest' });
  }

  function joinNext(i) {
    changeSlides((slides) => {
      if (!slides[i + 1]) return false;
      const merged = { blocks: [] };
      [slides[i], slides[i + 1]].forEach((slide) => {
        const seen = {};  // two English versions stay two
        slide.blocks.forEach((block) => {
          seen[block.lang] = (seen[block.lang] || 0) + 1;
          const same = merged.blocks.filter((b) => b.lang === block.lang)[seen[block.lang] - 1];
          if (same) same.text = (same.text + ' ' + block.text).trim(); else merged.blocks.push({ lang: block.lang, text: block.text });
        });
      });
      slides.splice(i, 2, merged);
      return i;
    });
  }

  // Cut the slide where the cursor is. With two languages the other one is cut at the same verse.
  function splitSlide() {
    const range = window.getSelection().rangeCount ? window.getSelection().getRangeAt(0) : null;
    const box = editorBox;
    if (!box || !box.isConnected || !range || !box.contains(range.startContainer)) { toast('Click in the words where the next slide should start'); return; }
    const row = box.closest('.bp-slide');
    const i = +row.dataset.i;
    const which = Array.from(row.querySelectorAll('.bp-text')).indexOf(box);
    const head = document.createRange();
    head.selectNodeContents(box);
    head.setEnd(range.startContainer, range.startOffset);
    const tail = document.createRange();
    tail.selectNodeContents(box);
    tail.setStart(range.startContainer, range.startOffset);
    const wrap = (part) => { const node = document.createElement('div'); node.append(part.cloneContents()); return readEditor(node); };
    const [before, after] = [wrap(head), wrap(tail)];
    if (!before || !after) { toast('Click in the middle of the words, where the next slide should start'); return; }
    changeSlides((slides) => {
      const first = slides[i];
      const mark = (/\[\[[\d:]+\]\]/.exec(after) || [])[0];
      const second = { blocks: first.blocks.map((block, n) => {
        if (n === which) { block.text = before; return { lang: block.lang, text: after }; }
        const at = mark ? block.text.indexOf(mark) : -1;
        const rest = at > 0 ? block.text.slice(at) : '';
        if (rest) block.text = block.text.slice(0, at).trim();
        return { lang: block.lang, text: rest };
      }) };
      slides.splice(i + 1, 0, second);
      return i + 1;
    });
  }

  function formatWords(name) {
    const range = window.getSelection().rangeCount ? window.getSelection().getRangeAt(0) : null;
    if (!editorBox || !editorBox.isConnected || !range || range.collapsed || !editorBox.contains(range.commonAncestorContainer)) { toast('Select some words first'); return; }
    if (name === 'hl') {
      const inside = (range.commonAncestorContainer.nodeType === 1 ? range.commonAncestorContainer : range.commonAncestorContainer.parentElement).closest('mark');
      if (inside && editorBox.contains(inside)) inside.replaceWith(...inside.childNodes);
      else { const node = document.createElement('mark'); node.append(range.extractContents()); node.querySelectorAll('mark').forEach((m) => m.replaceWith(...m.childNodes)); range.insertNode(node); }
    } else document.execCommand({ b: 'bold', i: 'italic', u: 'underline' }[name]);
    editorBox.dispatchEvent(new Event('input', { bubbles: true }));
  }

  // edit the slides of the passage being chosen
  async function openEditor(index) {
    await buildSlides();
    if (!bible.slides.length) return;
    bible.editing = { mode: 'passage', reference: shownReference(), layout: bible.options.layout, refMode: bible.options.reference, look: bible.options.look, changed: false, undo: [] };
    $('bible-edit-title').textContent = 'Edit slides · ' + fullReference();
    $('bible-edit-note').replaceChildren();
    $('bible-edit-reset').hidden = !bible.edits;
    $('bible-edit').hidden = false;
    drawEditor(JSON.parse(JSON.stringify(bible.slides)), index || 0);
  }

  async function passageInService(id) {
    let data = null;
    try { data = await api('/api/sunday-prep/item/' + encodeURIComponent(id)); } catch (e) { data = null; }
    const info = data && data.data && data.data.sunday_prep_bible;
    if (!info) toast('Only passages added from this Bible window can be changed here. Add it again from the Bible window.');
    return info ? Object.assign({ title: data.title }, info) : null;
  }

  // edit a passage already in the service (from the service flow's menu or the Live screen's Edit slides)
  async function editItem(id) {
    const info = await passageInService(id);
    if (!info) return;
    await open();
    const editing = bible.editing = { mode: 'item', id, reference: info.reference || info.title, layout: info.layout || 'stacked', refMode: info.reference_mode || 'footer', look: info.look_name || '', changed: false, undo: [] };
    $('bible-edit-title').textContent = 'Edit slides · ' + (info.reference || info.title);
    const pick = (label, key, options) => {
      const node = el('select', { 'aria-label': label, onchange: (e) => { editing[key] = e.target.value; editing.changed = true; redraw(); } }, options.map(([value, text]) => el('option', { value, text })));
      node.value = editing[key];
      return node;
    };
    const redraw = () => $('bible-edit-list').querySelectorAll('.bp-slide').forEach((row) => row.refresh());
    const saved = (bible.look && bible.look.saved) || [];
    $('bible-edit-note').replaceChildren(...[pick('Two versions', 'layout', [['stacked', 'Stacked'], ['side', 'Side by side']]),
      pick('Reference', 'refMode', [['footer', 'Reference in the footer'], ['slide', 'Reference on each slide'], ['off', 'No reference']]),
      saved.length || editing.look ? pick('Look', 'look', [['', 'Usual look'], ...saved.map((l) => [l.name, l.name]), ...(editing.look && !savedLook(editing.look) ? [[editing.look, editing.look]] : [])]) : null,
      el('input', { class: 'bp-ref', 'aria-label': 'The reference as it is shown', title: 'The reference as it is shown', maxlength: '200', value: editing.reference,
        oninput: (e) => { editing.reference = e.target.value; editing.changed = true; clearTimeout(editing.timer); editing.timer = setTimeout(redraw, 300); } })].filter(Boolean));
    $('bible-edit-reset').hidden = true;
    $('bible-edit').hidden = false;
    drawEditor(info.slides || [], 0);
  }

  // other verses, or another version, for a passage already in the service: it keeps its place, name and notes
  async function repick(id) {
    const info = await passageInService(id);
    if (!info) return;
    const versions = info.versions || [info.version, info.second].filter(Boolean);
    bible.replace = { id, title: info.title };
    await openPassage({ version: info.version, versions: versions.slice(1), parts: info.parts || [{ book: info.book, chapter: info.chapter, verses: info.verses }] });
    Object.assign(bible.options, { layout: info.layout || bible.options.layout, reference: info.reference_mode || bible.options.reference, look: info.look_name || '' });
    if (info.order) bible.options.order = info.order;
    if (typeof info.numbers === 'boolean') bible.options.numbers = info.numbers;
    if (typeof info.per_slide === 'number') bible.options.lines = !!info.verse_lines;
    if ([0, 1, 2, 3, 4, 5, 6, 8, 10, 12].includes(info.per_slide)) bible.options.perSlide = info.per_slide;
    bible.refText = info.reference_own ? info.reference : '';
    renderFoot();
  }

  async function finishEditing(save) {
    const editing = bible.editing;
    if (!editing) return;
    if (save) {
      const slides = readEditorSlides();
      if (!slides.length) { toast('A passage needs at least one slide with words'); return; }
      if (editing.mode === 'item') {
        try {
          await post('/api/sunday-prep/bible/edit', { id: editing.id, slides, layout: editing.layout, reference: editing.refMode, reference_text: editing.reference, look: editing.look });
          toast('Slides changed' + (app.state.liveId === editing.id ? ' (on the projector now)' : ''), window.AbundantFlow && window.AbundantFlow.undoChoice());
          app.refreshService();
        } catch (e) {
          if (e.message !== 'login') toast('OpenLP did not take the change');
          return;
        }
      } else if (editing.changed) {
        bible.edits = { key: slideKey(), slides };
      }
    }
    bible.editing = null;
    $('bible-edit').hidden = true;
    if (editing.mode === 'item') close(); else renderFoot();
  }

  // ----- the look (Look…) ----------------------------------------------------------------------------------------
  const lookState = { draft: null, tags: null, sample: 'stacked', seq: 0, name: '', was: '' };

  async function openLook() {
    await loadLook(true);
    if (!bible.look) { toast('Couldn’t read the Bible look from OpenLP'); return; }
    fillFontLists();
    drawAbbreviations();
    $('look-controls').querySelector('[data-look="bg_image"]').replaceChildren(el('option', { value: '', text: (bible.look.pictures || []).length ? 'Choose a picture' : 'No pictures in OpenLP’s Images yet' }),
      ...(bible.look.pictures || []).map((p) => el('option', { value: p.id, text: p.name })));
    showLook(savedLook(bible.options.look) ? bible.options.look : '');
    $('bible-look').hidden = false;
  }
  // The usual look, or one saved under a name
  function showLook(name) {
    const saved = savedLook(name);
    lookState.name = saved ? name : '';
    lookState.draft = Object.assign({}, saved ? saved.look : bible.look.look);
    lookState.was = JSON.stringify(lookState.draft);
    lookState.tags = saved ? saved.tags : bible.look.tags;
    $('look-name').replaceChildren(el('option', { value: '', text: 'The usual look (every passage)' }), ...(bible.look.saved || []).map((l) => el('option', { value: l.name, text: l.name })));
    $('look-name').value = lookState.name;
    $('look-delete').hidden = !lookState.name;
    fillLookControls();
    drawLookPreview();
  }
  async function saveLookAs(name) {
    try {
      bible.look = await post('/api/sunday-prep/bible/looks', { name, look: lookState.draft });
      showLook(bible.look.name);
      toast('Saved the look “' + bible.look.name + '”. Pick it next to a passage.');
      app.refreshService();
      renderFoot();
    } catch (e) { if (e.message !== 'login') toast(e.reason ? 'Couldn’t save it: ' + e.reason : 'OpenLP did not save the look'); }
  }
  async function deleteLook() {
    const name = lookState.name;
    try {
      bible.look = await post('/api/sunday-prep/bible/looks', { name, delete: true });
      if (bible.options.look === name) { bible.options.look = ''; saveOptions(); }
      showLook('');
      toast('The look “' + name + '” is gone; its passages use the usual look');
      app.refreshService();
      renderFoot();
    } catch (e) { if (e.message !== 'login') toast('OpenLP did not delete the look'); }
  }

  function fillFontLists() {
    const fonts = bible.look.fonts || {};
    const installed = fonts.installed || [];
    const list = (select, bundled, extra) => {
      const groups = [el('optgroup', { label: 'Comes with Abundant Life' }, bundled.map((f) => el('option', { value: f, text: f })))];
      if (extra.length) groups.push(el('optgroup', { label: 'On the OpenLP computer' }, extra.map((f) => el('option', { value: f, text: f }))));
      select.replaceChildren(...groups);
    };
    const en = $('look-controls').querySelector('[data-look="en_font"]');
    const km = $('look-controls').querySelector('[data-look="km_font"]');
    list(en, fonts.english || ['Inter'], installed.filter((f) => !(fonts.english || []).includes(f)));
    list(km, fonts.khmer || ['Kantumruy Pro'], installed.filter((f) => /khmer|battambang|moul|siemreap|hanuman|kantumruy|kh /i.test(f) && !(fonts.khmer || []).includes(f)));
  }

  function fillLookControls() {
    const draft = lookState.draft;
    $('look-controls').querySelectorAll('[data-look]').forEach((input) => {
      const key = input.dataset.look;
      if (input.type === 'checkbox') input.checked = !!draft[key];
      else {
        if (input.tagName === 'SELECT' && ![...input.options].some((o) => o.value === String(draft[key]))) input.append(el('option', { value: String(draft[key]), text: String(draft[key]) }));
        input.value = String(draft[key]);
      }
    });
    showLookValues();
  }

  function showLookValues() {
    const draft = lookState.draft;
    const text = { size: draft.size + ' pt', line: draft.line + '%', km_scale: draft.km_scale + '%', ref_scale: draft.ref_scale + '%' };
    $('look-controls').querySelectorAll('[data-show]').forEach((out) => { out.textContent = text[out.dataset.show] || ''; });
    $('look-controls').querySelector('[data-look="bg_color"]').disabled = draft.background !== 'color';
    $('look-picture').hidden = draft.background !== 'image';
  }

  function readLookInput(input) {
    const key = input.dataset.look;
    const draft = lookState.draft;
    if (input.type === 'checkbox') draft[key] = input.checked;
    else if (input.type === 'range' || ['en_weight', 'km_weight'].includes(key)) draft[key] = +input.value;
    else draft[key] = input.value;
    showLookValues();
    clearTimeout(lookState.timer);
    lookState.timer = setTimeout(refreshLookTags, 120);
  }

  async function refreshLookTags() {
    const seq = ++lookState.seq;
    try {
      const result = await post('/api/sunday-prep/bible/look/tags', { look: lookState.draft });
      if (seq !== lookState.seq) return;
      lookState.tags = result.tags;
    } catch (e) { /* keep the last preview */ }
    drawLookPreview();
  }

  function sampleSlide(kind) {
    let blocks = [];
    if (bible.slides.length) blocks = JSON.parse(JSON.stringify(bible.slides[Math.min(bible.current, bible.slides.length - 1)].blocks));
    const has = (lang) => blocks.some((b) => b.lang === lang);
    const sample = (lang) => ({ lang, text: SAMPLE[lang].map(([n, t]) => '[[' + n + ']] ' + t).join(' ') });
    if (!has('en')) blocks.push(sample('en'));
    if (!has('km')) blocks.push(sample('km'));
    if (kind === 'en' || kind === 'km') blocks = blocks.filter((b) => b.lang === kind);
    const first = lookState.draft.order;
    return { blocks: blocks.sort((a, b) => (a.lang === first ? 0 : 1) - (b.lang === first ? 0 : 1)) };
  }

  function drawLookPreview() {
    const draft = lookState.draft;
    const kind = lookState.sample;
    const ref = bible.slides.length ? shownReference() : 'John 1:1–2 (KJV)';
    const html = slideHtml(sampleSlide(kind), { look: draft, tags: lookState.tags, layout: kind === 'side' ? 'side' : 'stacked', reference: draft.reference, ref });
    $('look-preview').replaceChildren(stage(html, { look: draft, footer: draft.reference === 'footer' ? ref : '' }));
    $('look-sample').querySelectorAll('button').forEach((b) => b.setAttribute('aria-checked', String(b.dataset.sample === kind)));
  }

  function drawAbbreviations() {
    $('look-abbrs').replaceChildren(...bible.versions.map((v) => el('label', { class: 'look-abbr', title: v.label },
      el('span', { text: v.label }),
      el('input', { type: 'text', maxlength: '10', value: v.abbr || '', placeholder: v.guess || '', 'data-version': v.name, 'aria-label': 'Short name for ' + v.label }))));
  }

  async function saveLook() {
    const abbreviations = {};
    $('look-abbrs').querySelectorAll('input').forEach((input) => {
      const value = input.value.trim();
      if (value && value !== input.placeholder) abbreviations[input.dataset.version] = value;
    });
    $('look-save').disabled = true;
    try {
      // a saved look by its name; the version names go with the usual one
      if (lookState.name) await post('/api/sunday-prep/bible/looks', { name: lookState.name, look: lookState.draft });
      bible.look = await post('/api/sunday-prep/bible/look', { look: lookState.name ? bible.look.look : lookState.draft, abbreviations });
      const data = await api('/api/sunday-prep/bible/versions');
      bible.versions = data.versions || bible.versions;
      renderVersions();
      $('bible-look').hidden = true;
      toast(lookState.name ? 'Saved the look “' + lookState.name + '”. Its passages now use it.' : 'Bible look saved. Passages in the service now use it.');
      app.refreshService();
      if (bible.view === 'read') renderFoot();
    } catch (e) {
      if (e.message !== 'login') toast('OpenLP did not save the look');
    } finally {
      $('look-save').disabled = false;
    }
  }

  function recent() { try { return JSON.parse(store.get(RECENT_KEY) || '[]'); } catch (e) { return []; } }
  function remember(passage) {
    const list = recent().filter((p) => p.label !== passage.label);
    list.unshift(passage);
    store.set(RECENT_KEY, JSON.stringify(list.slice(0, 8)));
    if (app.state.library && app.state.library.tab === 'bibles') app.reloadLibrary();
  }

  async function openPassage(passage) {
    await open();
    clearChosen();
    if (passage.version && bible.versions.some((v) => v.name === passage.version) && passage.version !== bible.version) await setVersion(passage.version);
    if (passage.versions) {
      const have = passage.versions.filter((v) => bible.versions.some((x) => x.name === v) && v !== bible.version);
      Object.assign(bible.options, { second: have[0] || '', third: have[1] || '' });
      renderVersions();
    }
    await openParts(passage.parts || [{ book: passage.book, chapter: passage.chapter, verses: passage.verses }]);
  }

  // Quick Find and the Libraries panel: a typed reference in the version used last, added with the usual settings
  async function lookupReference(text) {
    if (!bible.versions.length) await loadVersions();
    if (!bible.version) return null;
    const got = await passageOf(text);
    return got.parts ? { version: bible.version, parts: got.parts, title: got.reference + ' (' + [bible.version, ...extraVersions()].map(abbrOf).join(' · ') + ')', label: labelOf(bible.version) } : null;
  }
  async function addReference(passage, where) {
    await loadLook();
    if (!bible.books.length) await loadBooks();
    const kept = { parts: bible.parts, edits: bible.edits, refText: bible.refText };
    Object.assign(bible, { parts: partsFrom(passage.parts), edits: null, refText: '' });
    try {
      await buildSlides();
      const { perSlide, numbers, layout, order, reference: refMode, lines, look } = bible.options;
      const sent = passageNow();
      const label = fullReference();
      const body = Object.assign({ where, per_slide: perSlide, numbers, layout, order, reference: refMode, verse_lines: !!lines, look: look || null, slides: bible.slides }, sent);
      Object.assign(bible, kept);
      const done = await post('/api/sunday-prep/bible/add', body);
      remember(Object.assign({ label }, sent));
      return done;
    } finally { Object.assign(bible, kept); }
  }

  async function setVersion(name) {
    bible.version = name;
    if (bible.options.second === name) { bible.options.second = ''; saveOptions(); }
    if (!bible.replace) store.set('al-bible-version', name);
    renderVersions();
    await loadBooks();
    // the same verses in the new version's books
    const parts = partsFrom(bible.parts.map((p) => ({ book: p.book.id, chapter: p.chapter, verses: [...p.verses] })));
    bible.parts = parts;
    if (bible.view === 'read' && bible.book) {
      const same = bible.books.find((b) => b.id === bible.book.id);
      if (same && bible.chapter <= same.chapters) {
        const keep = bible.keep;
        bible.keep = true;
        await openChapter(same, bible.chapter);
        bible.keep = keep;
        return;
      }
    }
    if (bible.view !== 'books') bible.view = 'books';
    render();
  }

  // ----- opening and closing ---------------------------------------------------------------------------------------
  async function open(text) {
    $('bible').hidden = false;
    bible.open = true;
    const search = $('bible-search');
    if (typeof text === 'string') { search.value = text; bible.query = text; bible.view = 'books'; }
    try {
      await loadLook();
      if (!bible.versions.length) await loadVersions();
      if (!bible.books.length) await loadBooks();
    } catch (e) {
      toast('Couldn’t read the Bibles from OpenLP. Is the Bibles plugin on?');
    }
    render();
    if (bible.view !== 'read') { search.focus(); search.select(); }
  }

  // A Bible was added or taken out (bible-add.js): show it, or another one if the open one is gone
  async function reload(name) {
    const chosen = name || bible.version;
    bible.chapters.clear();
    bible.words.clear();
    await loadVersions();
    app.state.status.bibles = bible.versions.length;
    app.reloadLibrary();
    const version = bible.versions.some((v) => v.name === chosen) ? chosen : bible.version;
    if (version) await setVersion(version);
    else { bible.books = []; clearChosen(); showBooks(); }
  }

  function close() {
    if (bible.replace) {  // back to the usual settings
      bible.replace = null;
      clearChosen();
      bible.options = readOptions();
      loadLook();
      const usual = store.get('al-bible-version');
      if (usual && usual !== bible.version && bible.versions.some((v) => v.name === usual)) setVersion(usual);
      else { renderVersions(); if (bible.view === 'read') render(); }
    }
    $('bible').hidden = true;
    $('bible-edit').hidden = true;
    $('bible-look').hidden = true;
    $('bible-files').hidden = true;
    bible.editing = null;
    bible.open = false;
  }

  function libraryPanel() {
    const passages = recent();
    return el('div', { class: 'bb-lib' },
      el('button', { type: 'button', class: 'bb-open', onclick: () => open() },
        el('b', { text: 'Open the Bible' }), el('span', { text: 'Books, chapters and verses · ' + (navigator.platform.includes('Mac') ? '⌘B' : 'Ctrl+B') })),
      passages.length ? el('div', { class: 'bb-recent-h muted', text: 'Recent passages' }) : null,
      passages.map((p) => el('button', { type: 'button', class: 'lib-row bb-recent', title: 'Open in the Bible window', onclick: () => openPassage(p) },
        el('div', { class: 't' }, el('b', { text: p.label }), el('span', { text: 'Click to open, choose verses and add again' })))));
  }

  function bind() {
    $('bible-close').addEventListener('click', close);
    $('bible').addEventListener('mousedown', (e) => {
      if (e.target !== $('bible')) return;
      if (!$('bible-edit').hidden) leaveEditor(); else if (!$('bible-look').hidden) leaveLook(); else if (!$('bible-files').hidden) $('bible-files-close').click(); else close();
    });
    $('bible-search').addEventListener('input', (e) => {
      bible.query = e.target.value;
      if (bible.view !== 'books') { bible.view = 'books'; bible.book = null; }
      render();
    });
    $('bible-search').addEventListener('keydown', (e) => {
      if (e.key !== 'Enter') return;
      e.preventDefault();
      const query = parse(bible.query);
      const book = query && matchBooks(query.words)[0];
      if (!book) {
        const typed = bible.query.trim();
        const place = $('bible-body').querySelector('.bb-results');
        clearTimeout(bible.findTimer);
        passageOf(typed).then((got) => { if (got.parts) openParts(got.parts); else if (place && place.isConnected) lookUp(typed, place); });
        return;
      }
      if (query.chapter && query.chapter <= book.chapters) openChapter(book, query.chapter, query.from, query.to);
      else openBook(book);
    });
    $('bible-version').addEventListener('change', (e) => setVersion(e.target.value));
    $('bible-per-slide').replaceChildren(...PER_SLIDE.map(([n, text]) => el('option', { value: String(n), text })));
    $('bible-per-slide').addEventListener('change', (e) => { bible.options.perSlide = +e.target.value; saveOptions(); renderFoot(); });
    $('bible-numbers').addEventListener('change', (e) => { bible.options.numbers = e.target.checked; saveOptions(); renderFoot(); });
    $('bible-second').addEventListener('change', (e) => { bible.options.second = e.target.value; renderVersions(); saveOptions(); renderFoot(); });
    $('bible-third').addEventListener('change', (e) => { bible.options.third = e.target.value; saveOptions(); renderFoot(); });
    $('bible-lines').addEventListener('change', (e) => { bible.options.lines = e.target.checked; saveOptions(); renderFoot(); });
    $('bible-look-pick').addEventListener('change', (e) => { bible.options.look = e.target.value; saveOptions(); renderFoot(); });
    $('bible-ref-text').addEventListener('input', (e) => { bible.refText = e.target.value; clearTimeout(bible.refTimer); bible.refTimer = setTimeout(renderFoot, 250); });
    $('bible-keep').addEventListener('click', () => {
      bible.keep = true;
      toast('Open another chapter and choose more verses: they are added to this passage');
      if (bible.book.chapters > 1) openBook(bible.book); else showBooks();
    });
    $('bible-replacing-stop').addEventListener('click', close);
    $('bible-layout').addEventListener('click', (e) => {
      const button = e.target.closest('button[data-layout]');
      if (!button) return;
      bible.options.layout = button.dataset.layout; saveOptions(); renderFoot();
    });
    $('bible-order').addEventListener('change', (e) => { bible.options.order = e.target.value; saveOptions(); renderFoot(); });
    $('bible-reference').addEventListener('change', (e) => { bible.options.reference = e.target.value; saveOptions(); renderFoot(); });
    $('bible-edit-open').addEventListener('click', () => openEditor(bible.current));
    $('bible-edit-done').addEventListener('click', () => finishEditing(true));
    $('bible-edit-cancel').addEventListener('click', leaveEditor);
    $('bible-edit-undo').addEventListener('click', () => { const before = bible.editing && bible.editing.undo.pop(); if (before) drawEditor(before); });
    // mousedown: the words keep their selection
    $('bible-edit-tools').addEventListener('mousedown', (e) => { if (e.target.closest('button')) e.preventDefault(); });
    $('bible-edit-tools').addEventListener('click', (e) => { const b = e.target.closest('button[data-format]'); if (b) formatWords(b.dataset.format); });
    $('bible-edit-split').addEventListener('click', splitSlide);
    $('bible-edit-add').addEventListener('click', () => changeSlides((slides) => {
      const at = editorBox && editorBox.isConnected ? +editorBox.closest('.bp-slide').dataset.i : slides.length - 1;
      slides.splice(at + 1, 0, { blocks: (slides[at] || { blocks: [{ lang: 'en' }] }).blocks.map((b) => ({ lang: b.lang, text: '' })) });
      return at + 1;
    }));
    $('bible-edit-reset').addEventListener('click', () => { bible.edits = null; finishEditing(false); toast('Back to the Bible’s own words'); });
    $('bible-look-open').addEventListener('click', openLook);
    $('look-cancel').addEventListener('click', leaveLook);
    $('look-name').addEventListener('change', (e) => showLook(e.target.value));
    $('look-save-as').addEventListener('click', (e) => { e.stopPropagation(); app.askText($('look-save-as'), { label: 'Name for this look', placeholder: 'e.g. Psalm reading', okText: 'Save' }, saveLookAs); });
    $('look-delete').addEventListener('click', deleteLook);
    $('look-save').addEventListener('click', saveLook);
    $('look-defaults').addEventListener('click', () => {
      lookState.draft = Object.assign({}, (bible.look && bible.look.defaults) || lookState.draft);
      fillLookControls(); refreshLookTags();
    });
    $('look-controls').addEventListener('input', (e) => { if (e.target.dataset.look) readLookInput(e.target); });
    $('look-controls').addEventListener('change', (e) => { if (e.target.dataset.look) readLookInput(e.target); });
    $('look-sample').addEventListener('click', (e) => {
      const button = e.target.closest('button[data-sample]');
      if (button) { lookState.sample = button.dataset.sample; drawLookPreview(); }
    });
    $('bible-now').addEventListener('click', () => add('now'));
    $('bible-next').addEventListener('click', () => add('next'));
    $('bible-end').addEventListener('click', () => add('end'));
    $('bible-clear').addEventListener('click', () => { clearChosen(); markVerses(); });
    document.addEventListener('keydown', (e) => {
      if ((e.metaKey || e.ctrlKey) && !e.altKey && e.key.toLowerCase() === 'b') { e.preventDefault(); if (bible.open) close(); else open(); return; }
      if (!bible.open) return;
      if (e.key === 'Escape') {
        if (!$('menu').hidden) return;
        e.preventDefault();
        if (!$('bible-files').hidden) { $('bible-files-close').click(); return; }
        if (!$('bible-look').hidden) { leaveLook(); return; }
        if (!$('bible-edit').hidden) { leaveEditor(); return; }
        if (bible.view === 'read' && bible.book) openBook(bible.book);
        else if (bible.view === 'chapters') showBooks();
        else close();
        return;
      }
      const typing = /^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement && document.activeElement.tagName)
        || !!(document.activeElement && document.activeElement.isContentEditable) || !$('bible-edit').hidden || !$('bible-look').hidden || !$('bible-files').hidden;
      if (bible.view === 'read' && !typing && !e.metaKey && !e.ctrlKey) {
        if (e.key === 'ArrowRight') { const n = nextChapter(); if (n) { e.preventDefault(); openChapter(n.book, n.chapter); } }
        if (e.key === 'ArrowLeft') { const p = previousChapter(); if (p) { e.preventDefault(); openChapter(p.book, p.chapter); } }
      }
    });
  }

  // leaving the slide editor or Look… with changes in it asks first (control.js)
  const guard = app.control && app.control.guard;
  const leaveEditor = guard ? guard($('bible-edit'), { changed: () => !$('bible-edit').hidden && !!(bible.editing && bible.editing.changed), save: () => finishEditing(true), close: () => finishEditing(false) }) : () => finishEditing(false);
  const leaveLook = guard ? guard($('bible-look'), { changed: () => !$('bible-look').hidden && JSON.stringify(lookState.draft) !== lookState.was, save: saveLook, close: () => { $('bible-look').hidden = true; } }) : () => { $('bible-look').hidden = true; };

  bind();
  loadLook().then(() => { if (app.state.live && app.state.live.kind === 'bible') app.refreshService(); });
  window.AbundantBible = { open, close, reload, versions: () => bible.versions, isOpen: () => bible.open, libraryPanel, openPassage, editItem, repick, stage, lookupReference, addReference };
})();
