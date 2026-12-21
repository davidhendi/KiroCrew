/**
 * The orb's frames for the desktop agent panel's screenshot harness
 * (`capture-53569-desktop-agent.mjs`, which shoots them after its own panel
 * frames, in light and dark, and takes `DA_SCENES` names from here too).
 *
 * - The orb the panel rests as, once an empty typing face lost the keys.
 * - A run between steps: the orb, Stop with its word and the chevron that
 *   says a press opens the run, 130 pt wide.
 * - The working face revealed by a hover: the step, the chevron and Pause at
 *   the far end, with Stop in the box it had.
 * - The same face with keys alone: Tab and Shift+Tab walk Stop, Pause and
 *   the orb, and it stays revealed across the desktop app's wrap at either
 *   end.
 * - Sending: the words on their way beside Stop, in full until the send is
 *   answered, the surface no wider than they are. Stopping: the spinner in
 *   Stop's place and the word Stopping, the stop not answered yet.
 * - Done with no reply: the check, Done and the chevron. Not done with a
 *   reply that says why: the reason in full, on up to three lines.
 * - Voice failed: the short word and Type instead; the reason is the error
 *   line under them.
 * - An approval in its first 0.5 s: Allow takes no press yet, nothing holds
 *   the focus, and Allow lands well clear of Stop, which shows its word on
 *   the card's head row.
 * - The security rule's two scopes, shown under its buttons in the card's
 *   own flow: the window grows to hold them, the command stays in view and
 *   each scope reads in full inside the window.
 * - The compact question card of three questions: the first page with
 *   Stop and its word, Previous, the page and Next; the second, a question
 *   of several answers with their boxes; the last, with what is still
 *   unanswered and Submit. And an answer near its limit.
 * - A run's rows in a hands-free session, each with at most three controls:
 *   Stop, the one control the state calls for and the orb. Words kept on
 *   the run's face (Send what you said), a paused run's face (Resume, with
 *   the level bars), and words kept on the opened run's head row, in
 *   Pause's place.
 * - The slot after a run that ended with no step: nothing while the
 *   microphone is blocked or voice is off (the notes line says each), and
 *   the listening-stopped glyph, set by a fixture.
 * - The panel's Permissions card after a refused ask (Open System Settings
 *   and its line), and with a grant that waits for a restart (Allowed,
 *   Restart Kiro Crew and what a restart costs).
 *
 * Each scene is the harness's shape: `act` drives the page, `check` asserts
 * what the name says. A `moment` scene is read and shot as soon as the
 * surface settles (with `inView`, as soon as the face it left is out of
 * sight), and `check` gets what `moment` read. `keepPointer` leaves the
 * pointer where `act` put it for the shot.
 *
 * `kit` is the harness's own fixtures and helpers, so this file holds only
 * the scenes.
 */

/** Where every live face keeps Stop: column B, 6 pt down, 24 pt tall. On a
 *  run's row its word makes it wider than the 24 pt circle. */
const STOP_AT = { x: 40, y: 6, height: 24 }
/** The working face between steps: the orb, Stop with its word and the chevron. */
const QUIET_WIDTH = 130
/** The least room between Stop and a button that commits an answer on the
 *  row below it. Stop with its word on an approval's head row ends 72 pt
 *  short of Allow on the 248 pt card. */
const CLEAR_OF_STOP = 64
/** The custom answer's limit on an `ask_question` card, and how much of it
 *  the near-limit frame types. */
const ASK_ANSWER_LIMIT = 1482
const NEAR_LIMIT = ASK_ANSWER_LIMIT - 12

/** *testId*'s box relative to the panel's frame, which is the window. */
async function boxIn(page, testId) {
  const frame = await page.getByTestId('desktop-agent-frame').boundingBox()
  const box = await page.getByTestId(testId).first().boundingBox()
  return box && { x: box.x - frame.x, y: box.y - frame.y, width: box.width, height: box.height }
}


/** The working face shows its Pause, as `data-revealed` says. */
const revealedNow = page => page.getByTestId('desktop-agent-mark-face').getAttribute('data-revealed')

/** How long a key stays down: a person's press is tens of ms. */
const KEY_HELD_MS = 40
/** How long a key's focus and the face's change take to settle. */
const KEY_SETTLE_MS = 600

/** *key* (`Tab` or `Shift+Tab`) pressed and held as a person does, then
 *  given time to settle. */
async function pressLikeAPerson(page, key) {
  const shift = key.startsWith('Shift+')
  if (shift) await page.keyboard.down('Shift')
  await page.keyboard.down('Tab')
  await page.waitForTimeout(KEY_HELD_MS)
  await page.keyboard.up('Tab')
  if (shift) await page.keyboard.up('Shift')
  await page.waitForTimeout(KEY_SETTLE_MS)
}

/** The desktop app's wrap at either end of the Tab order, which a headless
 *  browser does not do: a Tab past the last stop, or a Shift+Tab before the
 *  first, takes the focus out of the page, and Electron's `TakeFocus` brings
 *  it back to the first stop or the last in a later task (3 to 4 ms after the
 *  key went down, on a Mac). */
function wrapLikeTheShell(page) {
  return page.evaluate(() => {
    addEventListener('keydown', e => {
      if (e.key !== 'Tab') return
      const back = e.shiftKey
      setTimeout(() => {
        if (document.activeElement !== document.body) return
        setTimeout(() => {
          const stops = [...document.querySelectorAll('button:not([disabled])')].filter(b => !b.closest('[inert]') && b.getBoundingClientRect().width > 0)
          const to = back ? stops.at(-1) : stops[0]
          to?.focus()
        }, 3)
      }, 0)
    }, true)
  })
}

export function orbScenes(kit) {
  const { assert, agentState, RUNNING, REQUEST, LAUNCHED, READ, CLICKING, CLICKED, TYPE_CARD, OVERRIDE_ROWS, QUESTION, SLOT, onSlot } = kit
  const { panelOf, viewIs, ghostMoodOf, listen, sttOpened, speechPosts, endRun, REFUSED_ROWS, said } = kit
  const ringOf = page => page.getByTestId('desktop-agent-ring').getAttribute('data-ring')
  const frameWidth = async page => Math.ceil((await page.getByTestId('desktop-agent-frame').boundingBox()).width)
  const runRows = [REQUEST, LAUNCHED, READ, CLICKING]

  /** The newest step's words came and went: the face is between steps. */
  async function betweenSteps(page) {
    await page.getByTestId('desktop-agent-caption').waitFor({ timeout: 5_000 })
    await page.getByTestId('desktop-agent-caption').waitFor({ state: 'detached', timeout: 10_000 })
  }
  async function stopInItsSlot(page) {
    const stop = await boxIn(page, 'desktop-agent-stop')
    assert('Stop in column B', stop && ['x', 'y', 'height'].every(k => Math.abs(stop[k] - STOP_AT[k]) < 0.5) && stop.width >= 24, JSON.stringify(stop))
    return stop
  }
  /** A card's head row holds the run's Stop with its word. */
  async function namedStopOn(page, testId) {
    const word = page.getByTestId(testId).getByTestId('desktop-agent-stop-word')
    assert('Stop with its word on the card\'s head row', (await word.count()) === 1 && (await word.innerText()).trim() === 'Stop')
  }
  /** A grant's row on the panel's card reads clear: its name ends before its
   *  tip, nothing of its action overlaps the name, and both sit inside the row. */
  async function grantRowReadsClear(page, grant) {
    const got = await page.getByTestId('desktop-agent-island').getByTestId(`permissions-row-${grant}`).evaluate(row => {
      const name = row.firstElementChild
      const [n, label, tip, action, box] = [name, name.firstElementChild, name.lastElementChild, row.lastElementChild, row].map(el => el.getBoundingClientRect())
      const apart = n.right <= action.left + 0.5 || n.bottom <= action.top + 0.5
      const inside = [n, action].every(b => b.top >= box.top - 0.5 && b.bottom <= box.bottom + 0.5 && b.right <= box.right + 0.5)
      return { name: label.right <= tip.left + 0.5, apart, inside }
    })
    assert(`the ${grant} row reads clear`, got.name && got.apart && got.inside, JSON.stringify(got))
  }
  /** The panel's Permissions card, all of it inside the island. */
  async function wholePermissionsCard(page) {
    const island = await page.getByTestId('desktop-agent-island').boundingBox()
    const card = await page.getByTestId('desktop-agent-island').getByTestId('permissions-card').boundingBox()
    assert('the whole card shows', card && card.x >= island.x - 0.5 && card.y >= island.y - 0.5 && card.x + card.width <= island.x + island.width + 0.5 && card.y + card.height <= island.y + island.height + 0.5, JSON.stringify({ island, card }))
  }
  /** The question waiting as the panel opens (the scene's `questions`),
   *  shown as the panel's compact card. */
  async function showCard(page, text) {
    await page.getByTestId('compact-question-card').getByText(text).waitFor({ timeout: 10_000 })
  }

  const PAGES = {
    slot: SLOT, ask_id: 'ask-3',
    questions: [
      QUESTION.questions[0],
      {
        question: 'Which lists should I add it to?', header: 'Lists', multiSelect: true,
        options: [{ label: 'Groceries' }, { label: 'Weekend list' }, { label: 'Pantry' }],
      },
      { question: 'Should it go at the top?', header: 'Place', options: [{ label: 'At the top' }, { label: 'At the end' }] },
    ],
  }
  /** The card's page *n* of three, reached by Next question. */
  async function toPage(page, n, text) {
    for (let i = 1; i < n; i += 1) await card(page).getByRole('button', { name: 'Next question' }).click()
    await card(page).getByText(text).waitFor({ timeout: 5_000 })
  }
  /** The card's head names page *n* of three, with Previous and Next. */
  async function pagedAt(page, n) {
    const head = card(page).getByTestId('compact-question-head')
    assert(`the page in the head: ${n}/3`, (await head.innerText()).includes(`${n}/3`), await head.innerText())
    assert('Previous only after the first page', (await head.getByRole('button', { name: 'Previous question' }).isDisabled()) === (n === 1))
    assert('Next until the last page', (await head.getByRole('button', { name: 'Next question' }).isDisabled()) === (n === 3))
  }
  const card = page => page.getByTestId('compact-question-card')
  /** The card held still for `ARM_MS` since its last change (a pick, a page):
   *  its Submit takes a press. */
  const armed = page => page.locator('[data-testid="compact-question-card"][data-armed="true"]').waitFor({ timeout: 5_000 })
  /** The controls of the run's row *testId*, in order, by test id. */
  const rowControls = (page, testId) => page.getByTestId(testId).first().evaluate(row => [...row.querySelectorAll('button')].map(b => b.dataset.testid).join())
  /** A session's request starts a run, and *rows* come. */
  async function sessionRun(page, ctl, rows) {
    await listen(page)
    await sttOpened(page, ctl)
    ctl.hear('final', { text: 'Kiro, add milk to my groceries note' })
    ctl.hear('endpoint', { complete: true })
    ctl.setState(RUNNING)
    await viewIs(page, 'mark')
    // A read of the chat that lands after the pushes answers the same rows,
    // and a push made before the page's socket opened reaches no one.
    ctl.history(rows)
    for (let waited = 0; ctl.sockets.length === 0 && waited < 10_000; waited += 100) await page.waitForTimeout(100)
    for (const row of rows) ctl.push('chat_message', onSlot(row))
  }
  /** Words with no name and no question before them: kept for a press. */
  function keepWords(ctl) {
    ctl.hear('final', { text: 'did you see the game' })
    ctl.hear('endpoint', { complete: true })
  }

  return [
    {
      // The typing face lost the keys with nothing in it: the panel rests as the orb.
      name: 'panel-rest',
      state: agentState(),
      input: 'typing',
      view0: 'pill',
      act: async page => {
        const field = page.getByTestId('desktop-agent-field')
        await field.focus()
        await field.blur()
        await viewIs(page, 'orb')
      },
      check: async page => {
        const orb = page.getByTestId('desktop-agent-orb')
        assert('the orb is named Ask Kiro Crew', (await orb.getAttribute('aria-label')) === 'Ask Kiro Crew')
        assert('the idle ghost', (await ghostMoodOf(page)) === 'idle')
        assert('no ring at rest', (await page.getByTestId('desktop-agent-ring').count()) === 0)
        const frame = await page.getByTestId('desktop-agent-frame').boundingBox()
        assert('the orb alone, 36 by 36', Math.ceil(frame.width) === 36 && Math.ceil(frame.height) === 36, JSON.stringify(frame))
      },
    },
    {
      name: 'panel-working-quiet',
      state: RUNNING,
      running: true,
      rows: runRows,
      view0: 'mark',
      act: betweenSteps,
      check: async page => {
        await stopInItsSlot(page)
        assert('the working ring', (await ringOf(page)) === 'working')
        assert('the working ghost', (await ghostMoodOf(page)) === 'working')
        assert('not revealed', (await page.getByTestId('desktop-agent-mark-face').getAttribute('data-revealed')) === 'false')
        assert('no Pause until revealed', (await page.getByTestId('desktop-agent-pause').count()) === 0)
        assert('the orb, Stop and the chevron alone', (await frameWidth(page)) === QUIET_WIDTH, String(await frameWidth(page)))
        assert('the chevron says a press opens the run, at rest', await page.getByTestId('desktop-agent-open-cue').isVisible())
        assert('the status line says where it works', (await page.getByTestId('desktop-agent-status').innerText()) === 'Working in Notes')
      },
    },
    {
      // The pointer rests on the face: Pause comes in at the far end.
      name: 'panel-working-revealed',
      state: RUNNING,
      running: true,
      rows: runRows,
      view0: 'mark',
      keepPointer: true,
      act: async page => {
        await betweenSteps(page)
        const frame = await page.getByTestId('desktop-agent-frame').boundingBox()
        await page.mouse.move(frame.x + 18, frame.y + 18)
        await page.locator('[data-testid="desktop-agent-mark-face"][data-revealed="true"]').waitFor({ timeout: 5_000 })
      },
      check: async page => {
        await stopInItsSlot(page)
        const pause = page.getByTestId('desktop-agent-pause')
        assert('Pause at the far end', (await pause.getAttribute('aria-label')) === 'Pause' && await pause.isVisible())
        const pauseBox = await boxIn(page, 'desktop-agent-pause')
        assert('Pause is the last control', pauseBox.x + pauseBox.width > (await frameWidth(page)) - 12, JSON.stringify(pauseBox))
        assert('the chevron says a press opens the run', await page.getByTestId('desktop-agent-open-cue').isVisible())
        assert('the newest step', (await page.getByTestId('desktop-agent-chip-word').innerText()).includes('Click in Notes'))
        assert('the reveal moved no focus', await page.evaluate(() => document.activeElement === document.body))
      },
    },
    {
      // Keys only, the pointer never on the face: Tab and Shift+Tab walk Stop,
      // Pause, the orb, across the shell's wrap at either end.
      name: 'panel-working-tab-order',
      state: RUNNING,
      running: true,
      rows: runRows,
      view0: 'mark',
      act: async page => {
        await betweenSteps(page)
        await wrapLikeTheShell(page)
        const orb = page.getByTestId('desktop-agent-mark')
        await orb.focus()
        assert('a focus a program gives reveals nothing', (await revealedNow(page)) === 'false')
        const walk = [
          ['Tab', 'desktop-agent-stop'],
          ['Tab', 'desktop-agent-pause'],
          ['Tab', 'desktop-agent-mark'],
          ['Shift+Tab', 'desktop-agent-pause'],
          ['Shift+Tab', 'desktop-agent-stop'],
          ['Shift+Tab', 'desktop-agent-mark'],
        ]
        let from = 'desktop-agent-mark'
        for (const [key, to] of walk) {
          await pressLikeAPerson(page, key)
          const now = await page.evaluate(() => document.activeElement?.getAttribute('data-testid'))
          const step = `${key} from ${from}`
          assert(`${step} reaches ${to}`, now === to, String(now))
          assert(`${step}: the keyboard focus inside keeps the face revealed`, (await revealedNow(page)) === 'true')
          assert(`${step}: the face did not go back to the orb, Stop and the chevron alone`, (await frameWidth(page)) > QUIET_WIDTH, String(await frameWidth(page)))
          await stopInItsSlot(page)
          from = to
        }
      },
      check: async page => {
        await stopInItsSlot(page)
        assert('revealed by the keyboard alone', (await revealedNow(page)) === 'true' && !(await page.getByTestId('desktop-agent-surface').evaluate(el => el.matches(':hover'))))
        assert('the orb holds the focus', await page.getByTestId('desktop-agent-mark').evaluate(el => el === document.activeElement && el.matches(':focus-visible')))
      },
    },
    {
      // The send is on its way: the ask has not answered yet.
      name: 'panel-sending',
      state: agentState(),
      input: 'typing',
      view0: 'pill',
      routes: (path, route, method) => (path === '/api/computer-use/desktop-agent/ask' && method === 'POST' ? new Promise(() => {}) : false),
      act: async page => {
        await page.getByTestId('desktop-agent-field').fill('Add milk to my groceries note')
        await page.getByTestId('desktop-agent-send').click()
        await page.locator('[data-testid="desktop-agent-ring"][data-ring="sending"]').waitFor({ timeout: 10_000 })
        await viewIs(page, 'mark')
      },
      check: async page => {
        await stopInItsSlot(page)
        assert('Stop while it sends', (await page.getByTestId('desktop-agent-stop').getAttribute('aria-label')) === 'Stop')
        const words = page.getByTestId('desktop-agent-chip-word')
        assert('the words on their way beside Stop', (await words.innerText()) === 'Add milk to my groceries note')
        assert('the words in full while they hold the width', (await words.evaluate(el => getComputedStyle(el).opacity)) === '1')
        assert('live from the send', (await panelOf(page).getAttribute('data-live')) === 'true')
      },
    },
    {
      // Stop pressed on the run's face, the run not stopped yet: the spinner
      // in the square's place, the word Stop beside it, and Stopping.
      name: 'panel-stopping',
      state: RUNNING,
      running: true,
      rows: runRows,
      view0: 'mark',
      act: async page => {
        await betweenSteps(page)
        await page.getByTestId('desktop-agent-stop').click()
        await page.locator('[data-testid="desktop-agent-stop"][data-stop-busy="true"]').waitFor({ timeout: 5_000 })
      },
      check: async page => {
        await stopInItsSlot(page)
        const stop = page.getByTestId('desktop-agent-stop')
        assert('the spinner in the square\'s place', (await stop.locator('[data-desktop-agent-spinner] svg.lucide-loader-circle').count()) === 1 && (await stop.locator('svg.lucide-square').count()) === 0 && (await stop.getAttribute('aria-busy')) === 'true')
        assert('Stop still says Stop', (await stop.getAttribute('aria-label')) === 'Stop' && (await stop.getByTestId('desktop-agent-stop-word').innerText()).trim() === 'Stop')
        assert('Stopping on the face', (await page.getByTestId('desktop-agent-chip-word').innerText()).trim() === 'Stopping')
        assert('the stopping ring', (await ringOf(page)) === 'stopping')
      },
    },
    {
      // A run that ended done with no reply.
      name: 'panel-done-quiet',
      state: RUNNING,
      rows: [REQUEST, LAUNCHED, READ, CLICKED],
      view0: 'mark',
      act: (page, ctl) => endRun(page, ctl, agentState({ state: 'idle', reason: 'done' }), 'done'),
      check: async page => {
        assert('the check in the slot', (await page.getByTestId('desktop-agent-slot').getAttribute('data-desktop-agent-slot')) === 'done')
        assert('Done, with no reply', (await page.getByTestId('desktop-agent-chip-word').innerText()).trim() === 'Done' && (await page.getByTestId('desktop-agent-caption').count()) === 0)
        assert('the chevron says a press opens the run', await page.getByTestId('desktop-agent-open-cue').isVisible())
        assert('the done ring', (await ringOf(page)) === 'done')
        assert('no Stop once it ended', (await page.getByTestId('desktop-agent-stop').count()) === 0)
      },
    },
    {
      // Not done, with a reply that says why: the reason reads in full, on up
      // to three lines, as a reply does.
      name: 'panel-refused-reason',
      state: RUNNING,
      rows: REFUSED_ROWS,
      view0: 'mark',
      act: async (page, ctl) => {
        await page.locator('[data-testid="desktop-agent-panel"][data-live="true"]').waitFor({ timeout: 10_000 })
        // The reply comes while the run is live, so the ending is this run's
        // whichever of the chat's first read and the State came first.
        const reason = said('I could not add milk: the click in Notes was refused, so the list is unchanged.')
        ctl.history([...REFUSED_ROWS, reason])
        for (let waited = 0; ctl.sockets.length === 0 && waited < 10_000; waited += 100) await page.waitForTimeout(100)
        ctl.push('chat_message', onSlot(reason))
        await endRun(page, ctl, agentState({ state: 'idle' }), 'not-done')
      },
      check: async page => {
        assert('Not done', (await page.getByTestId('desktop-agent-chip-word').innerText()).trim() === 'Not done')
        const caption = page.getByTestId('desktop-agent-caption')
        assert('the reply is the reason', (await caption.innerText()).includes('the list is unchanged'), await caption.innerText())
        assert('on more than one line', (await caption.evaluate(el => el.getClientRects().length)) > 1)
        assert('the reason reads in full', await caption.evaluate(el => el.parentElement.scrollHeight <= el.parentElement.clientHeight + 1))
      },
    },
    {
      name: 'panel-voice-failed',
      state: agentState(),
      streaming: true,
      view0: 'pill',
      routes: speechPosts,
      act: async (page, ctl) => {
        await listen(page)
        await sttOpened(page, ctl)
        ctl.hear('error', { code: 'stt_session_failed', message: 'session failed' })
        await page.getByTestId('desktop-agent-voice-failed').waitFor({ timeout: 10_000 })
      },
      check: async page => {
        const row = page.getByTestId('desktop-agent-voice-failed')
        assert('two words on the face', (await row.innerText()).includes('Voice failed'))
        const error = page.getByTestId('desktop-agent-voice-error')
        const reason = (await error.textContent()).trim()
        assert('the reason is the error line, in view', reason.length > 'Voice failed'.length && (await error.getAttribute('role')) === 'alert' && await error.isVisible(), reason)
        assert('one action: Type instead', (await page.getByTestId('desktop-agent-type-instead').innerText()).trim() === 'Type instead')
        assert('the error ring', (await ringOf(page)) === 'error')
        assert('the keys carried to the orb with no keyboard ring', await page.evaluate(() => !document.activeElement?.matches(':focus-visible')))
        assert('the stopped ghost', (await ghostMoodOf(page)) === 'stopped')
        assert('the orb is named Ask Kiro Crew', (await page.getByTestId('desktop-agent-orb').getAttribute('aria-label')) === 'Ask Kiro Crew')
      },
    },
    {
      // The card has just come: shot inside ARM_MS, before Allow takes a press.
      name: 'panel-approval-arming',
      state: RUNNING,
      running: true,
      rows: [REQUEST, LAUNCHED, READ],
      view0: 'mark',
      act: async (page, ctl) => {
        ctl.push('chat_message', onSlot(TYPE_CARD))
        await page.getByTestId('desktop-agent-approval').waitFor({ timeout: 10_000 })
      },
      // Allow fades in as the card grows into view, so the shot is the first
      // frame that shows the card alone.
      inView: true,
      moment: async page => ({
        armed: await page.getByTestId('desktop-agent-approval').getAttribute('data-armed'),
        allow: await page.getByTestId('desktop-agent-allow').getAttribute('aria-disabled'),
        fade: Number(await page.getByTestId('desktop-agent-allow').locator('xpath=..').evaluate(el => getComputedStyle(el).opacity)),
      }),
      check: async (page, seen) => {
        assert('Allow takes no press in its first 0.5 s', seen.armed === 'false' && seen.allow === 'true', JSON.stringify(seen))
        // Read and shot at the same instant: the shot shows Allow fading in.
        assert('Allow still well short of full, in the shot', seen.fade <= 0.75, JSON.stringify(seen))
        assert('nothing on the card holds the focus', await page.evaluate(() => !document.activeElement?.closest('[data-testid="desktop-agent-approval"]')))
        const stop = await stopInItsSlot(page)
        await namedStopOn(page, 'desktop-agent-approval')
        const allow = await boxIn(page, 'desktop-agent-allow')
        assert('Allow lands well clear of Stop', allow.x - (stop.x + stop.width) >= CLEAR_OF_STOP && allow.y > stop.y, JSON.stringify({ stop, allow }))
        assert('the waving ghost', (await ghostMoodOf(page)) === 'waiting')
        assert('the attention ring', (await ringOf(page)) === 'attention')
      },
    },
    {
      // Choose how to allow shows the two scopes under the card's buttons, in
      // its own flow: the panel grows the window to hold them, so nothing
      // covers the command and each scope reads in full inside the window.
      name: 'panel-deny-override-scopes',
      state: agentState({ state: 'running', target_app: 'Terminal' }),
      running: true,
      rows: OVERRIDE_ROWS,
      view0: 'island',
      keepPointer: true,
      act: async page => {
        const approval = page.locator('[data-testid="desktop-agent-approval"][data-armed="true"]')
        await approval.waitFor({ timeout: 5_000 })
        await page.getByTestId('deny-override-trigger').click()
        await page.getByTestId('deny-override-scopes').waitFor({ timeout: 5_000 })
        // The scopes grew the card, so they wait out ARM_MS again: shot armed.
        await approval.waitFor({ timeout: 5_000 })
      },
      check: async page => {
        const inside = (a, b) => a && b && a.x >= b.x - 0.5 && a.y >= b.y - 0.5 && a.x + a.width <= b.x + b.width + 0.5 && a.y + a.height <= b.y + b.height + 0.5
        const frame = await page.getByTestId('desktop-agent-frame').boundingBox()
        const body = await page.getByTestId('desktop-agent-approval-body').boundingBox()
        const command = await page.getByTestId('deny-override-command').boundingBox()
        assert('the command in view, inside the window', inside(command, frame) && inside(command, body), JSON.stringify({ command, body, frame }))
        assert('nothing covers the command', await page.getByTestId('deny-override-command').evaluate(el => {
          const r = el.getBoundingClientRect()
          const hit = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2)
          return Boolean(hit && el.contains(hit))
        }))
        assert('no menu over the card', (await page.getByRole('menu').count()) === 0)
        const rows = page.getByTestId('deny-override-scopes').getByRole('button')
        const words = await rows.allInnerTexts()
        assert('Allow once, then Allow for this session', words.length === 2 && words[0].startsWith('Allow once') && words[1].startsWith('Allow for this session'), JSON.stringify(words))
        for (let i = 0; i < 2; i += 1) {
          const row = rows.nth(i)
          const box = await row.boundingBox()
          assert(`scope ${i + 1} inside the window and in view`, inside(box, frame) && inside(box, body), JSON.stringify({ box, body, frame }))
          assert(`scope ${i + 1} reads in full`, await row.evaluate(el => el.scrollHeight <= el.clientHeight + 1 && el.scrollWidth <= el.clientWidth + 1))
        }
        assert('the rule\'s Details, collapsed', (await page.getByTestId('deny-override-details').getAttribute('open')) === null)
        assert('the card still waits', (await page.getByTestId('desktop-agent-approval').count()) === 1)
      },
    },
    {
      // The first of three pages: Previous off, the page, Next.
      name: 'panel-question-multi',
      state: RUNNING,
      running: true,
      rows: [REQUEST, LAUNCHED, READ],
      view0: 'island',
      questions: [PAGES],
      act: page => showCard(page, 'Which note should I add it to?'),
      check: async page => {
        await pagedAt(page, 1)
        assert('Next in Submit\'s place', (await card(page).getByTestId('compact-question-next').count()) === 1 && (await card(page).getByTestId('compact-question-submit').count()) === 0)
        assert('what Dismiss does, on screen', await card(page).getByTestId('compact-question-dismiss-hint').isVisible())
        await stopInItsSlot(page)
        await namedStopOn(page, 'compact-question-card')
      },
    },
    {
      // The middle page, a question of several answers: two boxes on.
      name: 'panel-question-pages',
      state: RUNNING,
      running: true,
      rows: [REQUEST, LAUNCHED, READ],
      view0: 'island',
      questions: [PAGES],
      act: async page => {
        await showCard(page, 'Which note should I add it to?')
        await toPage(page, 2, 'Which lists should I add it to?')
        await card(page).getByRole('button', { name: 'Groceries' }).click()
        await card(page).getByRole('button', { name: 'Pantry' }).click()
        await armed(page)
      },
      check: async page => {
        await pagedAt(page, 2)
        const on = await card(page).getByRole('button', { pressed: true }).allInnerTexts()
        assert('two answers on', on.map(t => t.trim()).join() === 'Groceries,Pantry', on.join())
        const boxes = await card(page).getByTestId('compact-question-choices').getByRole('button').evaluateAll(pills => pills.map(p => p.querySelector('span[aria-hidden="true"]')?.className.includes('rounded-[3px]') ?? false))
        assert('each answer carries its box', boxes.length === 3 && boxes.every(Boolean), JSON.stringify(boxes))
        assert('the header is a prefix', (await card(page).getByTestId('compact-question-header').innerText()).trim().toLowerCase() === 'lists')
      },
    },
    {
      // The last page, nothing answered yet: what is still unanswered, and Submit.
      name: 'panel-question-last-page',
      state: RUNNING,
      running: true,
      rows: [REQUEST, LAUNCHED, READ],
      view0: 'island',
      questions: [PAGES],
      act: async page => {
        await showCard(page, 'Which note should I add it to?')
        await toPage(page, 3, 'Should it go at the top?')
      },
      check: async page => {
        await pagedAt(page, 3)
        const left = (await card(page).getByTestId('compact-question-unanswered').innerText()).trim()
        assert('what is still unanswered', left === '3 still unanswered', left)
        assert('Submit, waiting for every answer', await card(page).getByTestId('compact-question-submit').isVisible() && await card(page).getByTestId('compact-question-submit').isDisabled())
      },
    },
    {
      name: 'panel-question-limit',
      state: RUNNING,
      running: true,
      rows: [REQUEST, LAUNCHED, READ],
      view0: 'island',
      questions: [QUESTION],
      act: async page => {
        await showCard(page, 'Which note should I add it to?')
        const words = 'Put it under the eggs, please. '.repeat(Math.ceil(NEAR_LIMIT / 31)).slice(0, NEAR_LIMIT)
        await card(page).getByTestId('compact-question-answer').fill(words)
        await card(page).getByTestId('custom-answer-chars-left').getByText('characters left').waitFor({ timeout: 5_000 })
        await card(page).getByTestId('compact-question-answer').blur()
        await armed(page)
      },
      check: async page => {
        const left = (await card(page).getByTestId('custom-answer-chars-left').innerText()).trim()
        assert('the count shows near the limit', left === `${ASK_ANSWER_LIMIT - NEAR_LIMIT} characters left`, left)
        assert('Submit takes the words', await card(page).getByTestId('compact-question-submit').isEnabled())
      },
    },
    {
      // Words kept during a run: Send what you said is the row's one control.
      name: 'panel-run-row-holding',
      state: agentState(),
      streaming: true,
      view0: 'pill',
      routes: speechPosts,
      act: async (page, ctl) => {
        await sessionRun(page, ctl, runRows)
        await betweenSteps(page)
        keepWords(ctl)
        await page.getByTestId('desktop-agent-mark-face').getByTestId('desktop-agent-take-heard').waitFor({ timeout: 10_000 })
      },
      check: async page => {
        await stopInItsSlot(page)
        const controls = await rowControls(page, 'desktop-agent-mark-face')
        assert('three controls: Stop, Send what you said, the orb', controls === 'desktop-agent-stop,desktop-agent-take-heard,desktop-agent-mark', controls)
      },
    },
    {
      // The run paused while the session listens: Resume is the row's one control.
      name: 'panel-run-row-paused',
      state: agentState(),
      streaming: true,
      view0: 'pill',
      routes: speechPosts,
      act: async (page, ctl) => {
        await sessionRun(page, ctl, runRows)
        await betweenSteps(page)
        ctl.setState(agentState({ state: 'paused', reason: 'takeover', target_app: 'Notes' }))
        await page.getByTestId('desktop-agent-mark-face').getByTestId('desktop-agent-resume').waitFor({ timeout: 10_000 })
      },
      check: async page => {
        await stopInItsSlot(page)
        const controls = await rowControls(page, 'desktop-agent-mark-face')
        assert('three controls: Stop, Resume, the orb', controls === 'desktop-agent-stop,desktop-agent-resume,desktop-agent-mark', controls)
        assert('the level bars: the session listens on', await page.getByTestId('desktop-agent-bars').isVisible())
        // The step in whole words or none: the characters in view, read off
        // their own boxes, end at a word's end, and never at a lone dot.
        const shown = await page.getByTestId('desktop-agent-chip-word').evaluate(el => {
          const box = el.getBoundingClientRect()
          const walk = document.createTreeWalker(el, NodeFilter.SHOW_TEXT)
          let text = ''
          for (let node = walk.nextNode(); node; node = walk.nextNode()) {
            for (let i = 0; i < node.data.length; i += 1) {
              const range = document.createRange()
              range.setStart(node, i)
              range.setEnd(node, i + 1)
              const r = range.getBoundingClientRect()
              if (r.width > 0 && r.bottom <= box.bottom + 0.5 && r.right <= box.right + 0.5) text += node.data[i]
            }
          }
          return { text: text.replaceAll('\u00a0', ' ').trim(), full: el.textContent.replaceAll('\u00a0', ' ') }
        })
        const ends = shown.text.length === shown.full.length || shown.full.charAt(shown.text.length) === ' '
        assert('Paused, then the step in whole words or none', shown.text.startsWith('Paused') && shown.full.startsWith(shown.text) && ends && !shown.text.endsWith('·'), JSON.stringify(shown))
      },
    },
    // A voice that is not on, on the opened run whose run ended with no
    // step: the microphone blocked, and voice not set up. The notes line says
    // each with its own icon; the slot holds nothing.
    ...[
      { name: 'panel-stopped-mic-blocked', bridge: { mic: 'denied' }, note: 'desktop-agent-allow-mic' },
      { name: 'panel-stopped-voice-off', voice: false, note: 'desktop-agent-voice-off' },
    ].map(({ name, bridge, voice, note }) => ({
      name,
      state: agentState(),
      view0: 'pill',
      ...(bridge ? { bridge } : {}),
      ...(voice === false ? { voice } : {}),
      act: async (page, ctl) => {
        await page.evaluate(() => window.__desktopAgentFixture.presses.forEach(cb => cb()))
        await page.getByTestId(note).waitFor({ timeout: 10_000 })
        ctl.setState(RUNNING)
        await viewIs(page, 'mark')
        await page.getByTestId('desktop-agent-mark').click()
        await viewIs(page, 'island')
        ctl.setState(agentState({ state: 'idle', reason: 'stopped' }))
        await page.getByTestId('desktop-agent-run-row').getByTestId('desktop-agent-stop').waitFor({ state: 'detached', timeout: 10_000 })
      },
      check: async page => {
        const row = page.getByTestId('desktop-agent-run-row')
        assert('nothing in the opened run\'s slot', (await row.getByTestId('desktop-agent-slot').count()) === 0 && (await row.locator('svg.lucide-mic-off, svg.lucide-mic').count()) === 0)
        assert('the notes line says it, with its icon', await page.getByTestId(note).isVisible() && (await page.getByTestId(note).locator('svg.lucide-mic-off').count()) === 1)
      },
    })),
    {
      // A session whose next capture will not start closes and says so. Set
      // by a fixture: the page's AudioContext throws, and the wall clock moves
      // past the session's roll (`ROLL_AFTER_MS`, 240 s) before an endpoint,
      // so the capture rolls and the next one fails to start with no voice
      // error, as one on a microphone with no audio track does. The slot of
      // the run that follows says the listening stopped, and no voice failure
      // takes it. A `moment` scene, for its own clock; only the wall time
      // moves, so the motions keep the time they run on.
      name: 'panel-glyph-listening-stopped',
      state: agentState(),
      streaming: true,
      view0: 'pill',
      routes: speechPosts,
      act: async (page, ctl) => {
        await listen(page)
        await sttOpened(page, ctl)
        const first = ctl.stt.at(-1)
        let asked = false
        first.onMessage(m => { if (typeof m === 'string') asked = true })
        await page.evaluate(() => { window.AudioContext = class { constructor() { throw new DOMException('The stream has no audio track', 'InvalidStateError') } } })
        await page.clock.setSystemTime(await page.evaluate(() => Date.now()) + 241_000)
        ctl.hear('endpoint', { complete: true })
        // The roll asks the stream for its last words; the stream gives none and closes.
        for (let waited = 0; !asked && waited < 10_000; waited += 100) await page.waitForTimeout(100)
        assert('the roll ends the capture', asked)
        await first.close()
        await page.getByTestId('desktop-agent-listening-ended').waitFor({ timeout: 10_000 })
        // A run that starts under the notice opens to the island, for the notice.
        ctl.setState(RUNNING)
        await viewIs(page, 'island')
        ctl.setState(agentState({ state: 'idle', reason: 'stopped' }))
        await page.locator('[data-desktop-agent-slot="listening-stopped"]').waitFor({ timeout: 10_000 })
      },
      moment: async () => ({}),
      check: async page => {
        const slot = page.getByTestId('desktop-agent-run-row').locator('[data-desktop-agent-slot="listening-stopped"]')
        assert('the listening-stopped glyph in the opened run\'s slot', await slot.isVisible() && (await slot.locator('svg.lucide-mic-off').count()) === 1)
        assert('no control draws it', (await slot.locator('xpath=ancestor::button').count()) === 0 && (await page.locator('button .lucide-mic-off').count()) === 0)
        assert('no voice error in its place', (await page.getByTestId('desktop-agent-voice-error').count()) === 0 && (await page.getByTestId('desktop-agent-listening-ended').innerText()).trim() === 'Listening stopped')
      },
    },
    {
      // Words kept on the opened run: Send what you said is the head row's
      // one control, in Pause's place.
      name: 'panel-opened-head-holding',
      state: agentState(),
      streaming: true,
      view0: 'pill',
      routes: speechPosts,
      act: async (page, ctl) => {
        await sessionRun(page, ctl, [REQUEST, LAUNCHED, READ])
        await page.getByTestId('desktop-agent-mark').click()
        await viewIs(page, 'island')
        await page.getByTestId('desktop-agent-step').first().waitFor({ timeout: 10_000 })
        keepWords(ctl)
        await page.getByTestId('desktop-agent-run-row').getByTestId('desktop-agent-take-heard').waitFor({ timeout: 10_000 })
      },
      check: async page => {
        await stopInItsSlot(page)
        const controls = await rowControls(page, 'desktop-agent-run-row')
        assert('three controls: Stop, Send what you said, the orb', controls === 'desktop-agent-stop,desktop-agent-take-heard,desktop-agent-collapse', controls)
        assert('Pause off until the words go', (await page.getByTestId('desktop-agent-pause').count()) === 0)
      },
    },
    {
      // A refused ask on the panel's Permissions card: the row offers Open
      // System Settings and its line says where to look.
      name: 'panel-permissions-open-settings',
      state: agentState(),
      input: 'typing',
      view0: 'pill',
      bridge: { askAnswer: 'not_owner', grants: { accessibility: 'missing', screen_recording: 'granted' } },
      act: async page => {
        const card = page.getByTestId('desktop-agent-island').getByTestId('permissions-card')
        await card.getByTestId('permissions-allow-accessibility').click()
        await card.getByTestId('permissions-open-accessibility').waitFor({ timeout: 5_000 })
      },
      check: async page => {
        const card = page.getByTestId('desktop-agent-island').getByTestId('permissions-card')
        const open = (await card.getByTestId('permissions-open-accessibility').innerText()).trim()
        assert('the row offers Open System Settings', open === 'Open System Settings', open)
        assert('Allow is gone', (await card.getByTestId('permissions-allow-accessibility').count()) === 0)
        const line = card.getByTestId('permissions-answer-accessibility')
        assert('the answer is the refusal', (await line.getAttribute('data-answer')) === 'not_owner')
        const text = (await line.innerText()).trim()
        assert('its line names that button', text.startsWith('Click Open System Settings, then'), text)
        assert('Screen Recording reads allowed', (await card.getByTestId('permissions-row-screen_recording').getAttribute('data-view')) === 'on')
        for (const grant of ['accessibility', 'screen_recording']) await grantRowReadsClear(page, grant)
        await wholePermissionsCard(page)
      },
    },
    {
      // A grant macOS applies only after a restart: Allowed, then Restart Kiro
      // Crew, and the line that says what a restart costs.
      name: 'panel-permissions-restart',
      state: agentState(),
      input: 'typing',
      view0: 'pill',
      bridge: { grants: { accessibility: 'granted', screen_recording: 'restart' } },
      act: async page => { await page.getByTestId('desktop-agent-island').getByTestId('permissions-restart-screen_recording').waitFor({ timeout: 10_000 }) },
      check: async page => {
        const card = page.getByTestId('desktop-agent-island').getByTestId('permissions-card')
        assert('Accessibility reads allowed', (await card.getByTestId('permissions-row-accessibility').getAttribute('data-view')) === 'on')
        const restart = card.getByTestId('permissions-restart-screen_recording')
        assert('Screen Recording offers Restart Kiro Crew', (await restart.innerText()).trim() === 'Restart Kiro Crew' && await restart.isEnabled())
        assert('Allowed beside it', (await card.getByTestId('permissions-on-screen_recording').innerText()).trim() === 'Allowed')
        const cost = (await card.getByTestId('permissions-restart-cost-screen_recording').innerText()).trim()
        assert('the restart line says what it costs', cost === 'Your open chats restart. Your messages stay.', cost)
        for (const grant of ['accessibility', 'screen_recording']) await grantRowReadsClear(page, grant)
        await wholePermissionsCard(page)
      },
    },
  ]
}
