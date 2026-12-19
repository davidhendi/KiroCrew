// The `read` op's html format for `snapshot_walker.js`: a scrubbed copy of one
// document's light DOM, and the root's drawn text. Not a script on its own: for
// an html read alone, `ops_walker._load_walker` splices it into the walker at the
// walker's include line (the whole walker rides on every call's 64 KiB IPC
// line, so the other calls skip it). It runs in the walker's closure and uses
// its helpers (`scanFrames`, `secretish`, `secretEditable`, `capJsonSize`).
// Keep it to function and `var` declarations, and the one assignment at its
// end. Its strings take single quotes: a double quote costs two bytes on that
// JSON line.
  // A parsed path with the value of each `;name=value` path parameter
  // (`;jsessionid=`) blanked up to the next `/` or `;`, and everything after a
  // percent-encoded `?` or `#` (any depth: `%3F`, `%253F`) dropped, since the
  // parser leaves an encoded query inside the path, `&` and `=` encoded too.
  function scrubPath(p) {
    var m = /%(25)*(3f|23)/i.exec(p);
    if (m) p = p.slice(0, m.index + m[0].length);
    return p.replace(/;([^=\/;]*)=[^\/;]*/g, ';$1=');
  }

  // A URL as the browser's own parser reads it against `base`, the base URL
  // of the read root's own document, so every spelling it accepts (`\` for
  // `/`, tabs, leading controls, `@` inside a password) is read the same way
  // here. An `http:` or `https:` URL comes back absolute as its scheme, host
  // and path (`scrubPath`), with no userinfo, query or fragment. Any other
  // scheme (`data:`, `javascript:`, `blob:`, `mailto:`) keeps only the scheme
  // and its colon, since the rest is the payload. A value the parser refuses
  // is blanked whole. An empty value stays as written, for HTML's own rules to
  // read: an empty form action is the form's own document, not the base.
  function scrubUrl(v, base) {
    if (v === '') return '';
    var u;
    try { u = new URL(v, base); } catch (e) { return ''; }
    if (u.protocol !== 'http:' && u.protocol !== 'https:') return u.protocol;
    return u.protocol + '//' + u.host + scrubPath(u.pathname);
  }

  // The attributes an html read keeps, matched on the full lowercased name,
  // never a pattern; every other one (`data-*`, `style`, `on*`, `srcset`,
  // `value`, `content`, a custom name) is removed. Free text kept here
  // (`title`, `alt`, `aria-label`) gets only the gateway's redaction, as page
  // text does.
  // A table of the names in the space-separated *list*, each after *prefix*,
  // added to *table* (a new one if none).
  function names(list, prefix, table) {
    table = table || {};
    list.split(' ').forEach(function (n) { table[(prefix || '') + n] = 1; });
    return table;
  }
  var KEPT_ATTRS = names(
    'label labelledby describedby description details hidden expanded selected checked' +
    ' pressed disabled current haspopup controls owns level live atomic relevant busy modal' +
    ' required invalid errormessage readonly sort orientation multiselectable autocomplete' +
    ' activedescendant valuemin valuemax posinset setsize colcount colindex colspan rowcount' +
    ' rowindex rowspan roledescription placeholder keyshortcuts', 'aria-', names(
      'id class role name type for lang dir hidden title alt placeholder tabindex disabled' +
      ' checked selected readonly required multiple open popover method rel target width' +
      ' height colspan rowspan headers scope label'));
  // Attributes whose value is a URL, rebuilt by `scrubUrl`; a `base` keeps none.
  var URL_ATTRS = names('href src action formaction poster cite xlink:href');
  var RAW_TEXT_TAGS = names('script style xmp iframe noembed noframes noscript plaintext textarea');
  function owns(table, key) { return {}.hasOwnProperty.call(table, key); }
  // What the serializer writes as a reference in an attribute value: `&quot;`
  // would hide `{"api_key":"..."}` from the redactor, which reads it in text.
  var ESCAPED = /["&<>\u00a0]/;
  // The native getter of `C.prototype[k]`, undefined where the engine has none
  // (happy-dom has no `assignedSlot`).
  function getter(C, k) { var d = Object.getOwnPropertyDescriptor(C.prototype, k); return d && d.get; }
  // The native getters and methods: a form's control named `attributes`,
  // `parentNode`, `parentElement`, `closest`, `assignedSlot`, `innerText` or
  // `checkVisibility` shadows the member.
  var ATTRS = getter(Element, 'attributes'), UP = getter(Node, 'parentNode'), PARENT = getter(Node, 'parentElement');
  var CLOSEST = Element.prototype.closest, CV = Element.prototype.checkVisibility;
  var TYPE = getter(Node, 'nodeType'), HOST = getter(ShadowRoot, 'host');
  // `assignedSlot` by node type: an element's (1), a text's (3) and a CDATA
  // section's (4), which a page can adopt from an XML document.
  var TS = getter(Text, 'assignedSlot'), SLOT = [0, getter(Element, 'assignedSlot'), 0, TS, TS];
  var IT = getter(HTMLElement, 'innerText'), DV = getter(Document, 'defaultView');

  // One step of `insideSecretEditable`'s climb, read through native getters:
  // on a form, a control named `assignedSlot` or `parentNode` shadows the
  // member, and the shared climb, which the text read keeps, goes round the
  // form forever. A document's `defaultView` too: an element named
  // `defaultView` shadows it (happy-dom has no getter).
  function up(n) {
    var t = TYPE.call(n), g = SLOT[t];
    return g && g.call(n) || UP.call(n) ||
      (t == 11 ? HOST.call(n) : t == 9 && (n = DV ? DV.call(n) : n.defaultView) && n.frameElement);
  }
  // `insideSecretEditable`, stopping where it stops.
  function inSecret(n) {
    for (; n; n = up(n)) if (secretEditable(n)) return true;
    return false;
  }

  // Removed through the element's own attribute map by namespace and local
  // name, whose methods no form control shadows, never `removeAttribute(name)`,
  // which lowercases the name it looks for, so a mixed-case name set by script
  // would stay. An engine that splits a prefix off a name the HTML parser read
  // refuses that lookup; there the Attr node goes. An `is` is emptied, never
  // removed: with none, the serializer writes the element's own `is` value,
  // which the parser took from it and no member reads back.
  function dropAttr(el, attr) {
    if (attr.name.toLowerCase() === 'is') { attr.value = ''; return; }
    try { ATTRS.call(el).removeNamedItemNS(attr.namespaceURI, attr.localName); } catch (e) { Element.prototype.removeAttributeNode.call(el, attr); }
  }
  function strip(el) { [].slice.call(ATTRS.call(el)).forEach(function (t) { dropAttr(el, t); }); }

  // Keep only the listed attributes of one copied element, URLs rebuilt, and
  // only a value the serializer writes as is (`ESCAPED`); a `class` first loses
  // each token that is not, and goes when none is left. Written through the
  // Attr node, never `setAttribute(name)`: the HTML parser accepts names such
  // as `@keydown` that an engine checking the XML Name rule refuses there,
  // which would fail the whole read.
  function scrubAttrs(el, tag, base) {
    var attrs = [].slice.call(ATTRS.call(el));
    for (var a = 0; a < attrs.length; a++) {
      var attr = attrs[a], name = attr.name.toLowerCase(), url = owns(URL_ATTRS, name) && tag !== 'base';
      if (url) attr.value = scrubUrl(attr.value, base);
      if (name === 'class') attr.value = attr.value.split(/[\t\n\f\r ]+/).filter(function (c) { return c && !ESCAPED.test(c); }).join(' ');
      if (!(url || owns(KEPT_ATTRS, name)) || ESCAPED.test(attr.value) || name === 'class' && !attr.value) dropAttr(el, attr);
    }
  }

  // Scrub one copied subtree in place: script, style and the other raw-text
  // bodies, every attribute off the list, comments and processing
  // instructions (a page's script can make one; the serializer writes its
  // data), each through its own `remove`, which no form control shadows as
  // one named `removeChild` shadows its parent's, and the same inside every
  // `template`'s content. No secret check
  // runs here: those ran on the live nodes (`blankProtected`), which
  // `template` content is not part of. Last, every `selectedcontent` is
  // emptied: it holds only the engine's copy of the chosen option, which the
  // read keeps, and a change to an option can make the engine copy it there
  // again as new nodes.
  function scrubCopy(top, base) {
    var els = [].slice.call(top.querySelectorAll('*'));
    if (top.nodeType === 1) els.unshift(top);
    els.forEach(function (el) { scrubEl(el, base); });
    var doc = top.ownerDocument || top;
    var notes = [], walk = doc.createTreeWalker(top, 128 | 64);
    while (walk.nextNode()) notes.push(walk.currentNode);
    for (var c = 0; c < notes.length; c++) notes[c].remove();
    els.forEach(function (el) { if (el.localName === 'selectedcontent') empty(doc, el); });
  }

  function scrubEl(el, base) {
    var tag = (el.localName || '').toLowerCase();
    // The HTML parser keeps fallback markup in raw-text bodies as one text
    // node, so a field-by-field scrub cannot reach credentials inside it.
    if (owns(RAW_TEXT_TAGS, tag)) el.textContent = '';
    scrubAttrs(el, tag, base);
    if (tag === 'template' && el.content) scrubCopy(el.content, base);
  }

  // Empty every copied text the text read withholds, judged on the live node
  // before the copy loses an attribute (`secretish` reads `autocomplete` and
  // the quick-ask marker): text in, slotted into or inheriting
  // `contenteditable` from a secret-named editable field (`inSecret`); every
  // text under a secret-named `select`, whose elements also lose every
  // attribute; and text the page does not draw: under an element with
  // `display: none` or `content-visibility: hidden` or in a closed `details`
  // but its first `summary` (`gone`; under a ref, an ancestor of the root
  // counts too, climbed as `inSecret` climbs, through a slot, a shadow host
  // and a frame element, whose own `visibility` counts as well); whose parent's `visibility` is not `visible` (it inherits, so a
  // child that restores it keeps its text; a slotted text takes its slot's);
  // not all white space under content a `content-visibility: auto` element
  // skips off screen; or not all white space with no box of its own, or in
  // an option of a `select` (`inOption`), whose closed options draw none, with
  // no box of that select's own. Every element stays, with the attributes `scrubCopy` keeps, but
  // those in a secret-named editable field, which is emptied whole, and one
  // slotted into such a field from outside the copy, which goes whole. The
  // deep copy walks in the same order as the original, and a copy whose nodes
  // do not pair is emptied whole. Nothing changes until the walk ends, and
  // every text is emptied before an attribute goes, so what the engine copies
  // into a `selectedcontent` when an option loses `selected` holds no text. A
  // node is emptied or removed through a Range of `doc`: a form's control
  // named `textContent` shadows that setter, as one named `parentNode`
  // shadows the parent `gone` reads, so that is read through `UP`.
  function blankProtected(live, copy, doc) {
    var ld = live.ownerDocument || document, a = ld.createTreeWalker(live, 13), b = doc.createTreeWalker(copy, 13);
    var hits = [], cut = [], bare = [], gone = new Set(), unseen = new Set(), lr = ld.createRange();
    var n, m, s, t;
    for (t = live, n = up(live); n; t = n, n = up(n)) {
      if (TYPE.call(n) !== 1) continue;
      s = window.getComputedStyle(n);
      if (s.display == 'none' || s.contentVisibility == 'hidden' || inClosedBody(n, t) ||
        TYPE.call(t) === 9 && s.visibility != 'visible') gone.add(UP.call(live));
    }
    for (n = a.currentNode, m = b.currentNode; n && m; n = a.nextNode(), m = b.nextNode()) {
      if (n.nodeType !== m.nodeType || n.localName !== m.localName) break;
      // The select a node lies under, searched from its parent element through
      // the native `PARENT` and `CLOSEST`: a select is not under itself, so it
      // keeps its own attributes.
      var p = PARENT.call(n), select = p && CLOSEST.call(p, 'select');
      if (select && secretish(select)) (n.nodeType !== 1 ? hits : bare).push(m);
      // An element strictly inside a protected field goes with its
      // attributes; the field itself keeps the ones `scrubCopy` keeps.
      // A slotted text draws where its slot is, so its visibility is the slot's;
      // its host still decides `gone`. An engine with no `checkVisibility`
      // skips the `content-visibility: auto` rule. A text's own range box, the
      // text read's rule, measured with no climb: a climb reads a `parentNode`
      // that a form's control can shadow. An option's text takes its select's.
      if (inSecret(n)) (n.nodeType === 1 && inSecret(up(n)) ? cut : hits).push(m);
      else if (n.nodeType !== 1 && (gone.has(n) || ((t = n.assignedSlot) ?
        gone.has(n.parentNode) || window.getComputedStyle(t).visibility != 'visible' : unseen.has(n.parentNode)) ||
        /\S/.test(n.data) && (CV && CV.call(p) && !CV.call(p, { contentVisibilityAuto: true }) ||
        (inOption(p, select) ? lr.selectNode(select) : lr.selectNodeContents(n), !lr.getClientRects().length)))) hits.push(m);
      if (n.nodeType === 1) {
        s = window.getComputedStyle(n);
        if (gone.has(UP.call(n)) || s.display == 'none' || s.contentVisibility == 'hidden') gone.add(n);
        // A `content-visibility: auto` element skipping what it holds has no
        // `innerText`, so its own texts go too.
        if (gone.has(n) || s.visibility != 'visible' || s.contentVisibility == 'auto' && !inner(n)) unseen.add(n);
        // A closed details draws its first summary child alone; a text child
        // goes in `gone` too. A details is no form, so no control shadows it.
        if (n.localName == 'details' && !n.hasAttribute('open')) {
          for (var i = 0, f = 0, c; (c = n.childNodes[i]); i++) if (f || c.localName != 'summary') gone.add(c); else f = 1;
        }
      }
    }
    if (n || m) hits = [copy];
    // Removed before any text is emptied: each keeps its parent until then.
    cut.forEach(function (x) { var r = doc.createRange(); r.selectNode(x); r.deleteContents(); });
    hits.forEach(function (x) { empty(doc, x); });
    bare.forEach(strip);
  }

  function empty(doc, x) { var r = doc.createRange(); r.selectNodeContents(x); r.deleteContents(); }

  // Whether `c`, a child of `d`, is in the body of a closed details, which
  // draws its first summary child alone. A details is no form, so no control
  // shadows it.
  function inClosedBody(d, c) {
    if (d.localName != 'details' || d.hasAttribute('open')) return false;
    for (var i = 0, x; (x = d.childNodes[i]); i++) if (x.localName == 'summary') return x !== c;
    return true;
  }

  // Whether `p`, the parent of a text under the select `s` (the nearest one,
  // or none), lies in an `option` of `s` with no `label`, which a select shows
  // in place of the option's text. A closed select draws no box for an
  // option's text but shows it while the select itself draws one; no other
  // text under it (a `button`, a stray text in it or in an `optgroup`) gets
  // that pass, and its `innerText` holds none; nor does an `option` or a
  // `select` of another namespace, which no select draws. An option is no
  // form, so no control shadows its `getAttribute`.
  function inOption(p, s) {
    var o = s && CLOSEST.call(p, 'option'), h = 'http://www.w3.org/1999/xhtml';
    return !!o && o.namespaceURI == h && s.namespaceURI == h && CLOSEST.call(o, 'select') === s && !o.getAttribute('label');
  }

  // `innerText` through the native getter: an element's own or, for one that
  // is not an HTML element, its nearest HTML ancestor's; '' with none.
  function inner(e) {
    for (; e; e = PARENT.call(e)) try { return IT.call(e); } catch (x) {}
    return '';
  }

  // Upper case (lower case reads context: a final sigma), compatibility forms
  // and marks folded, and every white space, soft hyphen and zero-width
  // character removed, so `text-transform` (a case, a locale's, `full-width`,
  // `math-auto`) and `innerText`'s spacing compare equal.
  function norm(s) { return s.normalize('NFKD').toUpperCase().replace(/[\s\u00ad\u0300-\u036f\u200b-\u200d\u2060]/g, ''); }

  // Empty each kept text (a CDATA section too) the drawn text `t` does not
  // hold in document order, each found at or after the end of the last one
  // found. No in-page member tells whether a closed shadow root draws a
  // slotted text, but `innerText` does. A text in an option of a `select`
  // (`inOption`) is not checked.
  function drawn(t, copy, doc) {
    var all = norm(t), at = 0, i, w = doc.createTreeWalker(copy, 4 | 8), s, p;
    while (w.nextNode()) {
      s = norm(w.currentNode.data);
      if (!s || inOption(p = PARENT.call(w.currentNode), CLOSEST.call(p, 'select'))) continue;
      if ((i = all.indexOf(s, at)) < 0) w.currentNode.data = ''; else at = i + s.length;
    }
  }

  // The root serialized from a copy in a document with no window: nothing in the
  // copy loads, runs or upgrades, and the live DOM is never touched. It is the
  // light DOM of one document, scrubbed (`blankProtected`, `scrubCopy`), each
  // kept text checked against the root's drawn text (`drawn`), which goes with
  // it as `text` for the gateway to find each secret in. The text takes half
  // the reply budget (the walker is built afresh on every call) and `read` cuts
  // the html to the other half; a cut text loses its last partial word, so no
  // prefix of a credential reads as a whole one, and says `truncated`.
  // `skippedFrames` counts the frames left out. Every URL resolves against the
  // root's own document; a `base` keeps no `href`. A root strictly inside a
  // protected field reads as nothing, its attributes and drawn text too.
  function readHtml(root) {
    root = root || document.documentElement;
    if (inSecret(up(root))) return { content: '', skippedFrames: 0, text: '' };
    var doc = document.implementation.createHTMLDocument(''), copy = doc.importNode(root, true);
    var all = inner(root), t = capJsonSize(all, READ_JSON_BUDGET /= 2), i = t.length, cut = i < all.length;
    // Scanned back by hand: `/\S*$/` backtracks through every long run.
    while (cut && i && t[i - 1].trim()) i--;
    t = t.slice(0, i);
    blankProtected(root, copy, doc);
    scrubCopy(copy, (root.ownerDocument || document).baseURI);
    drawn(t, copy, doc);
    var out = { content: copy.outerHTML || '', skippedFrames: scanFrames(root).seen, text: t };
    if (cut) out.truncated = true;
    return out;
  }
  // This half is spliced in only for an html read, so on this walker `read`
  // serializes instead of reading text.
  readText = readHtml;
