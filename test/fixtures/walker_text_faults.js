// A fault in each step of the walker's text reader, once and on every call: the read must
// go on, show no secret and nothing hidden, and give each ordinary word once whatever
// layout rule fails.
//
// An expression: `(source, layout, other) => rows`, a row being `{ step, when, fired,
// text, lost, shown }`. *source* is the walker. *layout* names the steps that only shape
// the text; *other* the ones that say whether a node may be read at all, which leave a
// node out when they fail each time.
(source, layout, other) => {
  const VALUE = "493021", field = `<span role="textbox" id="otp">${VALUE}</span>`;
  const WORDS = ["Straße", "Second", "cell", "beside", "below", "kept", "line", "option", "Boxed", "last"];
  const page = `<p style="text-transform:uppercase">Straße Second ${field}</p>
    <table><tbody><tr><td>cell ${field}</td><td>beside</td></tr><tr><td>below</td></tr></tbody></table>
    <pre style="white-space:pre">kept  line ${field}</pre><p style="text-transform:lowercase">option<br>${field}</p>
    <div style="display:flex"><span>Boxed ${field}</span></div><p>last</p>
    <p style="display:none">Unseen</p><p style="visibility:hidden">Unseen ${field}</p>
    <div style="display:none">Unseen ${field}</div><div style="content-visibility:hidden"><b>Unseen</b></div><script type="text/plain" style="display:block">Unseen</script>`;
  // What a step calls: a function of the walker, or a member of the browser's.
  const members = {
    getComputedStyle: [window, "getComputedStyle"], checkVisibility: [Element.prototype, "checkVisibility"],
    getClientRects: [Element.prototype, "getClientRects"], rangeRects: [Range.prototype, "getClientRects"],
    innerText: [HTMLElement.prototype, "innerText"],
  };
  const rows = [];
  for (const step of [...layout, ...other]) for (const when of ["once", "each time"]) for (const inShadow of [false, true]) {
    let fired = 0, armed = false;
    const fault = () => {
      if (!armed || (when === "once" && fired)) return;
      fired++;
      throw new Error("a fault in " + step);
    };
    let text = source.replace("return api;", "api.renderedText = (node) => { pointers = null; return renderedText(node); }; return api;"), undo = () => {};
    if (members[step]) {
      const [owner, name] = members[step], own = Object.getOwnPropertyDescriptor(owner, name);
      const faulty = own && own.get ? { get() { fault(); return own.get.call(this); } }
        : { value: function (...args) { fault(); return new.target ? new own.value(...args) : own.value.apply(this, args); }, writable: true };
      if (own) { Object.defineProperty(owner, name, { configurable: true, ...faulty }); undo = () => Object.defineProperty(owner, name, own); }
    } else {
      const start = text.indexOf("function " + step + "("), body = text.indexOf("{", start) + 1;
      if (start < 0) throw new Error("the walker has no " + step);
      text = text.slice(0, body) + " fault();" + text.slice(body);
    }
    const walker = new Function("fault", `return (${text})`)(fault);
    let root = document.body;
    if (inShadow) {
      root.innerHTML = "<x-box></x-box>";
      root = root.firstElementChild.attachShadow({ mode: "open" });
    }
    root.innerHTML = page;
    let out;
    armed = true;
    try { out = walker.renderedText(root); } catch (e) { out = "threw " + e; }
    armed = false;
    undo();
    const seen = out.toUpperCase();
    // Each word stands once in the page: twice is the part read before the fault.
    rows.push({ step, when, inShadow, fired, text: out, lost: WORDS.filter((word) => seen.split(word.toUpperCase()).length !== 2),
      shown: [VALUE, "Unseen", "threw"].filter((word) => out.includes(word)) });
  }
  return rows;
}
