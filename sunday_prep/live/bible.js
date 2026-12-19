/*
 * Abundant Life Live: the Bible window (Libraries → Bible, or ⌘B / Ctrl+B).
 *
 * Pick a version from the Bibles installed in OpenLP, browse the 66 books by Old and New Testament (or type a
 * book or reference), open a chapter to read it like a Bible app, click verses to choose them, and set up the
 * slides (verses per slide, verse numbers, a second version stacked or side by side) before adding them.
 * The words on each slide can be changed before (or after) they are added, and Look… sets the fonts (English and
 * Khmer separately), sizes, colours and background every passage uses on the projector.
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
  const PER_SLIDE = [[0, 'Fit to screen'], [1, '1 verse'], [2, '2 verses'], [3, '3 verses'], [4, '4 verses'], [6, '6 verses']];
  const KM_DIGITS = '០១២៣៤៥៦៧៨៩';
  // for the Look preview when no verses are chosen: the KJV (public domain) and a short Khmer line
  const SAMPLE = { en: [[1, 'In the beginning was the Word, and the Word was with God, and the Word was God.'], [2, 'The same was in the beginning with God.']],
    km: [[1, 'ព្រះអង្គជាពន្លឺនៃពិភពលោក ហើយពន្លឺនោះភ្លឺក្នុងទីងងឹត។'], [2, 'ចូរអរសប្បាយក្នុងព្រះអម្ចាស់ជានិច្ច។']] };
  const RECENT_KEY = 'al-bible-recent';
  const OPTIONS_KEY = 'al-bible-options';

  const bible = {
    open: false, versions: [], version: null, books: [], view: 'books', book: null, chapter: null, data: null,
    selected: new Set(), anchor: null, chapters: new Map(), options: readOptions(), query: '', seq: 0,
    look: null, secondData: null, slides: [], edits: null, current: 0, buildSeq: 0, editing: null,
  };

  function readOptions() {
    const base = { perSlide: 0, numbers: true, second: '', layout: '', order: '', reference: '' };
    try { return Object.assign(base, JSON.parse(store.get(OPTIONS_KEY) || '{}')); } catch (e) { return base; }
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

  async function loadChapter(bookId, chapter, version = bible.version) {
    const key = version + '|' + bookId + '|' + chapter;
    if (!bible.chapters.has(key)) {
      bible.chapters.set(key, api('/api/sunday-prep/bible/chapter?version=' + encodeURIComponent(version) + '&book=' + bookId + '&chapter=' + chapter)
        .catch((e) => { bible.chapters.delete(key); throw e; }));
    }
    return bible.chapters.get(key);
  }

  // the second version's words for the open chapter (null if it has no such chapter)
  async function loadSecond() {
    const { second } = bible.options;
    bible.secondData = null;
    if (!second || !bible.book || bible.view !== 'read') return;
    try { bible.secondData = await loadChapter(bible.book.id, bible.chapter, second); } catch (e) { bible.secondData = null; }
  }

  async function loadLook(force) {
    if (bible.look && !force) return bible.look;
    try {
      bible.look = await api('/api/sunday-prep/bible/look');
    } catch (e) {
      if (!bible.look) bible.look = null;
    }
    const look = bible.look && bible.look.look;
    if (look) {
      if (!bible.options.layout) bible.options.layout = look.layout;
      if (!bible.options.order) bible.options.order = look.order;
      if (!bible.options.reference) bible.options.reference = look.reference;
    }
    return bible.look;
  }
  const currentLook = () => (bible.look && bible.look.look) || { size: 54, color: '#ffffff', align: 'center', valign: 'middle', background: 'theme', bg_color: '#101820', km_digits: true };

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
    const second = $('bible-second');
    second.replaceChildren(el('option', { value: '', text: 'No second version' }),
      ...bible.versions.filter((v) => v.name !== bible.version).map((v) => el('option', { value: v.name, text: v.abbr || v.name, title: v.label })));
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

  const labelOf = (name) => { const v = bible.versions.find((x) => x.name === name); return v ? v.label : name; };
  const abbrOf = (name) => { const v = bible.versions.find((x) => x.name === name); return v ? (v.abbr || v.name) : name; };
  const langOf = (name) => { const v = bible.versions.find((x) => x.name === name); return v && v.lang === 'km' ? 'km' : 'en'; };
  const versionLabel = () => labelOf(bible.version);
  const shownVersions = () => [bible.version].concat(bible.options.second && bible.secondData ? [bible.options.second] : []);
  const fullReference = () => reference() + ' (' + shownVersions().map(abbrOf).join(' · ') + ')';

  // ----- slides: the same text and tags OpenLP keeps, drawn here with the look's HTML -------------------------------
  const escapeText = (text) => String(text || '').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/\{/g, '(').replace(/\}/g, ')');

  function blockRaw(block, look) {
    const lang = block.lang === 'km' ? 'km' : 'en';
    const parts = String(block.text || '').replace(/\s+/g, ' ').trim().split(/\[\[(\d{1,3})\]\]/);
    const body = parts.map((part, i) => {
      if (!(i % 2)) return escapeText(part);
      const n = lang === 'km' && look.km_digits ? part.replace(/\d/g, (d) => KM_DIGITS[+d]) : part;
      return '{aln}' + n + '{/aln}';
    }).join('').replace(/\s*(\{aln\})/g, ' $1').trim();
    return '{al' + lang + '}' + body + ' {/al' + lang + '}';
  }

  function slideRaw(slide, layout, ref, look) {
    const wrapper = layout === 'side' ? 'albs' : 'alb';
    let body = (slide.blocks || []).filter((b) => String(b.text || '').trim()).map((b) => blockRaw(b, look)).join('');
    if (ref) body += '{alref}' + escapeText(ref) + '{/alref}';
    return '{' + wrapper + '}' + body + '{/' + wrapper + '}';
  }

  function toHtml(raw, tags) {
    let html = raw;
    Object.keys(tags || {}).sort((a, b) => b.length - a.length).forEach((name) => {
      html = html.split('{' + name + '}').join(tags[name][0]).split('{/' + name + '}').join(tags[name][1]);
    });
    return html;
  }

  // only the markup our tags make (and simple formatting): anything else becomes plain words
  const ALLOWED = new Set(['DIV', 'SUP', 'SPAN', 'BR', 'B', 'I', 'EM', 'STRONG', 'SUB', 'P']);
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
    const tags = opts.tags || (bible.look && bible.look.tags) || {};
    const layout = opts.layout || bible.options.layout || 'stacked';
    const refMode = opts.reference || bible.options.reference || 'footer';
    return toHtml(slideRaw(slide, layout, refMode === 'slide' ? opts.ref : null, look), tags);
  }

  function chosenVerses(data) {
    return data ? data.verses.filter((v) => bible.selected.has(v.n)) : [];
  }

  function blocksFor(numbers) {
    const { numbers: showNumbers, order } = bible.options;
    const blocks = [];
    [[bible.version, bible.data], [bible.options.second, bible.secondData]].forEach(([name, data]) => {
      if (!name || !data) return;
      const words = data.verses.filter((v) => numbers.includes(v.n));
      if (words.length) blocks.push({ lang: langOf(name), text: words.map((v) => (showNumbers ? '[[' + v.n + ']] ' : '') + v.text).join(' ') });
    });
    const first = order || 'en';
    return blocks.sort((a, b) => (a.lang === first ? 0 : 1) - (b.lang === first ? 0 : 1));
  }

  // an invisible full-size slide to try groups of verses on, for "Fit to screen"
  let measurer = null;
  function fits(slide) {
    if (!measurer) {
      measurer = el('div', { class: 'al-measure', 'aria-hidden': 'true' });
      document.body.append(measurer);
    }
    measurer.replaceChildren(stage(slideHtml(slide, { ref: fullReference() })));
    const main = measurer.querySelector('.al-main');
    const block = measurer.querySelector('.al-bible');
    if (block) block.style.fontSize = '';
    return !block || (block.offsetHeight <= main.clientHeight && block.scrollWidth <= main.clientWidth + 1);
  }

  // what decides the words: if any of these change, edited slides no longer match and start again
  const slideKey = () => JSON.stringify([bible.version, bible.options.second || '', bible.book && bible.book.id, bible.chapter,
    [...bible.selected].sort((a, b) => a - b), bible.options.perSlide, bible.options.numbers, bible.options.order]);

  async function buildSlides() {
    const seq = ++bible.buildSeq;
    const numbers = chosenVerses(bible.data).map((v) => v.n);
    if (!numbers.length) { bible.slides = []; return; }
    if (bible.edits && bible.edits.key === slideKey()) { bible.slides = bible.edits.slides; return; }
    bible.edits = null;
    const per = bible.options.perSlide;
    let groups = [];
    if (per > 0) {
      for (let i = 0; i < numbers.length; i += per) groups.push(numbers.slice(i, i + per));
    } else {
      try { await Promise.race([document.fonts.ready, new Promise((r) => setTimeout(r, 1500))]); } catch (e) { /* fonts load as they can */ }
      if (seq !== bible.buildSeq) return;
      let group = [];
      for (const n of numbers) {
        const trial = group.concat([n]);
        if (!group.length || fits({ blocks: blocksFor(trial) })) group = trial;
        else { groups.push(group); group = [n]; }
      }
      if (group.length) groups.push(group);
    }
    if (seq !== bible.buildSeq) return;
    bible.slides = groups.map((g) => ({ blocks: blocksFor(g) }));
  }

  async function renderFoot() {
    const chosen = chosenVerses(bible.data);
    const has = chosen.length > 0;
    const { perSlide, numbers, second, layout, order, reference: refMode } = bible.options;
    ['bible-now', 'bible-next', 'bible-end', 'bible-edit-open'].forEach((id) => { $(id).disabled = !has; });
    $('bible-clear').hidden = !has;
    $('bible-per-slide').value = String(perSlide);
    $('bible-numbers').checked = numbers;
    $('bible-order').value = order || 'en';
    $('bible-reference').value = refMode || 'footer';
    $('bible-layout').querySelectorAll('button').forEach((b) => b.setAttribute('aria-checked', String(b.dataset.layout === (layout || 'stacked'))));
    const two = !!(second && bible.secondData);
    $('bible-layout').classList.toggle('off', !two);
    $('bible-order').disabled = !two;
    $('bible-ref').textContent = has ? fullReference() : 'No verses chosen';
    await buildSlides();
    const slides = bible.slides;
    $('bible-count').textContent = !has ? 'Click verses in the chapter above'
      : chosen.length + ' verse' + (chosen.length === 1 ? '' : 's') + ' → ' + slides.length + ' slide' + (slides.length === 1 ? '' : 's')
        + (bible.edits ? ' · edited' : '') + (second && !bible.secondData ? ' · ' + abbrOf(second) + ' has no ' + bible.book.name + ' ' + bible.chapter : '');
    if (bible.current >= slides.length) bible.current = 0;
    drawPreview();
  }

  function drawPreview() {
    const slides = bible.slides;
    const preview = $('bible-preview');
    const strip = $('bible-strip');
    const ref = fullReference();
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
    bible.selected = new Set(); bible.anchor = null;
    render();
    try {
      const data = await loadChapter(book.id, chapter);
      if (seq !== bible.seq) return;
      bible.data = data;
      bible.current = 0;
      await loadSecond();
      if (seq !== bible.seq) return;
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
    await buildSlides();
    const passage = { version: bible.version, book: bible.book.id, chapter: bible.chapter, verses: [...bible.selected].sort((a, b) => a - b) };
    const label = fullReference();
    const buttons = ['bible-now', 'bible-next', 'bible-end'].map($);
    buttons.forEach((b) => { b.disabled = true; });
    const { perSlide, numbers, second, layout, order, reference: refMode } = bible.options;
    try {
      await post('/api/sunday-prep/bible/add', Object.assign({
        where, per_slide: perSlide, numbers, second: second || null, layout, order, reference: refMode, slides: bible.slides,
      }, passage));
      remember(Object.assign({ label, bookName: bible.book.name }, passage));
      app.refreshService();
      if (where === 'now') { toast(label + ' is on the projector'); close(); return; }
      toast('Added ' + label + (where === 'end' ? ' to the end of the service' : ' after the live item'));
      bible.selected = new Set();
      bible.anchor = null;
      bible.edits = null;
      markVerses();
    } catch (e) {
      if (e.message !== 'login') toast('Couldn’t add ' + label + '. Is the Bibles plugin on in OpenLP?');
      buttons.forEach((b) => { b.disabled = false; });
    }
  }

  // ----- editing the words on each slide -------------------------------------------------------------------------
  // In the editor verse numbers are little boxes that can be deleted but not typed into; the text is read back
  // with [[n]] marks where they are, which the server turns into verse-number tags.
  function editorFor(block) {
    const box = el('div', { class: 'bp-text', contenteditable: 'true', spellcheck: 'false', lang: block.lang,
      'aria-label': (block.lang === 'km' ? 'Khmer' : 'English') + ' words' });
    const look = currentLook();
    box.style.fontFamily = "'" + (block.lang === 'km' ? look.km_font : look.en_font) + "', " + (block.lang === 'km' ? "'Khmer Sangam MN', 'Khmer MN', sans-serif" : 'system-ui, sans-serif');
    String(block.text || '').split(/\[\[(\d{1,3})\]\]/).forEach((part, i) => {
      if (i % 2) box.append(el('sup', { contenteditable: 'false', 'data-n': part, text: part }));
      else if (part) box.append(document.createTextNode(part));
    });
    box.addEventListener('paste', (e) => {  // plain words only
      e.preventDefault();
      document.execCommand('insertText', false, (e.clipboardData || window.clipboardData).getData('text/plain'));
    });
    return box;
  }

  function readEditor(box) {
    let out = '';
    const walk = (node) => {
      node.childNodes.forEach((child) => {
        if (child.nodeType === 3) out += child.nodeValue;
        else if (child.nodeType === 1 && child.dataset && child.dataset.n) out += ' [[' + child.dataset.n + ']] ';
        else if (child.nodeType === 1 && child.tagName === 'BR') out += ' ';
        else if (child.nodeType === 1) { out += ' '; walk(child); }
      });
    };
    walk(box);
    return out.replace(/ /g, ' ').replace(/\s+/g, ' ').trim();
  }

  function readEditorSlides() {
    return Array.from($('bible-edit-list').querySelectorAll('.bp-slide')).map((row) => ({
      blocks: Array.from(row.querySelectorAll('.bp-text')).map((box) => ({ lang: box.lang, text: readEditor(box) })).filter((b) => b.text),
    })).filter((slide) => slide.blocks.length);
  }

  function drawEditor(slides, focus) {
    const list = $('bible-edit-list');
    const editing = bible.editing;
    const ref = editing.reference;
    list.replaceChildren(...slides.map((slide, i) => {
      const thumb = el('div', { class: 'bp-thumb' });
      const refresh = () => thumb.replaceChildren(stage(slideHtml(readSlide(), { ref, layout: editing.layout, reference: editing.refMode }), { footer: editing.refMode === 'footer' ? ref : '' }));
      const blocks = slide.blocks.map((block) => {
        const box = editorFor(block);
        box.addEventListener('input', () => { editing.changed = true; clearTimeout(box.timer); box.timer = setTimeout(refresh, 250); });
        return el('div', { class: 'bp-block' }, el('span', { class: 'bp-lang muted', text: block.lang === 'km' ? 'Khmer' : 'English' }), box);
      });
      const row = el('div', { class: 'bp-slide', 'data-i': i },
        el('div', { class: 'bp-num', text: String(i + 1) }), thumb, el('div', { class: 'bp-blocks' }, blocks),
        el('div', { class: 'bp-tools' },
          el('button', { type: 'button', class: 'link-btn small', disabled: i === slides.length - 1, title: 'Put the next slide’s words on this one', onclick: () => joinNext(i) }, 'Join with next'),
          el('button', { type: 'button', class: 'link-btn small', disabled: slides.length === 1, onclick: () => removeSlide(i) }, 'Delete slide')));
      const readSlide = () => ({ blocks: Array.from(row.querySelectorAll('.bp-text')).map((box) => ({ lang: box.lang, text: readEditor(box) })) });
      refresh();
      return row;
    }));
    if (focus != null && list.children[focus]) list.children[focus].scrollIntoView({ block: 'center' });
  }

  function joinNext(i) {
    const slides = readEditorSlides();
    if (!slides[i + 1]) return;
    const merged = { blocks: [] };
    [slides[i], slides[i + 1]].forEach((slide) => slide.blocks.forEach((block) => {
      const same = merged.blocks.find((b) => b.lang === block.lang);
      if (same) same.text += ' ' + block.text; else merged.blocks.push({ lang: block.lang, text: block.text });
    }));
    slides.splice(i, 2, merged);
    bible.editing.changed = true;
    drawEditor(slides, i);
  }

  function removeSlide(i) {
    const slides = readEditorSlides();
    slides.splice(i, 1);
    bible.editing.changed = true;
    drawEditor(slides, Math.max(0, i - 1));
  }

  // edit the slides of the passage being chosen
  async function openEditor(index) {
    await buildSlides();
    if (!bible.slides.length) return;
    bible.editing = { mode: 'passage', reference: fullReference(), layout: bible.options.layout, refMode: bible.options.reference, changed: false };
    $('bible-edit-title').textContent = 'Edit slides · ' + fullReference();
    $('bible-edit-note').replaceChildren();
    $('bible-edit-reset').hidden = !bible.edits;
    $('bible-edit').hidden = false;
    drawEditor(JSON.parse(JSON.stringify(bible.slides)), index || 0);
  }

  // edit a passage already in the service (from the service flow's menu or the Live screen's Edit slides)
  async function editItem(id) {
    let data = null;
    try { data = await api('/api/sunday-prep/item/' + encodeURIComponent(id)); } catch (e) { data = null; }
    const info = data && data.data && data.data.sunday_prep_bible;
    if (!info) {
      toast('Only passages added from this Bible window can be edited here. Add it again from the Bible window to edit it.');
      return;
    }
    await open();
    bible.editing = { mode: 'item', id, reference: info.reference || data.title, layout: info.layout || 'stacked', refMode: info.reference_mode || 'footer', changed: false };
    $('bible-edit-title').textContent = 'Edit slides · ' + (info.reference || data.title);
    const layoutSel = el('select', { 'aria-label': 'Two versions', onchange: (e) => { bible.editing.layout = e.target.value; bible.editing.changed = true; drawEditor(readEditorSlides()); } },
      el('option', { value: 'stacked', text: 'Stacked' }), el('option', { value: 'side', text: 'Side by side' }));
    layoutSel.value = bible.editing.layout;
    const refSel = el('select', { 'aria-label': 'Reference', onchange: (e) => { bible.editing.refMode = e.target.value; bible.editing.changed = true; drawEditor(readEditorSlides()); } },
      el('option', { value: 'footer', text: 'Reference in the footer' }), el('option', { value: 'slide', text: 'Reference on each slide' }), el('option', { value: 'off', text: 'No reference' }));
    refSel.value = bible.editing.refMode;
    $('bible-edit-note').replaceChildren(layoutSel, refSel);
    $('bible-edit-reset').hidden = true;
    $('bible-edit').hidden = false;
    drawEditor(info.slides || [], 0);
  }

  async function finishEditing(save) {
    const editing = bible.editing;
    if (!editing) return;
    if (save) {
      const slides = readEditorSlides();
      if (!slides.length) { toast('A passage needs at least one slide with words'); return; }
      if (editing.mode === 'item') {
        try {
          await post('/api/sunday-prep/bible/edit', { id: editing.id, slides, layout: editing.layout, reference: editing.refMode });
          toast('Slides changed' + (app.state.liveId === editing.id ? ' (on the projector now)' : ''));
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
  const lookState = { draft: null, tags: null, sample: 'stacked', seq: 0 };

  async function openLook() {
    await loadLook(true);
    if (!bible.look) { toast('Couldn’t read the Bible look from OpenLP'); return; }
    lookState.draft = Object.assign({}, bible.look.look);
    lookState.tags = bible.look.tags;
    fillFontLists();
    fillLookControls();
    drawAbbreviations();
    $('bible-look').hidden = false;
    drawLookPreview();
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
    const text = { size: draft.size + ' pt', line: draft.line + '%', km_scale: draft.km_scale + '%' };
    $('look-controls').querySelectorAll('[data-show]').forEach((out) => { out.textContent = text[out.dataset.show] || ''; });
    $('look-controls').querySelector('[data-look="bg_color"]').disabled = draft.background !== 'color';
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
    const ref = bible.slides.length ? fullReference() : 'John 1:1–2 (KJV)';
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
      bible.look = await post('/api/sunday-prep/bible/look', { look: lookState.draft, abbreviations });
      const data = await api('/api/sunday-prep/bible/versions');
      bible.versions = data.versions || bible.versions;
      renderVersions();
      $('bible-look').hidden = true;
      toast('Bible look saved. Passages in the service now use it.');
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
    if (bible.options.second === name) { bible.options.second = ''; saveOptions(); }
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
      await loadLook();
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
    $('bible-edit').hidden = true;
    $('bible-look').hidden = true;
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
    $('bible-second').addEventListener('change', async (e) => { bible.options.second = e.target.value; saveOptions(); await loadSecond(); renderFoot(); });
    $('bible-layout').addEventListener('click', (e) => {
      const button = e.target.closest('button[data-layout]');
      if (!button) return;
      bible.options.layout = button.dataset.layout; saveOptions(); renderFoot();
    });
    $('bible-order').addEventListener('change', (e) => { bible.options.order = e.target.value; saveOptions(); renderFoot(); });
    $('bible-reference').addEventListener('change', (e) => { bible.options.reference = e.target.value; saveOptions(); renderFoot(); });
    $('bible-edit-open').addEventListener('click', () => openEditor(bible.current));
    $('bible-edit-done').addEventListener('click', () => finishEditing(true));
    $('bible-edit-cancel').addEventListener('click', () => finishEditing(false));
    $('bible-edit-reset').addEventListener('click', () => { bible.edits = null; finishEditing(false); toast('Back to the Bible’s own words'); });
    $('bible-look-open').addEventListener('click', openLook);
    $('look-cancel').addEventListener('click', () => { $('bible-look').hidden = true; });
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
    $('bible-clear').addEventListener('click', () => { bible.selected = new Set(); bible.anchor = null; markVerses(); });
    document.addEventListener('keydown', (e) => {
      if ((e.metaKey || e.ctrlKey) && !e.altKey && e.key.toLowerCase() === 'b') { e.preventDefault(); if (bible.open) close(); else open(); return; }
      if (!bible.open) return;
      if (e.key === 'Escape') {
        e.preventDefault();
        if (!$('bible-look').hidden) { $('bible-look').hidden = true; return; }
        if (!$('bible-edit').hidden) { finishEditing(false); return; }
        if (bible.view === 'read' && bible.book) openBook(bible.book);
        else if (bible.view === 'chapters') showBooks();
        else close();
        return;
      }
      const typing = /^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement && document.activeElement.tagName)
        || !!(document.activeElement && document.activeElement.isContentEditable) || !$('bible-edit').hidden || !$('bible-look').hidden;
      if (bible.view === 'read' && !typing && !e.metaKey && !e.ctrlKey) {
        if (e.key === 'ArrowRight') { const n = nextChapter(); if (n) { e.preventDefault(); openChapter(n.book, n.chapter); } }
        if (e.key === 'ArrowLeft') { const p = previousChapter(); if (p) { e.preventDefault(); openChapter(p.book, p.chapter); } }
      }
    });
  }

  bind();
  loadLook().then(() => { if (app.state.live && app.state.live.kind === 'bible') app.refreshService(); });
  window.AbundantBible = { open, close, isOpen: () => bible.open, libraryPanel, openPassage, editItem, stage };
})();
