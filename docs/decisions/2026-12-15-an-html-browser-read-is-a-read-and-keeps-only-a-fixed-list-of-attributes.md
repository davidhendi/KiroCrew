# An HTML browser read is a read and keeps only a fixed list of attributes

Decided by: Bolin Chen (maintainer, @bolichen97)
Date: 2026-12-15

## Decision

The `browser` tool's `read` with `format: "html"` is a read like
`format: "text"`: a read grant covers it and it draws no card. It returns a
scrubbed copy of one document's light DOM in which an element keeps only the
attributes whose full lowercased name is on fixed lists, never a pattern: the
structural and accessible-text ones (`id`, `class`, `role`, `title`, `alt`, a
fixed set of `aria-*` names and the like); and the URL attributes `href`,
`src`, `action`, `formaction`, `poster`, `cite` and `xlink:href`, rebuilt by
the browser's own URL parser to their scheme, host and path. No `srcset`, no
`meta` content and no input `value` is kept, and neither is a kept value that
the serializer would escape (a `class` token that holds such a character goes,
and the rest of the `class` stays). Every other attribute, `data-*`, `style`
and `on*` handlers included, is dropped. Typed values and secret fields are
withheld as the text read withholds them, judged on the live page by the
walker's existing checks, and no new pattern decides what counts as secret.
The pull request that carries this decision keeps fewer attributes than the
issue comment allows.

The floor, stated with the decision: text the page does not draw is left out
of the read; kept free text (`title`, `alt`, `placeholder`, `aria-label`) and
`template` content get only the gateway's credential and exfiltration-URL
redaction, the redaction page text already gets under a read grant.

## Why

An HTML read runs none of the page's scripts and gets the same redaction and
fence as a text read, and a fixed attribute list ends the search for one more
URL spelling in attributes that are not URLs, which is what had parked the
first pull request for this read.

## Evidence

- Maintainer decision on the issue: https://github.com/kirodotdev/KiroCrew/issues/43208#issuecomment-7733730154
- Issue: https://github.com/kirodotdev/KiroCrew/issues/43208
- The pull request this builds on: https://github.com/kirodotdev/KiroCrew/pull/44652
