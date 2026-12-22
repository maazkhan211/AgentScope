export interface Seg { text: string; changed: boolean }

const MAX_CELLS = 400_000;

/** Word-level diff: the segments of `after`, flagged when a word is new or different. */
export function diffWords(before: string, after: string): Seg[] {
  const a = before.split(/(\s+)/);
  const b = after.split(/(\s+)/);
  if (a.length * b.length > MAX_CELLS) return [{ text: after, changed: before !== after }];
  // Longest common subsequence over tokens (whitespace tokens included).
  const dp: number[][] = Array.from({ length: a.length + 1 }, () => new Array<number>(b.length + 1).fill(0));
  for (let i = a.length - 1; i >= 0; i--)
    for (let j = b.length - 1; j >= 0; j--)
      dp[i]![j] = a[i] === b[j] ? dp[i + 1]![j + 1]! + 1 : Math.max(dp[i + 1]![j]!, dp[i]![j + 1]!);
  const out: Seg[] = [];
  const push = (text: string, changed: boolean) => {
    if (!text) return;
    const last = out[out.length - 1];
    if (last && last.changed === changed) last.text += text;
    else out.push({ text, changed });
  };
  let i = 0, j = 0;
  while (j < b.length) {
    if (i < a.length && a[i] === b[j]) { push(b[j]!, false); i++; j++; }
    else if (i < a.length && dp[i + 1]![j]! >= dp[i]![j + 1]!) i++;
    else { push(b[j]!, true); j++; }
  }
  return out;
}

export function inputToText(inp: { prompt?: string; documents?: { id: string; text: string }[] } | null): string {
  if (!inp) return "";
  const docs = (inp.documents ?? []).map((d) => `[${d.id}] ${d.text}`).join("\n");
  return [inp.prompt ?? "", docs].filter(Boolean).join("\n\n");
}
