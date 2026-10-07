"""Original-substring chunks with exact token counts and character offsets."""

import re


def token_count(tokenizer, text):
    """Exact input-token count, with special tokens; never silently truncate."""
    return len(tokenizer.encode(text, add_special_tokens=True, truncation=False))


def make_chunks(text, tokenizer, prefix, budget):
    """Prefer sentence/newline boundaries, with fitted splits for oversized units.

    Each chunk is an original substring. Offsets index Python Unicode characters,
    not encoded bytes. There is no overlap or rewriting. Forced splits can cut
    through a word/grapheme and are recorded for later inspection.
    """
    ends = [m.end() for m in re.finditer(r"(?<=[.!?।。！？])\s+|\n+", text)]
    if not ends or ends[-1] != len(text):
        ends.append(len(text))
    chunks = []
    start = end = 0

    def emit(stop, forced=False):
        nonlocal start
        raw = text[start:stop]
        if raw.strip():
            exact = prefix + raw
            count = token_count(tokenizer, exact)
            if count > budget:
                raise ValueError("Chunk exceeds token budget; refused silent truncation.")
            chunks.append(
                {
                    "chunk_index": len(chunks),
                    "chunk_text": raw,
                    "embedded_text": exact,
                    "start_offset": start,
                    "end_offset": stop,
                    "token_count": count,
                    "forced_split": forced,
                }
            )
        start = stop

    for boundary in ends:
        if token_count(tokenizer, prefix + text[start:boundary]) <= budget:
            end = boundary
            continue
        if end > start:
            emit(end)
        while token_count(tokenizer, prefix + text[start:boundary]) > budget:
            lo, hi, best = start + 1, boundary, start
            while lo <= hi:
                middle = (lo + hi) // 2
                if token_count(tokenizer, prefix + text[start:middle]) <= budget:
                    best, lo = middle, middle + 1
                else:
                    hi = middle - 1
            if best == start:
                raise ValueError("Budget cannot contain one character plus model prefix.")
            space = text.rfind(" ", start, best)
            if space > start and space >= start + int(0.7 * (best - start)):
                if token_count(tokenizer, prefix + text[start : space + 1]) <= budget:
                    best = space + 1
            emit(best, True)
            end = start
        end = boundary
    if start < len(text):
        emit(len(text))
    if not chunks:
        raise ValueError("Empty text has no embedding chunks.")
    return chunks
