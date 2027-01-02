import assert from "node:assert/strict";
import { afterEach, beforeEach, mock, test } from "node:test";
import { EARLY_TAPS, keepEarlyTaps } from "./early-taps";

type Tap = { isTrusted: boolean; target: unknown; eventPhase: number };

/** A page with buttons that count what reaches them. `asleep`: React stops the tap on its way. */
function page() {
  const heard = new Set<(event: Tap) => void>();
  const win = {
    document: {
      addEventListener: (_: string, tap: (event: Tap) => void) => heard.add(tap),
      removeEventListener: (_: string, tap: (event: Tap) => void) => heard.delete(tap),
    },
  } as unknown as Window;
  keepEarlyTaps(win);
  const button = (more: Record<string, unknown> = {}) => {
    const hears = new Set<() => void>();
    const one = {
      isConnected: true,
      disabled: false,
      asleep: false,
      pressed: 0,
      closest: (what: string): unknown => (what === "button" ? one : null),
      addEventListener: (_: string, hear: () => void) => hears.add(hear),
      removeEventListener: (_: string, hear: () => void) => hears.delete(hear),
      click() {
        if (one.asleep) return;
        one.pressed += 1;
        for (const hear of hears) hear();
      },
      ...more,
    };
    return one;
  };
  const tap = (target: unknown, more: Partial<Tap> = {}) => {
    const event = { isTrusted: true, target, eventPhase: 1, ...more };
    for (const one of heard) one(event);
    if (more.eventPhase === undefined) event.eventPhase = 0; // the tap is over
  };
  const wake = () => win.__awake?.();
  return { button, tap, wake, listening: () => heard.size };
}

beforeEach(() => mock.timers.enable({ apis: ["setTimeout", "Date"] }));
afterEach(() => mock.timers.reset());

test("a tap on a page React does not have yet is given once React has it", () => {
  const { button, tap, wake, listening } = page();
  const sent = button();
  tap(sent);
  mock.timers.tick(2400);
  assert.equal(sent.pressed, 0);
  wake();
  mock.timers.tick(0);
  mock.timers.tick(9000);
  assert.equal(sent.pressed, 1);
  assert.equal(listening(), 0);
});

test("a part of the page that still sleeps is given the tap when it wakes, once", () => {
  const { button, tap, wake } = page();
  const sent = button({ asleep: true });
  tap(sent);
  wake();
  for (let waited = 0; waited < 400; waited += 50) mock.timers.tick(50);
  assert.equal(sent.pressed, 0);
  sent.asleep = false;
  for (let waited = 0; waited < 400; waited += 50) mock.timers.tick(50);
  assert.equal(sent.pressed, 1);
});

test("the tap that woke React is answered by React, and not given a second time", () => {
  const { button, tap, wake } = page();
  const sent = button();
  tap(sent, { eventPhase: 1 }); // still on its way when the page wakes
  wake();
  mock.timers.tick(0);
  mock.timers.tick(9000);
  assert.equal(sent.pressed, 0);
});

test("nothing is pressed for somebody: a button that left, a form, a script, a wait too long", () => {
  for (const [more, how, wait] of [
    [{ isConnected: false }, {}, 0],
    [{ disabled: true }, {}, 0],
    [{ closest: () => ({ disabled: false, closest: () => ({}) }) }, {}, 0],
    [{}, { isTrusted: false }, 0],
    [{}, {}, 8100],
  ] as const) {
    const { button, tap, wake } = page();
    const one = button(more);
    tap(one, how);
    mock.timers.tick(wait);
    wake();
    mock.timers.tick(0);
    assert.equal(one.pressed, 0);
  }
});

test("a second tap elsewhere takes the place of the first", () => {
  const { button, tap, wake } = page();
  const [first, second, third] = [button(), button(), button()];
  tap(first);
  tap(second);
  wake();
  mock.timers.tick(0);
  assert.deepEqual([first.pressed, second.pressed], [0, 1]);
  const other = page();
  other.tap(third);
  other.tap({ closest: () => null }); // beside every button: they gave it up
  other.wake();
  mock.timers.tick(0);
  assert.equal(third.pressed, 0);
});

test("what the page carries is the function itself, alone", () => {
  assert.match(EARLY_TAPS, /^\(function keepEarlyTaps\(/);
  assert.doesNotMatch(EARLY_TAPS, /import|require\(/);
});
