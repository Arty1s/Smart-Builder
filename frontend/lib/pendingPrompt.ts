/** A prompt typed on the landing page, carried through sign-up into /chat. */
export const PENDING_PROMPT_KEY = "skept:pendingPrompt";

export function takePendingPrompt(): string | null {
  try {
    const v = sessionStorage.getItem(PENDING_PROMPT_KEY);
    if (v) sessionStorage.removeItem(PENDING_PROMPT_KEY);
    return v;
  } catch {
    return null;
  }
}
