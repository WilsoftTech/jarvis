// Local editor state only. Neither choice invokes the host or submits a question.
export interface Draft {
  text: string;
  pending: string | null;
}

export const emptyDraft: Draft = { text: "", pending: null };

export function dictate(current: Draft, words: string): Draft {
  if (!words.trim() || current.pending !== null || current.text === words) return current;
  return current.text.trim()
    ? { ...current, pending: words }
    : { text: words, pending: null };
}

export function choose(current: Draft, useVoice: boolean): Draft {
  return { text: useVoice && current.pending !== null ? current.pending : current.text, pending: null };
}
