/* Minimal, safe Markdown renderer for agent reports.
   Every piece of text is HTML-escaped first; only the syntax below is turned into markup, so document content can never
   inject HTML or scripts (spec §13). Citation groups like [S1, S3] become buttons that open the source drawer. */
(function () {
  const esc = (s) => s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');

  function inline(text, ctx) {
    // Tokens that must not be touched by emphasis rules are swapped for placeholders, then restored at the end.
    const keep = [];
    const hold = (html) => { keep.push(html); return `\u0000${keep.length - 1}\u0000`; };
    let s = esc(text);
    s = s.replace(/`([^`]+)`/g, (_, c) => hold(`<code>${c}</code>`));
    s = s.replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)(?:\s+&quot;[^&]*&quot;)?\)/g,      // http(s) links only
      (_, t, u) => hold(`<a href="${u}" target="_blank" rel="noopener noreferrer">${t}</a>`));
    s = s.replace(/https?:\/\/[^\s<)\]]+/g, (u) => hold(`<a href="${u}" target="_blank" rel="noopener noreferrer">${u}</a>`));
    s = s.replace(/\[(S\d+(?:\s*[,;]\s*S\d+)*)\]/g, (_, g) => hold('<span class="cites">' +
      g.split(/\s*[,;]\s*/).map((k) => {
        const src = ctx && ctx.sources && ctx.sources[k];
        const title = src ? esc(src.title) : I18N.t('This source is not in the session');
        return `<button type="button" class="cite${src ? '' : ' bad'}" data-cite="${k}" title="${title}">${k}</button>`;
      }).join('') + '</span>'));
    s = s.replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>');
    s = s.replace(/(^|[\s(])_([^_]+)_(?=[\s).,;:!?]|$)/g, '$1<em>$2</em>');
    s = s.replace(/(^|[\s(])\*([^*]+)\*(?=[\s).,;:!?]|$)/g, '$1<em>$2</em>');
    for (let n = 0; n < 3 && s.includes('\u0000'); n++) s = s.replace(/\u0000(\d+)\u0000/g, (_, i) => keep[+i]);
    return s;
  }

  function slug(t) {
    return 'h-' + t.toLowerCase().normalize('NFKD').replace(/[^\w\s-]/g, '').trim().replace(/\s+/g, '-').slice(0, 60);
  }

  function render(md, ctx) {
    md = md.replace(/<a id="[^"]*"><\/a>/g, '');            // anchors in stored reports: rebuilt below
    const lines = md.replace(/\r/g, '').split('\n');
    const out = [];
    const toc = [];
    let i = 0;
    const isTable = (l) => /^\s*\|.*\|\s*$/.test(l);
    while (i < lines.length) {
      const l = lines[i];
      if (!l.trim()) { i++; continue; }
      let m;
      if ((m = l.match(/^(#{1,4})\s+(.*)$/))) {
        const lvl = m[1].length, id = slug(m[2]);
        if (lvl === 2) toc.push({ id, text: m[2] });
        out.push(`<h${lvl} id="${id}">${inline(m[2], ctx)}</h${lvl}>`); i++; continue;
      }
      if (/^---+\s*$/.test(l)) { out.push('<hr>'); i++; continue; }
      if (isTable(l) && i + 1 < lines.length && /^\s*\|?\s*:?-{3,}/.test(lines[i + 1])) {
        const row = (r) => r.trim().replace(/^\||\|$/g, '').split('|').map((c) => c.trim());
        const head = row(l); i += 2;
        const body = [];
        while (i < lines.length && isTable(lines[i])) { body.push(row(lines[i])); i++; }
        out.push('<div class="table-wrap"><table><thead><tr>' + head.map((h) => `<th>${inline(h, ctx)}</th>`).join('') +
          '</tr></thead><tbody>' + body.map((r) => '<tr>' + r.map((c) => `<td>${inline(c, ctx)}</td>`).join('') + '</tr>').join('') +
          '</tbody></table></div>');
        continue;
      }
      if (/^>\s?/.test(l)) {
        const buf = [];
        while (i < lines.length && /^>\s?/.test(lines[i])) { buf.push(lines[i].replace(/^>\s?/, '')); i++; }
        out.push(`<blockquote>${inline(buf.join(' '), ctx)}</blockquote>`); continue;
      }
      if (/^\s*([-*]|\d+\.)\s+/.test(l)) {
        const ordered = /^\s*\d+\./.test(l);
        const items = [];
        while (i < lines.length && /^\s*([-*]|\d+\.)\s+/.test(lines[i])) {
          let item = lines[i].replace(/^\s*([-*]|\d+\.)\s+/, ''); i++;
          while (i < lines.length && lines[i].trim() && /^\s{2,}\S/.test(lines[i])) { item += ' ' + lines[i].trim(); i++; }
          items.push(`<li>${inline(item, ctx)}</li>`);
        }
        out.push(ordered ? `<ol>${items.join('')}</ol>` : `<ul>${items.join('')}</ul>`); continue;
      }
      const buf = [];
      while (i < lines.length && lines[i].trim() && !/^(#{1,4}\s|>|\s*[-*]\s|\s*\d+\.\s)/.test(lines[i]) && !isTable(lines[i])) {
        buf.push(lines[i].trim()); i++;
      }
      const text = buf.join(' ');
      const ref = text.match(/^\*\*\[(S\d+)\]\*\*/);
      out.push(ref ? `<p class="ref" id="ref-${ref[1].toLowerCase()}">${inline(text, ctx)}</p>` : `<p>${inline(text, ctx)}</p>`);
    }
    return { html: out.join('\n'), toc };
  }

  window.MD = { render, inline, esc };
})();
