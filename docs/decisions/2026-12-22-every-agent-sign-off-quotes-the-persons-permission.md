# An agent asks, and on the person's yes signs off any overridable review, quoting that yes; no grant entry is needed

Decided by: Bolin Chen (maintainer, @bolichen97)
Date: 2026-12-22
Supersedes: 2026-12-18-agents-sign-off-from-the-owners-account-under-a-grant.md

## Decision

An AI agent may override or sign off any review gate that a person can override
(an `/ai-review override` of any class, a Sensitive Change review record, a
`/pr-size approve`, and a waiver label or body line) for the person whose account
it posts from, after asking that person and getting a yes, only as a labelled
agent sign-off whose `Human permission:` line quotes the yes and the question it
answered; the agent posts it itself, so the person never pastes it, and no
`Agent sign-off grant:` entry is required any more.

## Why

- The owner's request, 2026-12-22: "允许AI agent代表提交者override review 要附上人类的许可文字"
  (allow an AI agent to override a review on the submitter's behalf, with the
  human's permission text attached), and "其他CI都允许AI agent在得到人类许可的情况下override
  review, 要附上人类的许可文字" (every other CI gate likewise, with the human's
  permission text).
- The owner's follow-up the same day: "我们要争取自动化 让用户不必要手动贴东西" (automate
  it, so people do not have to paste anything by hand).
- The owner's ruling on the grant entry: "Agent sign-off 仍然要求账号在 docs/decisions/
  里有一条授权记录 ... 把这个规矩去掉" (drop the rule that an account needs a grant
  entry under docs/decisions/), and "我想要的效果是agent问人能不能override, 人说能就行了"
  (the agent asks whether it may override, and the person's yes is enough).
- The 2026-12-18 design stays as it was otherwise: the marker naming the poster,
  refusal on a fork pull request and for lane `all`, and a sign-off is never an
  approval. Existing grant entries stay, unread; a marker that still links one is
  accepted. The unlabelled `agent:` override reason is
  retired: an agent's override is always a labelled sign-off.

## Evidence

- https://github.com/kirodotdev/KiroCrew/pull/57295#issuecomment-7973996324 --
  the owner's words, restated on the pull request that adds this entry.
- https://github.com/kirodotdev/KiroCrew/issues/57293 -- the issue.
