/**
 * A page is drawn before React has it. In between, a button is on screen and answers nothing: the
 * tap is lost, and nothing says so. On a phone with a slow connection that lasts more than two
 * seconds, and a phone reloads the page by itself when somebody comes back from the app they went
 * to send a message in: the first thing they do there is press a button.
 *
 * This runs before React, from the page itself. The last tap on a button is kept, and given again
 * when React has the page. Links, forms and fields are left alone: the browser answers those.
 */
type Kept = { event: Event; button: HTMLButtonElement; at: number };

declare global {
  interface Window {
    /** React has the page: called once by `Awake`. */
    __awake?: () => void;
  }
}

export function keepEarlyTaps(win: Window, every = 50, patience = 8000): void {
  let kept: Kept | null = null;

  // Written plainly: this text is carried to the page as it is, with nothing to help it.
  function tap(event: Event) {
    if (!event.isTrusted) return;
    const target = event.target as Element | null;
    const button = target && target.closest ? target.closest("button") : null;
    // A second tap is the one that counts, wherever it lands.
    kept = button && !button.disabled && !button.closest("form") ? { event, button, at: Date.now() } : null;
  }

  function give(one: Kept) {
    const { button, at } = one;
    if (!button.isConnected || button.disabled || Date.now() - at > patience) return;
    let heard = false;
    const hears = () => {
      heard = true;
    };
    button.addEventListener("click", hears);
    button.click();
    button.removeEventListener("click", hears);
    // React stops a tap on a part of the page it cannot wake yet: the button never hears it.
    if (!heard) setTimeout(give, every, one);
  }

  win.document.addEventListener("click", tap, true);
  win.__awake = () => {
    win.document.removeEventListener("click", tap, true);
    const one = kept;
    kept = null;
    // Still on its way through the page: it is the tap that woke React, which answers it itself.
    if (one && one.event.eventPhase === 0) setTimeout(give, 0, one);
  };
}

/** The same, as the page carries it: it has to be there before anything else runs. */
export const EARLY_TAPS = `(${keepEarlyTaps.toString()})(window)`;
