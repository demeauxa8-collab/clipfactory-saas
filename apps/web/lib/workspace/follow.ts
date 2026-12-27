/** Where a video is: as a page shows it, or as it was last read. */
export type Progress = { status: string; step: string | null; ready: number };

/** The page is older than the last reading: since then the video ended, changed step or gave a clip. */
export function isBehind(shown: Progress, read: Progress): boolean {
  return shown.status !== read.status || shown.step !== read.step || shown.ready !== read.ready;
}

/**
 * How long a page is given to arrive before it is asked for again. Not less: the router shows the
 * last page it was asked for, so a request made too soon puts off the answer already on its way.
 */
export const WAITS_MS = [4000, 6000, 10_000];

/**
 * Asks for the page, then again after each wait, until the returned function is called: sending a
 * request proves nothing, only the page itself can say that it has arrived.
 */
export function askUntilStopped(ask: () => void, giveUp: () => void): () => void {
  let timer: ReturnType<typeof setTimeout> | undefined;
  const turn = (count: number) => {
    if (count === WAITS_MS.length) return giveUp();
    ask();
    timer = setTimeout(turn, WAITS_MS[count], count + 1);
  };
  turn(0);
  return () => clearTimeout(timer);
}
