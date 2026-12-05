/*
 * Abundant Life Live: the Bible window (Libraries → Bible, or ⌘B / Ctrl+B).
 *
 * Pick a version from the Bibles installed in OpenLP, browse the 66 books by Old and New Testament (or type a
 * book or reference), open a chapter to read it like a Bible app, click verses to choose them, and set how the
 * slides look (verses per slide, verse numbers, a second version underneath) before adding them to the service.
 * OpenLP's own Bible plugin builds the slides, so the projector looks the same as a passage added in OpenLP.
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
  const PER_SLIDE = [[1, '1 verse'], [2, '2 verses'], [3, '3 verses'], [4, '4 verses'], [6, '6 verses'], [0, 'Fit to screen']];
  const RECENT_KEY = 'al-bible-recent';
  const OPTIONS_KEY = 'al-bible-options';

  const bible = {
    open: false, versions: [], version: null, books: [], view: 'books', book: null, chapter: null, data: null,
    selected: new Set(), anchor: null, chapters: new Map(), options: readOptions(), query: '', seq: 0,
  };

  function readOptions() {
    try { return Object.assign({ perSlide: 1, numbers: true, second: '' }, JSON.parse(store.get(OPTIONS_KEY) || '{}')); } catch (e) { return { perSlide: 1, numbers: true, second: '' }; }
  }
  function saveOptions() { store.set(OPTIONS_KEY, JSON.stringify(bible.options)); }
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

  async function loadChapter(bookId, chapter) {
    const key = bible.version + '|' + bookId + '|' + chapter;
    if (!bible.chapters.has(key)) {
      bible.chapters.set(key, api('/api/sunday-prep/bible/chapter?version=' + encodeURIComponent(bible.version) + '&book=' + bookId + '&chapter=' + chapter)
        .catch((e) => { bible.chapters.delete(key); throw e; }));
    }
    return bible.chapters.get(key);
  }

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
    select.replaceChildren(...bible.versions.map((v) => el('option', { value: v.name, text: v.label === v.name ? v.name : v.label + ' (' + v.name + ')' })));
    select.value = bible.version || '';
    const second = $('bible-second');
    second.replaceChildren(el('option', { value: '', text: 'None' }),
      ...bible.versions.filter((v) => v.name !== bible.version).map((v) => el('option', { value: v.name, text: v.label })));
    if (bible.options.second === bible.version) bible.options.second = '';
    second.value = bible.options.second || '';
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
        el('b', { text: 'No Bible is installed in OpenLP yet.' }),
        el('p', { text: 'In OpenLP choose File → Import → Bible… Free versions such as the KJV or WEB can be downloaded there (choose Web Download or a Crosswire/OSIS file). ESV, NIV, NLT and The Message need a licensed file from their publisher; import it the same way. Then reopen this window.' })));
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
      if (!found.length) {
        body.append(el('div', { class: 'bb-empty', text: 'No book matches “' + bible.query.trim() + '”.' }));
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
      return;
    }
    for (const [key, title] of [['old', 'Old Testament'], ['new', 'New Testament'], ['other', 'Other books']]) {
      const books = bible.books.filter((b) => b.testament === key);
      if (books.length) body.append(el('section', { class: 'bb-testament' }, el('h3', { text: title }), el('div', { class: 'bb-books' }, books.map(bookButton))));
    }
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
    const page = el('article', { class: 'bb-page' },
      el('h2', { class: 'bb-chapter-title', text: book.name + ' ' + chapter }),
      el('p', { class: 'bb-hint muted', text: 'Click verses to choose them (Shift-click for a range). Then choose how the slides look below.' }));
    const text = el('div', { class: 'bb-text', role: 'list' });
    data.verses.forEach((verse) => {
      text.append(el('span', { class: 'bb-verse' + (bible.selected.has(verse.n) ? ' sel' : ''), role: 'listitem', tabindex: '0', 'data-n': verse.n,
        'aria-pressed': bible.selected.has(verse.n) ? 'true' : 'false',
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

  // the chosen verses as a reference: "John 1:1–5, 9"
  function reference() {
    const numbers = [...bible.selected].sort((a, b) => a - b);
    const parts = [];
    for (const n of numbers) {
      const last = parts[parts.length - 1];
      if (last && n === last[1] + 1) last[1] = n; else parts.push([n, n]);
    }
    return bible.book.name + ' ' + bible.chapter + ':' + parts.map(([a, b]) => (a === b ? a : a + '–' + b)).join(', ');
  }

  function slidesFor(verses) {
    const { perSlide, second } = bible.options;
    if (!verses.length) return [];
    if (second || perSlide === 1) return verses.map((v) => [v]);
    if (perSlide === 0) return [verses];  // OpenLP fits as much as the screen holds
    const slides = [];
    for (let i = 0; i < verses.length; i += perSlide) slides.push(verses.slice(i, i + perSlide));
    return slides;
  }

  function renderFoot() {
    const chosen = bible.data ? bible.data.verses.filter((v) => bible.selected.has(v.n)) : [];
    const has = chosen.length > 0;
    const slides = slidesFor(chosen);
    const { perSlide, numbers, second } = bible.options;
    $('bible-ref').textContent = has ? reference() + ' · ' + versionLabel() : 'No verses chosen';
    $('bible-count').textContent = !has ? 'Click verses in the chapter above'
      : perSlide === 0 && !second ? chosen.length + ' verse' + (chosen.length === 1 ? '' : 's') + ', as many on each slide as fit'
        : chosen.length + ' verse' + (chosen.length === 1 ? '' : 's') + ' → ' + slides.length + ' slide' + (slides.length === 1 ? '' : 's');
    ['bible-now', 'bible-next', 'bible-end'].forEach((id) => { $(id).disabled = !has; });
    $('bible-clear').hidden = !has;
    $('bible-per-slide').value = String(perSlide);
    $('bible-per-slide').disabled = !!second;
    $('bible-per-slide').title = second ? 'With a second version each verse gets its own slide (as in OpenLP)' : '';
    $('bible-numbers').checked = numbers;
    const preview = $('bible-preview');
    preview.replaceChildren();
    if (has) {
      const first = slides[0];
      preview.append(...[el('div', { class: 'bb-preview-text' }, first.slice(0, 8).flatMap((v) => [numbers ? el('sup', { text: bible.chapter + ':' + v.n + ' ' }) : null, v.text + ' '])),
        second ? el('div', { class: 'bb-preview-second muted', text: '+ ' + labelOf(second) + ' underneath' }) : null,
        el('div', { class: 'bb-preview-foot', text: reference() + ' ' + versionLabel() })].filter(Boolean));
    } else {
      preview.append(el('div', { class: 'bb-preview-empty', text: 'Slide preview' }));
    }
  }

  const labelOf = (name) => { const v = bible.versions.find((x) => x.name === name); return v ? v.label : name; };
  const versionLabel = () => labelOf(bible.version);

  // ----- actions ---------------------------------------------------------------------------------------------------
  function showBooks() { bible.view = 'books'; bible.book = null; render(); $('bible-search').focus(); }
  function openBook(book) {
    if (book.chapters === 1) return openChapter(book, 1);  // Obadiah, Jude...: straight to the text
    bible.view = 'chapters'; bible.book = book; render();
  }

  async function openChapter(book, chapter, from, to) {
    const seq = ++bible.seq;
    bible.view = 'read'; bible.book = book; bible.chapter = chapter; bible.data = null;
    bible.selected = new Set(); bible.anchor = null;
    render();
    try {
      const data = await loadChapter(book.id, chapter);
      if (seq !== bible.seq) return;
      bible.data = data;
      if (from) {
        const last = Math.min(to || from, data.verses.length ? data.verses[data.verses.length - 1].n : from);
        for (let n = from; n <= last; n += 1) bible.selected.add(n);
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

  function pick(n, range) {
    if (range && bible.anchor !== null) {
      const [a, b] = [Math.min(bible.anchor, n), Math.max(bible.anchor, n)];
      for (let i = a; i <= b; i += 1) bible.selected.add(i);
    } else {
      if (bible.selected.has(n)) bible.selected.delete(n); else bible.selected.add(n);
      bible.anchor = n;
    }
    markVerses();
  }

  function markVerses() {
    $('bible-body').querySelectorAll('.bb-verse').forEach((node) => {
      const on = bible.selected.has(+node.dataset.n);
      node.classList.toggle('sel', on);
      node.setAttribute('aria-pressed', on ? 'true' : 'false');
    });
    renderFoot();
  }

  async function add(where) {
    if (!bible.selected.size) return;
    const passage = { version: bible.version, book: bible.book.id, chapter: bible.chapter, verses: [...bible.selected].sort((a, b) => a - b) };
    const label = reference() + ' (' + versionLabel() + ')';
    const buttons = ['bible-now', 'bible-next', 'bible-end'].map($);
    buttons.forEach((b) => { b.disabled = true; });
    try {
      await post('/api/sunday-prep/bible/add', Object.assign({ where, per_slide: bible.options.perSlide, numbers: bible.options.numbers, second: bible.options.second || null }, passage));
      remember(Object.assign({ label, bookName: bible.book.name }, passage));
      app.refreshService();
      if (where === 'now') { toast(label + ' is on the projector'); close(); return; }
      toast('Added ' + label + (where === 'end' ? ' to the end of the service' : ' after the live item'));
      bible.selected = new Set();
      bible.anchor = null;
      markVerses();
    } catch (e) {
      toast('Couldn’t add ' + label + '. Is the Bibles plugin on in OpenLP?');
      buttons.forEach((b) => { b.disabled = false; });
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
    if (passage.version && bible.versions.some((v) => v.name === passage.version) && passage.version !== bible.version) await setVersion(passage.version);
    const book = bible.books.find((b) => b.id === passage.book);
    if (!book) return;
    await openChapter(book, passage.chapter);
    passage.verses.forEach((n) => bible.selected.add(n));
    bible.anchor = passage.verses[0];
    render();
    const target = $('bible-body').querySelector('.bb-verse.sel');
    if (target) target.scrollIntoView({ block: 'center' });
  }

  async function setVersion(name) {
    bible.version = name;
    store.set('al-bible-version', name);
    renderVersions();
    await loadBooks();
    if (bible.view === 'read' && bible.book) {
      const same = bible.books.find((b) => b.id === bible.book.id);
      const keep = [...bible.selected];
      if (same && bible.chapter <= same.chapters) {
        await openChapter(same, bible.chapter);
        keep.forEach((n) => bible.selected.add(n));
        render();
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
      if (!bible.versions.length) await loadVersions();
      if (!bible.books.length) await loadBooks();
    } catch (e) {
      toast('Couldn’t read the Bibles from OpenLP. Is the Bibles plugin on?');
    }
    render();
    if (bible.view !== 'read') { search.focus(); search.select(); }
  }

  function close() {
    $('bible').hidden = true;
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
    $('bible').addEventListener('mousedown', (e) => { if (e.target === $('bible')) close(); });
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
      if (!book) return;
      if (query.chapter && query.chapter <= book.chapters) openChapter(book, query.chapter, query.from, query.to);
      else openBook(book);
    });
    $('bible-version').addEventListener('change', (e) => setVersion(e.target.value));
    $('bible-per-slide').replaceChildren(...PER_SLIDE.map(([n, text]) => el('option', { value: String(n), text })));
    $('bible-per-slide').addEventListener('change', (e) => { bible.options.perSlide = +e.target.value; saveOptions(); renderFoot(); });
    $('bible-numbers').addEventListener('change', (e) => { bible.options.numbers = e.target.checked; saveOptions(); renderFoot(); });
    $('bible-second').addEventListener('change', (e) => { bible.options.second = e.target.value; saveOptions(); renderFoot(); });
    $('bible-now').addEventListener('click', () => add('now'));
    $('bible-next').addEventListener('click', () => add('next'));
    $('bible-end').addEventListener('click', () => add('end'));
    $('bible-clear').addEventListener('click', () => { bible.selected = new Set(); bible.anchor = null; markVerses(); });
    document.addEventListener('keydown', (e) => {
      if ((e.metaKey || e.ctrlKey) && !e.altKey && e.key.toLowerCase() === 'b') { e.preventDefault(); if (bible.open) close(); else open(); return; }
      if (!bible.open) return;
      if (e.key === 'Escape') {
        e.preventDefault();
        if (bible.view === 'read' && bible.book) openBook(bible.book);
        else if (bible.view === 'chapters') showBooks();
        else close();
        return;
      }
      const typing = /^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement && document.activeElement.tagName);
      if (bible.view === 'read' && !typing && !e.metaKey && !e.ctrlKey) {
        if (e.key === 'ArrowRight') { const n = nextChapter(); if (n) { e.preventDefault(); openChapter(n.book, n.chapter); } }
        if (e.key === 'ArrowLeft') { const p = previousChapter(); if (p) { e.preventDefault(); openChapter(p.book, p.chapter); } }
      }
    });
  }

  bind();
  window.AbundantBible = { open, close, isOpen: () => bible.open, libraryPanel, openPassage };
})();
