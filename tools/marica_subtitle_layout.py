"""Chinese subtitle pagination, shared by the runtime asset builder, the
proofreader and the offline previewer.

The old implementation split on ASCII spaces.  Chinese has no spaces, so a
long cue was treated as one word and chopped at an arbitrary character.  That
produced pages beginning with punctuation and pages ending mid-sentence.

This module keeps one authoritative algorithm:

* break after Chinese sentence/clause punctuation when possible;
* never leave a closing punctuation mark at the start of a page (避头);
* never leave an opening mark at the end of a page (避尾);
* keep ASCII words/numbers together;
* report ``hard_cut`` only when no natural break exists at all.

``width`` is a callable returning the rendered pixel width of a string so the
runtime (advance table), the scanner and the previewer all agree.
"""
from __future__ import annotations

from dataclasses import dataclass, field

MAX_WIDTH = 300

# Safe break points: after these characters a page break reads naturally.
SENTENCE_END = set("。！？!?…；;．.")
CLAUSE_END = set("，,、：:」』》”）】〉〕—")
BREAK_AFTER = SENTENCE_END | CLAUSE_END

# 禁则：不能出现在页首 / 页尾
NO_PAGE_START = set("。！？!?…；;．.，,、：:」』》”）】〉〕ぁぃぅぇぉっゃゅょ")
NO_PAGE_END = set("「『《“‘（【〈〔")

# Chinese has no spaces, so a raw character cut chops words in half
# (「前往 / 战后 / 化为」).  We deliberately do NOT guess word boundaries from
# single characters: cues without a usable punctuation break are rewritten by
# the proofreader (adding a comma / colon) instead.
MIN_LEAD = 5   # a page must keep at least 5 rendered tokens on the left
MIN_TAIL = 5   # and at least 5 tokens must remain for the following page(s)

import re

_ASCII_WORD = re.compile(r"[A-Za-z0-9.%+\-/]+")


@dataclass
class SplitResult:
    pages: list[str] = field(default_factory=list)
    hard_cut: bool = False


def tokenize(text: str) -> list[str]:
    """Split into render tokens, keeping ASCII words/numbers intact."""
    text = text.replace("|", " ").replace("\n", " ").replace("　", " ").strip()
    out: list[str] = []
    i = 0
    while i < len(text):
        m = _ASCII_WORD.match(text, i)
        if m:
            out.append(m.group(0))
            i = m.end()
        else:
            out.append(text[i])
            i += 1
    return out


def split_pages(text: str, width, max_width: int = MAX_WIDTH) -> SplitResult:
    """Paginate one subtitle cue.  ``width`` maps a string to pixel width."""
    tokens = tokenize(text)
    if not tokens:
        return SplitResult()
    if width("".join(tokens)) <= max_width:
        return SplitResult(["".join(tokens)])

    result = SplitResult()
    work = list(tokens)
    while work:
        # Greedily fill one page; ASCII words are already single tokens.
        n = 0
        while n < len(work) and width("".join(work[:n + 1])) <= max_width:
            n += 1
        if n == 0:
            n = 1  # a single token wider than one page
        chunk = work[:n]
        if n == len(work):
            tail = "".join(chunk).strip()
            if tail:
                result.pages.append(tail)
            break

        # Search the WHOLE page for a natural break, not just its second half.
        # A comma at 1/3 of the page is far better than splitting a Chinese
        # word at the last character.  Later breaks still win, so pages stay
        # reasonably full.
        cut = None
        for break_set in (SENTENCE_END, CLAUSE_END, {" "}):
            for k in range(n - 1, MIN_LEAD - 1, -1):
                if (chunk[k - 1] in break_set
                        and len(work) - k >= MIN_TAIL):
                    cut = k
                    break
            if cut:
                break
        if cut is None:
            cut = n
            result.hard_cut = True

        page = chunk[:cut]
        rest = chunk[cut:] + work[n:]
        # 避尾：开引号/开括号不能留在页尾
        while page and rest and page[-1] in NO_PAGE_END:
            rest.insert(0, page.pop())
        # 避头：闭标点并入上一页（标点很窄，允许略微超宽）
        while (rest and page and rest[0] in NO_PAGE_START
               and width("".join(page + [rest[0]])) <= max_width + 16):
            page.append(rest.pop(0))
        body = "".join(page).strip()
        if body:
            result.pages.append(body)
        while rest and rest[0] == " ":
            rest.pop(0)
        work = rest

    # A page consisting only of closing punctuation belongs to the previous one.
    merged: list[str] = []
    for page in result.pages:
        if merged and len(page) == 1 and page in NO_PAGE_START:
            merged[-1] += page
        else:
            merged.append(page)
    result.pages = [p for p in merged if p]
    return result


def page_durations(pages: list[str], start: float, end: float, width,
                   min_page: float = 1.0) -> list[tuple[float, float]]:
    """Allocate cue time by rendered width, with a floor for multi-page cues."""
    total = max(0.0, end - start)
    if not pages:
        return []
    weights = [max(1, width(p)) for p in pages]
    if len(pages) == 1:
        # A single short page simply follows its (short) voice clip.
        return [(start, start + total)]
    if total >= min_page * len(pages):
        extra = total - min_page * len(pages)
        spans = [min_page + extra * w / sum(weights) for w in weights]
    else:
        spans = [total * w / sum(weights) for w in weights]
    out, cursor = [], start
    for span in spans:
        out.append((cursor, cursor + span))
        cursor += span
    return out
