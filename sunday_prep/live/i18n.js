/*
 * Khmer for the Live screen's own words (Settings > This computer only > Language). The slides themselves are never
 * changed. This is a FIRST DRAFT: a Khmer speaker should check it; fix any wording in the list below.
 *
 * Works by swapping any piece of text that matches an English entry exactly, including text drawn later.
 */
(() => {
  'use strict';
  const AL = window.AbundantLife;
  if (!AL) return;
  const { store } = AL;

  const KM = {
    'Present': 'បង្ហាញ', 'Service flow': 'លំដាប់កម្មវិធី', 'Libraries': 'បណ្ណាល័យ', 'Songs': 'ចម្រៀង', 'Bible': 'ព្រះគម្ពីរ',
    'Media': 'វីដេអូ', 'Presentations': 'បទបង្ហាញ', 'BACK': 'ថយក្រោយ', 'NEXT': 'បន្ទាប់', 'UP NEXT': 'បន្ទាប់ទៀត',
    'LIVE': 'កំពុងបង្ហាញ', 'PREVIEW': 'មើលជាមុន', 'Set list': 'បញ្ជីចម្រៀង', 'Band': 'ក្រុមតន្ត្រី', '+ Slide': '+ ស្លាយ',
    'Message': 'សារ', 'Sunday check': 'ពិនិត្យមុនកម្មវិធី', 'Timers': 'នាឡិកា', 'Pre-roll': 'មុនកម្មវិធី',
    'PRE-SERVICE': 'មុនកម្មវិធី', 'WORSHIP': 'ការថ្វាយបង្គំ', 'MESSAGE': 'ព្រះបន្ទូល', 'GIVING & COMMUNION': 'តង្វាយ និង ពិធីមហាសាក្រាម៉ង់',
    'CLOSING': 'បញ្ចប់', 'Output preview': 'អេក្រង់ចេញ', 'Projector': 'ម៉ាស៊ីនបញ្ចាំង', 'Confidence Monitor': 'អេក្រង់អ្នកដឹកនាំ',
    'Ask Claude': 'សួរ Claude', 'Close': 'បិទ', 'Settings': 'ការកំណត់', 'Edit song': 'កែចម្រៀង', 'Show on projector': 'បង្ហាញលើអេក្រង់',
    'Exit simple mode': 'ចេញពីរបៀបសាមញ្ញ', 'Save song': 'រក្សាទុកចម្រៀង', 'Save theme': 'រក្សាទុករចនាប័ទ្ម', 'Worship set': 'ការថ្វាយបង្គំ',
    'Service': 'កម្មវិធី', 'Reset': 'ចាប់ផ្ដើមវិញ', 'All good': 'ល្អទាំងអស់', 'Add after the live item': 'បន្ថែមបន្ទាប់ពីអ្វីដែលកំពុងបង្ហាញ',
    'Add at the end': 'បន្ថែមនៅចុងបញ្ចប់', '+ New': '+ ថ្មី', 'New folder': 'ថតឯកសារថ្មី', 'Search': 'ស្វែងរក',
    'Nothing live yet': 'មិនទាន់មានអ្វីបង្ហាញទេ', 'Click any slide below to jump to it': 'ចុចស្លាយខាងក្រោម ដើម្បីបង្ហាញវា',
    'View only': 'មើលតែប៉ុណ្ណោះ', 'Presenter': 'អ្នកបង្ហាញ', 'Keyboard shortcuts': 'ផ្លូវកាត់ក្ដារចុច', 'Next': 'បន្ទាប់', 'Done': 'រួចរាល់',
    '+ Part': '+ ផ្នែក', 'Select': 'ជ្រើសរើស', 'Copy from…': 'ចម្លងពី…', 'Undo': 'មិនធ្វើវិញ', 'Redo': 'ធ្វើឡើងវិញ', 'Duplicate': 'ចម្លង',
    'Remove': 'ដកចេញ', 'Move…': 'ផ្លាស់ទី…', 'Notes': 'កំណត់ចំណាំ', 'Minutes': 'នាទី', 'Name': 'ឈ្មោះ', 'Cancel': 'បោះបង់', 'Save': 'រក្សាទុក',
    'Keep editing': 'បន្តកែ', 'Close without saving': 'បិទដោយមិនរក្សាទុក', 'Show now': 'បង្ហាញឥឡូវ', 'Add after live': 'បន្ថែមបន្ទាប់',
    'Keep computers the same': 'រក្សាកុំព្យូទ័រឱ្យដូចគ្នា', 'Sync now': 'ធ្វើសមកាលកម្មឥឡូវ', 'Set it up…': 'រៀបចំ…', 'Start': 'ចាប់ផ្ដើម',
    'Newer version': 'កំណែថ្មីជាង', 'Open the newer version': 'បើកកំណែថ្មីជាង', 'Not now': 'មិនមែនឥឡូវទេ', 'Share this service': 'ចែករំលែកកម្មវិធីនេះ',
    'Add to end': 'បន្ថែមនៅចុង', 'Edit slides': 'កែស្លាយ', 'Highlight': 'រំលេច', 'Usual look': 'រចនាប័ទ្មធម្មតា', 'Clear': 'សម្អាត',
    '+ Add from another chapter': '+ បន្ថែមពីជំពូកផ្សេង', 'Verse numbers': 'លេខខ', 'New slide from here': 'ស្លាយថ្មីពីទីនេះ', '+ Empty slide': '+ ស្លាយទទេ',
    'Join with next': 'បញ្ចូលជាមួយបន្ទាប់', 'Delete slide': 'លុបស្លាយ',
    'Add a Bible…': 'បន្ថែមព្រះគម្ពីរ…', 'Choose a file…': 'ជ្រើសរើសឯកសារ…',
    'Camera': 'កាមេរ៉ា', 'Print…': 'បោះពុម្ព…', 'Turn on': 'បើក', 'Turn off': 'បិទ',
    'Finish': 'បញ្ចប់', 'Song': 'ចម្រៀង', 'Sections': 'ផ្នែក', 'Title': 'ចំណងជើង', 'Writers': 'អ្នកនិពន្ធ',
  };
  const PLACEHOLDERS = { 'Search': 'ស្វែងរក', 'Find a song': 'ស្វែងរកចម្រៀង', 'Add a check…': 'បន្ថែមការពិនិត្យ…' };
  // text drawn by other scripts that we must not touch (slide words, song titles...)
  const SKIP = '.screen, .strip, #flow, .bp-text, .bp-thumb, .bible-body, #toast, .lib-list, .preview-wrap, #confidence, #outputs, .lyrics, .se-sections, textarea, input, select, code, kbd';

  let on = false;
  const original = new WeakMap();
  function translateNode(node) {
    if (node.nodeType !== 3 || !node.parentElement || node.parentElement.closest(SKIP)) return;
    const text = node.nodeValue.trim();
    const km = KM[text];
    if (km && on) {
      if (!original.has(node)) original.set(node, node.nodeValue);
      node.nodeValue = node.nodeValue.replace(text, km);
    }
  }
  function walk(root) {
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
    let node;
    while ((node = walker.nextNode())) translateNode(node);
    root.querySelectorAll && root.querySelectorAll('input[placeholder]').forEach((input) => {
      const km = PLACEHOLDERS[input.getAttribute('placeholder')];
      if (km && on) { input.dataset.enPlaceholder = input.getAttribute('placeholder'); input.setAttribute('placeholder', km); }
    });
  }
  const observer = new MutationObserver((changes) => {
    if (!on) return;
    for (const change of changes) {
      if (change.type === 'characterData') translateNode(change.target);
      change.addedNodes && change.addedNodes.forEach((n) => (n.nodeType === 3 ? translateNode(n) : n.nodeType === 1 && walk(n)));
    }
  });

  function apply(lang) {
    on = lang === 'km';
    document.documentElement.lang = on ? 'km' : 'en';
    document.documentElement.classList.toggle('lang-km', on);
    if (on) {
      walk(document.body);
      observer.observe(document.body, { subtree: true, childList: true, characterData: true });
    } else {
      observer.disconnect();
      location.reload();  // simplest way back to every English word
    }
  }

  const select = document.getElementById('st-lang');
  const saved = store.get('al-lang') || 'en';
  if (select) {
    select.value = saved;
    select.addEventListener('change', () => { store.set('al-lang', select.value); apply(select.value); });
  }
  if (saved === 'km') apply('km');
  AL.i18n = { KM, apply };
})();
