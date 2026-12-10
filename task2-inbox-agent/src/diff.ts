export interface WordDiffSegment {
  type: "equal" | "insert" | "delete";
  text: string;
}

export interface ExactDiffResult {
  edited: boolean;
  wordSegments: WordDiffSegment[];
  addedWords: number;
  removedWords: number;
  editDistanceChars: number;
  charDeltaSummary: string;
}

function normalizeLineEndings(text: string): string {
  return text.replace(/\r\n/g, "\n").trim();
}

function tokenizeWordsAndSpaces(text: string): string[] {
  return text.split(/(\s+)/).filter((part) => part.length > 0);
}

/**
 * Compute exact LCS-based word diff segments between AI draft and human final reply.
 */
function computeWordLcsSegments(left: string[], right: string[]): WordDiffSegment[] {
  const n = left.length;
  const m = right.length;
  const dp: number[][] = Array.from({ length: n + 1 }, () =>
    new Array<number>(m + 1).fill(0)
  );

  for (let i = n - 1; i >= 0; i -= 1) {
    const row = dp[i];
    const nextRow = dp[i + 1];
    if (!row || !nextRow) continue;
    for (let j = m - 1; j >= 0; j -= 1) {
      if (left[i] === right[j]) {
        row[j] = (nextRow[j + 1] ?? 0) + 1;
      } else {
        row[j] = Math.max(nextRow[j] ?? 0, row[j + 1] ?? 0);
      }
    }
  }

  const segments: WordDiffSegment[] = [];
  let i = 0;
  let j = 0;

  const pushSegment = (type: WordDiffSegment["type"], text: string): void => {
    const last = segments[segments.length - 1];
    if (last && last.type === type) {
      last.text += text;
    } else {
      segments.push({ type, text });
    }
  };

  while (i < n && j < m) {
    const leftTok = left[i] ?? "";
    const rightTok = right[j] ?? "";
    if (leftTok === rightTok) {
      pushSegment("equal", leftTok);
      i += 1;
      j += 1;
    } else if ((dp[i + 1]?.[j] ?? 0) >= (dp[i]?.[j + 1] ?? 0)) {
      pushSegment("delete", leftTok);
      i += 1;
    } else {
      pushSegment("insert", rightTok);
      j += 1;
    }
  }

  while (i < n) {
    pushSegment("delete", left[i] ?? "");
    i += 1;
  }
  while (j < m) {
    pushSegment("insert", right[j] ?? "");
    j += 1;
  }

  return segments;
}

/**
 * Compute character-level Levenshtein edit distance using two rolling rows (O(min(N,M)) space).
 */
export function levenshteinChars(a: string, b: string): number {
  if (a === b) return 0;
  if (a.length === 0) return b.length;
  if (b.length === 0) return a.length;

  let prev = Array.from({ length: b.length + 1 }, (_, idx) => idx);
  let curr = new Array<number>(b.length + 1).fill(0);

  for (let i = 1; i <= a.length; i += 1) {
    curr[0] = i;
    const chA = a[i - 1];
    for (let j = 1; j <= b.length; j += 1) {
      const cost = chA === b[j - 1] ? 0 : 1;
      const del = (prev[j] ?? 0) + 1;
      const ins = (curr[j - 1] ?? 0) + 1;
      const sub = (prev[j - 1] ?? 0) + cost;
      curr[j] = Math.min(del, ins, sub);
    }
    [prev, curr] = [curr, prev];
  }

  return prev[b.length] ?? 0;
}

function countNonWhitespaceWords(text: string): number {
  const trimmed = text.trim();
  if (!trimmed) return 0;
  return trimmed.split(/\s+/).length;
}

export function computeExactDiff(aiDraftRaw: string, humanFinalRaw: string): ExactDiffResult {
  const aiDraft = normalizeLineEndings(aiDraftRaw);
  const humanFinal = normalizeLineEndings(humanFinalRaw);

  if (aiDraft === humanFinal) {
    return {
      edited: false,
      wordSegments: [{ type: "equal", text: aiDraft }],
      addedWords: 0,
      removedWords: 0,
      editDistanceChars: 0,
      charDeltaSummary: "Unedited (0 chars changed)",
    };
  }

  const leftTokens = tokenizeWordsAndSpaces(aiDraft);
  const rightTokens = tokenizeWordsAndSpaces(humanFinal);
  const wordSegments = computeWordLcsSegments(leftTokens, rightTokens);

  let addedWords = 0;
  let removedWords = 0;
  for (const seg of wordSegments) {
    if (seg.type === "insert") addedWords += countNonWhitespaceWords(seg.text);
    if (seg.type === "delete") removedWords += countNonWhitespaceWords(seg.text);
  }

  const editDistanceChars = levenshteinChars(aiDraft, humanFinal);
  const lenDelta = humanFinal.length - aiDraft.length;
  const deltaStr = lenDelta >= 0 ? `+${lenDelta}` : `${lenDelta}`;

  return {
    edited: true,
    wordSegments,
    addedWords,
    removedWords,
    editDistanceChars,
    charDeltaSummary: `${editDistanceChars} char edits (${deltaStr} chars, +${addedWords}/-${removedWords} words)`,
  };
}
