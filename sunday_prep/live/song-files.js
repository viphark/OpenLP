/*
 * Abundant Life Live: songs from and to other programs, and songs that are in the library twice.
 *
 * Import: the server reads the files and says what it found and what the library already has; the operator ticks the
 * songs to add; they go in a few at a time, so OpenLP keeps answering. Export makes a zip to download. "Find double
 * songs" shows songs with the same words side by side. (Server: lib/song_add.py.)
 */
(() => {
  'use strict';
  const AL = window.AbundantLife;
  if (!AL || !AL.control) return;
  const { el, toast, api } = AL;
  const { send, errorText } = AL.control;
  const AT_ONCE = 20;
  const plural = (n, one, many) => n.toLocaleString() + ' ' + (n === 1 ? one : many || one + 's');

  const body = el('div', { class: 'sf-body' });
  const heading = el('h2', { id: 'sf-title', text: 'Songs' });
  const status = el('p', { id: 'sf-say', class: 'muted', role: 'status' });
  const actions = el('div', { class: 'cd-actions' });
  const picker = el('input', { type: 'file', id: 'sf-file', multiple: true, hidden: true, 'aria-label': 'Song files' });
  const closer = el('button', { id: 'sf-close', class: 'chip small', type: 'button', text: 'Close' });
  const dialog = el('div', { id: 'song-files', class: 'find', role: 'dialog', 'aria-labelledby': 'sf-title', hidden: true },
    el('div', { class: 'find-box editor-box song-box' }, el('div', { class: 'cd-head' }, heading, closer), status, body, actions, picker));
  document.body.append(dialog);

  let busy = false;
  let showing = 0;  // an answer for a view that was left is not drawn
  function say(text, bad) { status.textContent = text || ''; status.classList.toggle('sf-bad', !!bad); }
  function show(title, ...nodes) {
    showing += 1;
    heading.textContent = title;
    body.replaceChildren(...nodes.filter(Boolean));
    actions.replaceChildren();
    say('');
    dialog.hidden = false;
    closer.focus();
    return showing;
  }
  function close() {
    if (busy) { say('Still adding songs: one moment…'); return; }
    showing += 1;
    dialog.hidden = true;
    body.replaceChildren();
  }
  closer.addEventListener('click', close);
  dialog.addEventListener('keydown', (e) => {
    if (e.key !== 'Escape' || !document.getElementById('menu').hidden) return;
    e.preventDefault();
    e.stopPropagation();
    close();
  });
  window.addEventListener('beforeunload', (e) => { if (busy) e.preventDefault(); });

  const wordsOf = (sections) => el('div', { class: 'sf-words' }, ...sections.map((s) => el('p', {}, el('b', { text: s.tag.toUpperCase() }),
    el('span', { text: s.text.replace(/\n?\[(--\}\{--|---)\]\n?/g, '\n').replace(/\{\/?[a-z0-9]{1,3}\}/gi, '') }))));

  // ----- importing --------------------------------------------------------------------------------------------------
  const HOW = [
    ['SongSelect', 'download the lyrics as a text file (.txt or .usr).'],
    ['ProPresenter', 'its song files: .pro (version 7 and later), .pro6, .pro5 or .pro4. Pick as many as you like, or a zip of the whole library folder.'],
    ['EasyWorship 6 and 7', 'pick Songs.db and SongWords.db together (in its Databases › Data folder), or a schedule (.ewsx).'],
    ['EasyWorship 2009', 'pick Songs.DB and Songs.MB together, or a schedule (.ews).'],
    ['OpenLP', 'songs.sqlite from the other computer, or exported songs (.xml).'],
    ['Others', 'OpenSong, OpenLyrics, ChordPro and plain text with the title on the first line.'],
  ];
  function chooseView() {
    show('Import songs', el('p', { text: 'Choose the files, and you’ll see what is in them before anything is added.' }),
      el('ul', { class: 'sf-how' }, ...HOW.map(([name, what]) => el('li', {}, el('b', { text: name + ': ' }), what))),
      el('p', { class: 'muted', text: 'Only bring in songs your church may use (your CCLI licence covers most worship songs).' }));
    actions.append(el('button', { id: 'sf-choose', class: 'nav next cd-primary', type: 'button', text: 'Choose files…', onclick: () => picker.click() }));
  }
  picker.addEventListener('change', () => { const files = [...picker.files]; picker.value = ''; if (files.length) importFiles(files); });

  async function importFiles(files) {
    if (busy) return;
    const now = show('Import songs');
    const size = files.reduce((n, f) => n + f.size, 0);
    if (size > 300 * 1024 * 1024) { chooseView(); say('That is over 300 MB. Send the files in parts.', true); return; }
    say('Reading ' + (files.length === 1 ? '“' + files[0].name + '”' : plural(files.length, 'file')) + '…');
    const form = new FormData();
    files.forEach((f) => form.append('file', f, f.name));
    let data;
    try {
      const answer = await fetch('/api/sunday-prep/song-files/read', { method: 'POST', headers: AL.state.token ? { Authorization: AL.state.token } : {}, body: form });
      data = await answer.json().catch(() => ({}));
      if (answer.status === 401) throw new Error('Sign in to OpenLP first (reload the page).');
      if (!answer.ok) throw new Error(data.error || 'The files couldn’t be read.');
    } catch (e) {
      if (now === showing) { chooseView(); say(e instanceof TypeError ? 'OpenLP didn’t answer. Try again.' : e.message, true); }
      return;
    }
    if (now === showing) checkView(data);
  }

  const KNOWN = { same: 'Already here', nearly: 'Already here, nearly the same', part: 'Shares its words with a song here', title: 'Same title, other words', ccli: 'Same CCLI number, other words' };
  function checkView(data) {
    const fresh = (s) => !s.twice && !(s.known && ['same', 'nearly', 'part'].includes(s.known.kind));
    const rows = data.songs.map((song) => {
      const box = el('input', { type: 'checkbox', checked: fresh(song), 'aria-label': 'Add ' + song.title });
      const mark = song.known ? el('span', { class: 'sf-mark' + (fresh(song) ? '' : ' have'), text: KNOWN[song.known.kind], title: 'In the library: ' + song.known.title })
        : song.twice ? el('span', { class: 'sf-mark have', text: 'Twice in these files' }) : el('span', { class: 'sf-mark new', text: 'New' });
      const words = el('button', { class: 'link-btn small', type: 'button', text: 'Words', 'aria-expanded': 'false', 'aria-label': 'Show the words of ' + song.title, onclick: async () => {
        const open = node.querySelector('.sf-words');
        words.setAttribute('aria-expanded', String(!open));
        if (open) { open.remove(); return; }
        try { node.append(wordsOf((await send('song-files/look', { token: data.token, n: song.n })).sections)); } catch (e) { say(errorText(e, 'Couldn’t show the words.'), true); }
      } });
      const node = el('div', { class: 'sf-row', role: 'listitem' }, el('label', {}, box, el('span', { class: 'sf-song' }, el('b', { text: song.title }),
        el('small', { text: [song.authors.join(', '), song.words.replace(/\n/g, ' / ')].filter(Boolean).join(' · ') }))), mark, words);
      box.addEventListener('change', count);
      return { song, box, node };
    });
    const folders = [...new Set([...AL.songFolders(), ...data.folders])].sort((a, b) => a.localeCompare(b));
    const here = AL.libraryFolder();
    const folder = el('select', { id: 'sf-folder' }, el('option', { value: '', text: 'No folder' }), ...folders.map((f) => el('option', { value: f, text: f, selected: f === here })));
    const theirs = new Set(data.songs.flatMap((s) => s.folders));
    const own = el('input', { type: 'checkbox', id: 'sf-own' });
    const tick = (test) => { rows.forEach((r) => { r.box.checked = test(r.song); }); count(); };
    const have = data.songs.filter((s) => !fresh(s)).length;
    show('Import songs',
      el('p', { id: 'sf-found' }, el('b', { text: 'Found ' + plural(data.songs.length, 'song') + '. ' }), have ? plural(have, 'is', 'are') + ' already in the library or here twice, so not ticked.' : ''),
      data.problems.length ? el('details', { class: 'sf-problems', open: data.problems.length < 4 }, el('summary', { text: plural(data.problems.length, 'thing') + ' to know' }),
        el('ul', {}, ...data.problems.map((p) => el('li', { text: p })))) : null,
      data.songs.length > 1 ? el('div', { class: 'sf-tools' }, el('button', { class: 'link-btn small', type: 'button', text: 'Tick the new ones', onclick: () => tick(fresh) }),
        el('button', { class: 'link-btn small', type: 'button', text: 'Tick all', onclick: () => tick(() => true) }), el('button', { class: 'link-btn small', type: 'button', text: 'Tick none', onclick: () => tick(() => false) })) : null,
      el('div', { class: 'sf-list', role: 'list' }, ...rows.map((r) => r.node)));
    const add = el('button', { id: 'sf-add', class: 'nav next cd-primary', type: 'button', onclick: () => addSongs(data, rows, folder.value, own.checked) });
    actions.replaceChildren(...[el('label', { class: 'sf-folder' }, 'Put them in ', folder),
      theirs.size ? el('label', { class: 'lp-check', title: [...theirs].slice(0, 20).join(', ') }, own, ' Also make ' + (theirs.size === 1 ? 'the folder “' + [...theirs][0] + '”' : 'their own ' + theirs.size + ' folders')) : null, add].filter(Boolean));
    count();
    function count() {
      const n = rows.filter((r) => r.box.checked).length;
      add.disabled = !n;
      add.textContent = n ? 'Add ' + plural(n, 'song') : 'Tick a song to add it';
    }
  }

  async function addSongs(data, rows, folder, own) {
    const picks = rows.filter((r) => r.box.checked).map((r) => r.song.n);
    if (!picks.length || busy) return;
    busy = true;
    const inputs = [...dialog.querySelectorAll('.sf-body input, .sf-body button, .cd-actions input, .cd-actions select, .cd-actions button')];
    inputs.forEach((n) => { n.disabled = true; });
    const problems = [];
    let added = 0;
    try {
      for (let i = 0; i < picks.length; i += AT_ONCE) {
        say('Adding songs: ' + (i + 1) + ' of ' + picks.length + '…');
        const part = { token: data.token, songs: picks.slice(i, i + AT_ONCE), folder, own_folders: own, last: i + AT_ONCE >= picks.length };
        const done = await send('song-files/add', part).catch((e) => {  // once more: songs already in aren't added twice
          if (!(e instanceof TypeError)) throw e;
          return new Promise((go) => { setTimeout(go, 1500); }).then(() => send('song-files/add', part));
        });
        added += done.added.length;
        problems.push(...done.problems);
      }
    } catch (e) { problems.push(errorText(e, 'OpenLP stopped answering.')); }
    busy = false;
    inputs.forEach((n) => { n.disabled = false; });
    AL.reloadSongs();
    const summary = 'Added ' + plural(added, 'song') + (folder ? ' to ' + folder : '');
    if (!problems.length) { close(); toast(summary + '.'); return; }
    show('Import songs', el('p', { text: summary + '. These didn’t go in:' }), el('ul', { class: 'sf-how' }, ...problems.map((p) => el('li', { text: p }))));
  }

  // ----- exporting --------------------------------------------------------------------------------------------------
  const KINDS = [
    ['openlyrics', 'A full copy, for OpenLP (OpenLyrics)', 'Keeps the order, chords, folders and slide breaks. ALLive can import it again.'],
    ['text', 'For ProPresenter, EasyWorship and others (plain text)', 'The words with “Verse 1”, “Chorus”…, the writers and the CCLI number. No chords or order.'],
  ];
  function exportView(song) {
    const folder = AL.songFolders().includes(AL.libraryFolder()) ? AL.libraryFolder() : '';
    const now = show(song ? 'Export “' + song.title + '”' : 'Export songs');
    const choice = (name, value, label, about, checked) => el('label', { class: 'sf-choice' }, el('input', { type: 'radio', name, value, checked, onchange: link }),
      el('span', {}, el('b', { text: label }), about ? el('small', { text: about }) : null));
    const go = el('a', { id: 'sf-export', class: 'nav next cd-primary', download: '', text: song ? 'Download it' : 'Download a zip', onclick: () => { toast('The download starts in a moment'); } });
    body.append(...KINDS.map(([kind, label, about], i) => choice('sf-kind', kind, label, about, i === 0)));
    if (folder && !song) body.append(el('hr'), choice('sf-which', '', 'All songs', '', false), choice('sf-which', folder, 'Only the songs in ' + folder, '', true));
    body.append(el('p', { class: 'muted', text: 'Share song words only with people whose own licence covers them.' }));
    actions.append(go);
    link();
    if (now === showing) (body.querySelector('input') || closer).focus();
    function link() {
      const value = (name) => (body.querySelector('input[name="' + name + '"]:checked') || { value: '' }).value;
      go.href = '/api/sunday-prep/song-files/export?kind=' + value('sf-kind') + (song ? '&id=' + song.id : '&folder=' + encodeURIComponent(value('sf-which')));
    }
  }

  // ----- double songs -----------------------------------------------------------------------------------------------
  const GROUPS = { same: 'The same words', nearly: 'Nearly the same words', part: 'One has all the words of the other, and more',
    title: 'Same title, other words: perhaps another version or a translation', ccli: 'Same CCLI number, other words: perhaps a translation' };
  async function doubles() {
    const now = show('Double songs');
    say('Comparing the words of every song…');
    let data;
    try { data = await api('/api/sunday-prep/song-duplicates'); } catch (e) { if (now === showing) say(errorText(e, 'Couldn’t compare the songs.'), true); return; }
    if (now !== showing) return;
    let left = data.groups;
    const list = el('div', { class: 'sf-groups' });
    const more = el('button', { class: 'chip', type: 'button', onclick: () => { limit += 30; draw(); } });
    let limit = 30;
    const count = () => {
      say(left.length ? 'Compared ' + plural(data.songs, 'song') + ': ' + plural(left.length, 'group') + ' to look at.' : 'No double songs among ' + plural(data.songs, 'song') + '.');
      const exact = left.filter((g) => g.kind === 'same').length;
      actions.replaceChildren(...(exact > 1 ? [allSame(exact)] : []));
    };
    const drop = (group) => { left = left.filter((g) => g !== group); draw(); closer.focus(); };
    const draw = () => {
      for (const group of left) group.node = group.node || groupNode(group);
      list.replaceChildren(...left.slice(0, limit).map((g) => g.node));
      more.hidden = left.length <= limit;
      more.textContent = 'Show more (' + (left.length - limit) + ')';
      count();
    };
    const keepIn = (group, keep) => send('song-duplicates/keep', { keep, remove: group.songs.map((s) => s.id).filter((id) => id !== keep) });
    // a song can be in more than one group: those with a song that has gone are left out
    const gone = (ids) => { left = left.filter((g) => !g.songs.some((s) => ids.includes(s.id))); };
    function allSame(n) {
      const button = el('button', { id: 'sf-all-same', class: 'chip', type: 'button', text: 'Keep one of each in all ' + n + ' groups with the same words', onclick: async () => {
        if (!button.dataset.sure) {
          button.dataset.sure = '1';
          button.textContent = 'Really? The others can be brought back later';
          return;
        }
        busy = button.disabled = true;
        try {
          for (const group of left.filter((g) => g.kind === 'same')) {
            if (!left.includes(group)) continue;
            say('Tidying up “' + group.songs[0].title + '”…');
            await keepIn(group, group.songs[0].id);
            left = left.filter((g) => g !== group);
            gone(group.songs.slice(1).map((s) => s.id));
          }
          draw();
        } catch (e) { draw(); say(errorText(e, 'OpenLP stopped answering.'), true); }
        busy = false;
        AL.reloadSongs();
      } });
      return button;
    }
    function groupNode(group) {
      const name = 'sf-keep-' + group.songs.map((s) => s.id).join('-');
      const problem = el('span', { class: 'sf-bad', role: 'status' });
      const run = async (e, work) => {
        const buttons = [...node.querySelectorAll('button')];
        buttons.forEach((b) => { b.disabled = true; });
        try { await work(); } catch (error) { problem.textContent = errorText(error, 'That didn’t work.'); buttons.forEach((b) => { b.disabled = false; }); }
      };
      const others = group.songs.length > 2 ? 'the other ' + (group.songs.length - 1) : 'the other one';
      const node = el('section', { class: 'sf-group' }, el('h3', { text: GROUPS[group.kind] }),
        el('div', { class: 'sf-cards' }, ...group.songs.map((song, i) => el('label', { class: 'sf-card' },
          el('span', { class: 'sf-keep' }, el('input', { type: 'radio', name, value: String(song.id), checked: i === 0 }), el('b', { text: song.title })),
          el('small', { text: [song.authors.join(', ') || 'no writers', song.ccli ? 'CCLI ' + song.ccli : 'no CCLI number', song.copyright ? '© ' + song.copyright : null, song.chords ? 'chords' : null,
            song.order ? 'order ' + song.order.toUpperCase() : 'no order', song.folders.join(', ') || null, song.added ? 'added ' + song.added : null].filter(Boolean).join(' · ') }), wordsOf(song.sections)))),
        el('div', { class: 'sf-tools' }, el('button', { class: 'chip', type: 'button', text: 'Keep the chosen one, remove ' + others, onclick: (e) => run(e, async () => {
          const keep = Number(node.querySelector('input:checked').value);
          const done = await keepIn(group, keep);
          gone(group.songs.map((s) => s.id).filter((id) => id !== keep));
          drop(group);
          AL.reloadSongs();
          toast('Kept “' + done.kept + '”. The other is under ⋯ → Bring back a deleted song.');
        }) }), el('button', { class: 'chip', type: 'button', text: 'They’re different: keep ' + (group.songs.length > 2 ? 'all' : 'both'), onclick: (e) => run(e, async () => {
          await send('song-duplicates/different', { ids: group.songs.map((s) => s.id) });
          drop(group);
        }) }), problem));
      return node;
    }
    body.append(el('p', { class: 'muted', text: 'The one you keep also gets the other’s folders, and its CCLI number, copyright and writers if it has none. Songs already in a service stay there.' }), list, more);
    draw();
  }

  // ----- where to find them ------------------------------------------------------------------------------------------
  const button = document.getElementById('lib-more');
  button.addEventListener('click', (e) => {
    e.stopPropagation();
    const none = !(AL.state.library.catalog || []).length;
    AL.showMenu(button, [{ heading: 'Songs' }, { label: 'Import songs from another program…', action: chooseView },
      { label: 'Export songs…', disabled: none, action: () => exportView() }, { label: 'Find double songs…', disabled: none, action: doubles },
      'sep', { label: 'Bring back a deleted song…', action: () => setTimeout(() => AL.control.deletedSongs(button)) }]);
  });
  AL.control.importSongs = importFiles;
  AL.control.exportSong = exportView;
})();
