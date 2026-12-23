// Loaded by the personal Mac app in WebKit's isolated client world.
(function installHarnessPicker(choices, initialHarness) {
    const locations = [
        '[data-testid="sessions-new"]',
        '[data-ui-location="chat.new-session"]',
        '[data-ui-location="chat.start-new-chat"]',
        '[data-testid="sessions-empty-new"]',
    ];
    const createSelector = locations.join(', ');
    const select = document.createElement('select');
    select.setAttribute('aria-label', 'Harness for new session');
    select.title = 'Harness for new session';
    select.style.cssText = 'font:inherit;font-size:12px;height:28px;max-width:8em;min-width:4em;flex:0 1 auto;' +
        'border:1px solid var(--border);border-radius:6px;background:var(--bg-elevated);' +
        'color:var(--text);padding-inline:4px;cursor:pointer;vertical-align:middle';
    for (const {id, title} of choices) select.add(new Option(title, id));
    let selected = initialHarness;
    let opening = false;
    let anchor;

    function update(id, busy) {
        selected = id;
        opening = busy;
        select.value = selected;
        select.disabled = opening;
    }
    globalThis.updateHarnessPicker = update;

    select.addEventListener('change', () => {
        update(select.value, opening);
        window.webkit.messageHandlers.pickHarness.postMessage(selected);
    });
    update(selected, false);

    function place() {
        const button = locations.flatMap(selector => [...document.querySelectorAll(selector)])
            .find(candidate => candidate.getClientRects().length);
        anchor = button?.closest('[data-create-menu]') || button;
        if (!anchor) { select.remove(); return; }
        if (anchor.hasAttribute('data-create-menu')) {
            // Let the selector shrink before the split button's caret gets clipped.
            anchor.parentElement.style.flexShrink = '1';
            anchor.parentElement.style.minWidth = '0';
        }
        if (select.nextElementSibling !== anchor) anchor.before(select);
    }
    place();
    window.addEventListener('resize', place);
    document.addEventListener('DOMContentLoaded', place, {once: true});
    new MutationObserver(records => {
        if ((anchor && (!anchor.isConnected || !select.isConnected)) ||
            records.some(record => [...record.addedNodes].some(node => node.nodeType === Node.ELEMENT_NODE &&
                (node.matches(createSelector) || node.querySelector(createSelector))))) place();
    }).observe(document, {subtree: true, childList: true});

    window.addEventListener('click', event => {
        if (!event.isTrusted || event.button !== 0 || event.metaKey || event.ctrlKey ||
            event.shiftKey || event.altKey || !(event.target instanceof Element)) return;
        const button = event.target.closest(createSelector + ', [data-testid="new-plain-chat"]');
        if (!button || button.matches(':disabled, [aria-disabled="true"], [data-disabled]')) return;
        event.preventDefault();
        event.stopImmediatePropagation();
        if (opening) return;
        update(selected, true);
        window.webkit.messageHandlers.newChat.postMessage(selected);
    }, true);
})
