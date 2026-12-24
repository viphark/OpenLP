/*
 * The words for the MC, as points: each a short topic and what to say. Saved as plain text in the item's notes:
 *
 *   # Why we give
 *   We give because God first gave to us.
 *
 * A line starting with "# " opens a point ("#" alone: a point without a topic). Words without any such line are one
 * point per paragraph. Used by the Live screen, where they are typed (flow.js), and by the MC screen (mc.js).
 */
window.SpeakerPoints = (() => {
  'use strict';
  const TOPIC = /^#(?:\s+(.*))?$/;
  const topicOf = (line) => { const m = TOPIC.exec(line.trim()); return m ? (m[1] || '').trim() : null; };
  const trim = (text) => text.replace(/^(?:[ \t]*\n)+/, '').replace(/\s+$/, '');
  const paragraphs = (text) => text.split(/\n[ \t]*\n/).map(trim).filter(Boolean);

  function parse(text) {
    const lines = String(text || '').replace(/\r\n?/g, '\n').split('\n');
    if (!lines.some((line) => topicOf(line) !== null)) return paragraphs(lines.join('\n')).map((words) => ({ topic: '', words }));
    const points = [];
    let point = { topic: '', words: [] };
    const close = () => {
      const words = trim(point.words.join('\n'));
      if (point.topic || words) points.push({ topic: point.topic, words });
    };
    lines.forEach((line) => {
      const topic = topicOf(line);
      if (topic === null) { point.words.push(line); return; }
      close();
      point = { topic, words: [] };
    });
    close();
    return points;
  }
  function format(points) {
    const kept = points.map((p) => ({ topic: p.topic.replace(/\s+/g, ' ').trim(), words: trim(p.words.replace(/\r\n?/g, '\n')) }))
      .filter((p) => p.topic || p.words);
    const plain = kept.every((p) => !p.topic && paragraphs(p.words).length === 1);
    return kept.map((p) => (plain ? p.words : ('# ' + p.topic).trim() + (p.words ? '\n' + p.words : ''))).join('\n\n');
  }
  return { parse, format, paragraphs, topicOf };
})();
