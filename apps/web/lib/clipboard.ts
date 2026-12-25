/**
 * Puts text on the clipboard, from a press. Where the API is missing or refused (a page
 * inside another, Safari), falls back to copying a hidden selection. Rejects when both fail.
 * Mechanics from https://uiarc.dev/r/copy-button.json.
 */
export async function writeClipboard(text: string): Promise<void> {
  try {
    await navigator.clipboard.writeText(text);
    return;
  } catch {
    // The older way, below.
  }
  const active = document.activeElement as HTMLElement | null;
  const area = document.createElement("textarea");
  area.value = text;
  // Drawn off the screen, where iOS still selects it; at 16px it does not zoom.
  area.style.cssText = `position:absolute;left:-9999px;top:${window.scrollY}px;font-size:16px`;
  document.body.appendChild(area);
  area.select();
  area.setSelectionRange(0, text.length);
  const copied = document.execCommand("copy");
  area.remove();
  active?.focus({ preventScroll: true });
  if (!copied) throw new Error("copy_refused");
}
