/**
 * Three faults of the React inside Next 15.5, already repaired in React itself, repaired here until
 * Next ships that React.
 *
 * When the code of a part of the page arrives while React is waking the page, React plays that part
 * again. It then:
 *  - forgets that the part had brothers and sisters, so every id made by `useId` under it is no
 *    longer the one written in the page: `getElementById` finds nothing, and a button that relies on
 *    it is dead until the page is loaded again;
 *  - looks for a box inside itself instead of at its own place, decides that the page is not the one
 *    it was given, throws it away and draws it again: a tap made meanwhile, or words typed, are lost.
 *
 * Measured on slow 4G and a slow phone, 24 loads: wrong ids in 8, page thrown away in 2, the first
 * tap answered in 14. Repaired: 0, 0 and 24.
 *
 * The third is about going from one page to another. A piece of the next page that arrives while
 * React is drawing it wakes React in the middle of its own work: that call was not written down, and
 * the page stayed where it was for ever, with the next one in hand (facebook/react#36134). Measured
 * from a clip to the next one, on a good network: frozen 4 times out of 110. Repaired: 0 of 112.
 *
 * `scripts/react-replay.test.mjs` says when the installed React no longer needs it.
 */
const REPAIRS = [
  {
    // React: `StaticMask` holds `Forked` (1048576).
    from: "workInProgress.flags &= 65011714;",
    to: "workInProgress.flags &= 66060290;",
  },
  {
    // React: `popHydrationStateOnInterruptedWork`, called before the part is played again.
    from: `    case 5:
      resetHooksOnUnwind(next);
    default:
      unwindInterruptedWork(current, next),`,
    to: `    case 5:
      resetHooksOnUnwind(next);
      if (next === hydrationParentFiber) {
        var wasHydrating = isHydrating;
        popToNextHostParent(next);
        isHydrating = !0;
        if (wasHydrating && null !== next.stateNode) nextHydratableInstance = next.stateNode;
      }
    default:
      unwindInterruptedWork(current, next),`,
  },
  {
    // React: `pingSuspendedRoot`, a call received while React is drawing.
    from: "? 0 === (executionContext & 2) && prepareFreshStack(root, 0)",
    to: `? 0 === (executionContext & 2)
        ? prepareFreshStack(root, 0)
        : (workInProgressRootPingedLanes |= pingedLanes)`,
  },
];

/** The same script, repaired; or as it was if it is not the one these repairs were written for. */
function repair(source) {
  if (REPAIRS.some(({ from }) => source.split(from).length !== 2)) return null;
  return REPAIRS.reduce((script, { from, to }) => script.replace(from, () => to), source);
}

module.exports = function reactReplay(source) {
  const repaired = repair(source);
  if (repaired) return repaired;
  this.emitWarning(new Error("react-replay: this React is not the one the repairs were written for. Run npm test."));
  return source;
};
module.exports.repair = repair;
/** For `next.config.ts`: the script the pages use, before anything else reads it. */
module.exports.rule = {
  test: /[\\/]react-dom[\\/]cjs[\\/]react-dom-client\.production\.js$/,
  enforce: "pre",
  loader: __filename,
};
