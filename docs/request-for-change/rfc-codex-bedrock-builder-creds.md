---
title: Bedrock credentials for a masked Codex -- the gateway runs the credential export outside the mask and hands Codex a short-lived credential
status: draft
author: buluoray
created: 2026-12-18
last-audited: 2026-12-22
audited-at: d265d5dd5f
doc-pr: 55445
implementation-prs: []
tracking-issues: [55444]
supersedes: []
superseded-by: []
---

# Bedrock credentials for a masked Codex

## 1. Summary

Codex in Kiro Crew runs under a credential mask: its whole process tree cannot
read the stores on the read floor, `~/.aws` (except `~/.aws/config`) and
`~/.midway` among them (`adapter_hidden_credential_dirs` in
`agent_sdk/tool_gate.py`). A Codex build that signs Bedrock requests with
credentials from a **credential export command** it runs itself (codex's
`model_providers.<id>.aws.credential_export`) runs that command inside the
same mask. When the command needs a store the mask hides, it cannot mint
credentials, and every turn fails.

This RFC proposes that the gateway, which is not masked, runs the export
command the owner named, and hands the masked Codex the resulting short-lived
credential through Kiro Crew's existing AWS hand-out route (`aws_vend`). Codex
is pointed at the hand-out helper instead of the original command. The mask
does not change. The clearer failure text for a failed export (the note that
names the mask) is part of the same change.

## 2. Motivation

Reported in Slack on 2026-12-18 (internal edition 0.16.0.5, Windows): every
new Codex chat on a Bedrock model is silent for about 60 s, then fails with
`Codex turn failed.` and `codexErrorInfo: "other"`. The same Codex answers in
2 s from a terminal.

What the code shows (public main 14a8d20723, re-checked on d265d5dd5f):

- The reporter's Codex gets Bedrock credentials from a credential export
  command that needs a sign-in cookie kept under `~/.midway`.
- The mask hides `~/.midway` from Codex's tree on every platform. On Windows the
  same list is applied by the Windows harness mask (`acp/launch.py`
  `_windows_mask_argv`), at Low integrity.
- So the command cannot mint fresh credentials inside Crew. A fresh sign-in
  does not help: the cookie it writes is the file that is hidden.
- codex runs an export command with a 30 s default timeout
  (`timeout_ms`, default 30000). Two attempts match the 60 s the reporter saw.
  This part is an inference (open point 1).
- codex-acp answers a failed turn whose error has no message with the fixed
  text `Codex turn failed.` (`getTurnFailure`, codex-acp 2.15.0, the current
  pin, as in 2.13.0). Crew's mask note (`_with_credential_mask_note` in
  `providers/acp_runtime_start.py`) matches only `failed to load aws
  credentials`, so the user is never told the mask is the reason.

The same failure class was reported twice before on other platforms
(`AWS credential export command exited with exit status: 1`, 2026-10-29 and
2026-12-07). There it shows up only once the command's own disk cache of
credentials has expired.

Today there is no supported way to use such a Codex in Crew. The design note
in `credential_mask_auth_note` says Bedrock via Codex needs a
`credential_process` that reads nothing under the hidden paths, which a
cookie-based export cannot satisfy.

## 3. Goals

- A masked Codex whose Bedrock credentials come from an export command gets
  working credentials, with the mask unchanged.
- The command text the gateway runs comes only from the owner, typed on a
  card, never from a file the masked child can write. The gateway refuses a
  program or a named file in the folders 5.3 lists; 6.2 states what it does not
  cover.
- Within the limits 6.2 states, nothing the child can read or call gives it
  more than short-lived AWS credentials of the identity the owner's own export
  command returns.
- A failed or timed-out export tells the user why, in the chat, on every
  platform.

## 4. Non-goals

- Exposing `~/.midway`, `~/.aws/credentials` or any other hidden store to Codex.
- Running Codex without its mask (that is #50977, parked).
- Raising any timeout.
- Other harnesses. The route is written so another masked harness with the same
  need could use it later; none is wired here.
- Any Amazon-internal integration in the public core. The core sees an
  owner-named command and its `credential_process`-format output, nothing else.

## 5. Design

### 5.1 Parts

| Part | Where it runs | What it does |
|---|---|---|
| Owner setting | Gateway-owned config, read-only to sessions | Names the export command (stored as the program's resolved full path) and its arguments. The owner types it on a card that starts empty (5.2 step 1). |
| Exporter | Gateway, outside every mask | Runs the named command as the owner, reads one `credential_process` JSON, keeps it in memory until 5 min before `Expiration`. |
| Hand-out listener | Gateway (`aws_vend/listener.py`) | Existing. Serves a request that carries the spawn's live hand-out bearer. Gains one identity kind: "Codex Bedrock export". |
| Helper | Inside Codex's tree (`aws_vend/helper.py`) | Existing. Asks the listener and prints the credential. |
| Codex override | Codex spawn (`acp/harness/codex.py` `apply_spawn_env`) | Adds `model_providers.<id>.aws.credential_export = {command: <helper>, args: [...]}` to the `CODEX_CONFIG` table Crew already builds, only when the owner setting exists. An operator's own `CODEX_CONFIG` still wins, as today. |

### 5.2 Flow

1. Owner applies the card once. The card starts empty: the owner types the
   command and its arguments, and the Codex provider id (filled with
   `amazon-bedrock`, which the owner can change). Nothing is read from Codex's
   `config.toml`, not even as a hint, because the masked child can write that
   file. The card asks in plain words for the command that prints Bedrock
   credentials when the owner runs it in their own terminal. Before Apply, the
   card shows the whole command with its arguments and the resolved full path of
   the program, and runs the path checks in 5.3.
2. A Codex spawn on a served host gets the bearer and the override.
3. A turn needs credentials. Codex runs the helper. The helper asks the
   listener with the bearer.
4. First use since the gateway started: the request waits for a person's yes on
   the existing first-use card (`aws_vend/hold.py`), as `aws_access` does. A
   scheduled run with no confirm is refused at once.
5. The listener asks the exporter. The exporter returns its cached credential,
   or runs the command (outside the mask, with the gateway's own environment,
   never the spawn's, and its own timeout).
6. The helper prints the credential. Codex signs the request.

### 5.3 Rules

- The command comes only from the gateway-owned setting. Codex's own
  `config.toml` sits in `CODEX_HOME`, which the masked child can write, so it is
  never a source the gateway runs from, and never a source for the card.
- A bare program name is stored as its resolved full path at Apply, so a later
  change to `PATH` cannot swap the program.
- At Apply, and again before every run, the gateway resolves links and refuses
  the program, or any argument (or the value of an `--opt=value` argument) that
  names an existing file or folder, when it sits inside `CODEX_HOME`, the
  project, scratch or the system temp folder. The run does not start in one of
  those folders either. A refusal names the path and says what to do: name a
  program installed outside those folders. The gateway then runs the exact
  resolved path it checked, never a fresh lookup.
- A credential with no `Expiration` is refused, as `aws_vend` refuses one today.
- No secret is logged, recorded, or returned to a tool. Errors name the command
  and the exit status only.
- The hand-out goes only to a process inside the engine's own process tree,
  the existing `aws_vend` check.
- No new network listener. The listener stays the owner-only local socket.

### 5.4 Failure text (folded in from the step-0 fix "A")

- Widen `_MASKED_CREDENTIAL_AUTH_RE` to also match
  `AWS credential export command (timed out|exited)`.
- When the prompt answer is codex-acp's bare `Codex turn failed.`, read the
  reason codex-acp drops from its `session_info_update` `_meta.codex.error`
  (shape pinned in `test/test_codex_terminal_error_fidelity.py`, `LATE_ERROR`)
  and pass it to `_name_credential_mask`.
- With the owner setting absent, the note points at the card. With it present
  and the export failing, the note names the exporter's exit status.
- One shared function covers the turn path (`acp/session_provider.py`) and the
  start paths (`providers/acp_runtime_start.py`).

## 6. Security considerations

Builder-security checked: the change adds no listener, no bind, no storage and
no new auth mechanism. It reuses the hand-out bearer and the owner-only socket
that `rfc-aws-owner-granted-access.md` and `rfc-host-credential-vending.md`
already designed. The new piece is a gateway-side command run, so the rules
above keep the command text and the folders 5.3 lists out of the child's reach;
6.2 states the rest.

### 6.1 What a masked Codex can already reach today

| Reach | Today | After this RFC |
|---|---|---|
| `~/.aws/config`, and any `credential_process` in it that reads no hidden store | Yes (read-only copy, `ADAPTER_EXPOSED_CREDENTIAL_LEAVES`) | Same |
| Its own `CODEX_HOME`, project, scratch | Read and write | Same |
| AWS credentials for an owner profile, after a person's yes | Yes on served POSIX hosts (`aws_access` + hand-out) | Same |
| Network | Not limited by the mask | Same |
| An export command's own on-disk credential cache outside the hidden stores | Readable, so the same identity's credentials already reach Codex while that cache is fresh | Same |
| `~/.midway` cookie, `~/.aws/credentials`, SSO caches | No | No |
| Short-lived Bedrock credentials of the identity the owner's export returns | Only from a fresh cache, by luck of timing | Yes, after a person's yes, until the gateway stops |

Within the limits 6.2 states, the only new reach is short-lived AWS
credentials of the same user's identity, the one the owner's own terminal Codex
uses, behind the same first-use confirm `aws_access` has. The cookie, which is a bearer credential for
every SSO-gated service, stays hidden.

### 6.2 Threats

- **Child rewrites the command.** Not possible: the command lives only in
  gateway-owned config, which is read-only inside every sandbox; changing it
  needs a card the owner applies.
- **Child plants the command the card proposes.** The child can write Codex's
  `config.toml`, so a card filled from it would turn one owner click into a
  child-chosen setting. Stopped by 5.2 step 1: the card starts empty, reads
  nothing from that file and asks for the command that works in the owner's own
  terminal; the owner sees the whole command and the program's full path before
  Apply.
- **Child changes what the approved command runs.** If the approved program,
  or a file or folder an argument names, sat in `CODEX_HOME`, the project,
  scratch or the system temp folder, the child could replace it and the gateway
  would run the child's code unmasked. Stopped by 5.3 for those folders: the
  program is stored as its resolved full path, links are resolved, such a path
  is refused at Apply and before every run, and the run does not start there.
- **Limit: the rest of the home folder.** On Linux and macOS the child can
  also write other folders in the home at every tier, `~/.local/bin` among
  them; `docs/system-specs/modules/security.md` lists `~/.local/bin` and
  Python's user `site-packages` among the paths no seal covers. A program
  installed there can be changed by the child. This limit exists today: the
  same child can already change a program the person or the gateway runs
  unmasked from those folders. This RFC does not widen what the child can
  change; it lets the child cause the run, after the first-use yes. It seals
  nothing new (open point 6). On Windows the child runs at Low integrity
  (`_windows_mask_argv`), and Windows refuses a Low process a write to a file
  at the default Medium label, so a program installed the usual way is out of
  its reach.
- **Limit: what the program loads.** Files the program loads by itself (its
  own libraries, config or plugins) are not checked. The owner must name a
  program they trust.
- **Child asks for a different identity.** The listener serves one identity
  per kind; the export kind has no argument.
- **Another local process asks.** Refused by the bearer and the peer check.
- **Credential outlives the need.** Bounded by the export's own `Expiration`;
  the in-memory cache dies with the gateway.

## 7. Open points

1. **The Windows hang.** On mac and Linux the reported export exits 1 under the
   mask. On Windows it seems to hang until codex's 30 s timeout, twice. Why
   (the Low-integrity child failing to write a cache or a launcher's state?)
   is not shown. It matters for the failure text, not for the design: with
   this RFC the command no longer runs at Low integrity.
2. **Windows transport.** `aws_vend/listener.py` is POSIX-only (`AF_UNIX` plus a
   peer-credential check), and `wiring.apply` skips non-POSIX hosts. Windows
   needs an owner-only named pipe with a Low mandatory label so the Low child
   can connect, and a peer check by client process id and process tree. The
   reporter is on Windows, so this is part of the first release, not a later
   one. Needs a probe on a real Windows host.
3. **Governed hosts.** `resolve.host_is_served` refuses every governed host,
   so a deployment that installs a governance ceiling gets nothing from this
   route. Proposal for a maintainer to rule: on a governed host, serve this one
   kind only when the host's policy turns on a new scope for it, off by
   default. The other check in `host_is_served` stays: the effective sandbox
   tier must still be `standard`, because a governance floor that raises the
   tier confines the gateway's own runs, and an export there would leave that
   confinement. A host with a raised tier stays not served; that is a known
   limit. On a host that turns the scope on, a masked Codex newly reaches only
   what 6.1 lists: short-lived Bedrock credentials of the owner's own
   identity, after a person's yes.
4. **Override vs. the launcher's own rewrite.** Some Codex launchers rewrite
   `config.toml` on every start. Whether a `CODEX_CONFIG` entry for
   `aws.credential_export` wins over that file on the reporter's build has to
   be checked live.
5. **Which provider id.** The override names one provider, the id the owner
   types on the card (filled with `amazon-bedrock`).
6. **Seal the program's folder.** A maintainer may ask for more than 6.2's
   limit: the masked spawn would get the approved program's folder as a
   read-only path, the way the mask already seals other paths, so the child
   could not change that program at any tier (files the program loads from
  elsewhere stay as 6.2 states).

## 8. Alternatives rejected

- **Expose `~/.midway` to Codex.** The cookie signs in to every SSO-gated
  service; that is far wider reach than Bedrock credentials.
- **Run Codex unmasked on Windows (#50977).** Drops the control for every
  store, not only this one.
- **Put credentials in the spawn's environment.** No refresh during a long
  session, and `AWS_*` secret variables are scrubbed from agent spawns by
  policy (`_SENSITIVE_ENV_PREFIXES`).
- **Run the command named in Codex's `config.toml`, or fill the card from
  it.** That file is writable by the masked child, so the gateway would run a
  child-chosen program unmasked, or one owner click would approve it.
- **Only improve the failure text.** The user still cannot use Codex.

## 9. Plan (after this RFC is agreed)

1. PR 1: exporter, owner setting and card, listener kind, Codex override,
   failure text, tests (POSIX).
2. PR 2: Windows transport (open point 2), after a probe on a real host.
3. Governed hosts: the policy scope and its `host_is_served` check (open
   point 3), in PR 1 or its own PR as the maintainer rules.

Real-machine verification: the reporter's case (Windows, cookie-based export)
reproduced on main and passing on the branch; plus one macOS run with an
expired export cache.
