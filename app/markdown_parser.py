from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, List

from markdown_it import MarkdownIt
from markdown_it.token import Token


@dataclass(frozen=True)
class ParsedMarkdown:
    text: str
    total_chars: int


def _iter_inline_text(tokens: Iterable[Token]) -> Iterable[str]:
    for tok in tokens:
        if tok.type == "text":
            yield tok.content
        elif tok.type == "code_inline":
            yield tok.content
        elif tok.type == "softbreak":
            yield "\n"
        elif tok.type == "hardbreak":
            yield "\n"
        elif tok.type in {"em_open", "em_close", "strong_open", "strong_close"}:
            continue
        elif tok.type in {"link_open", "link_close"}:
            continue
        else:
            if tok.children:
                yield from _iter_inline_text(tok.children)


def parse_markdown_to_speech_text(markdown_text: str) -> ParsedMarkdown:
    md = MarkdownIt("commonmark")
    tokens = md.parse(markdown_text)

    out_lines: List[str] = []
    i = 0

    while i < len(tokens):
        tok = tokens[i]

        # Skip fenced/indented code blocks entirely
        if tok.type in {"fence", "code_block"}:
            i += 1
            continue

        # Headings: read like normal text, then add a short pause via punctuation.
        if tok.type == "heading_open":
            i += 1
            heading_parts: List[str] = []
            while i < len(tokens) and tokens[i].type != "heading_close":
                if tokens[i].type == "inline":
                    heading_parts.extend(list(_iter_inline_text(tokens[i].children or [])))
                i += 1
            heading = "".join(heading_parts).strip()
            if heading:
                out_lines.append(heading + ".")
            i += 1
            continue

        # Bullet items: read line-by-line
        if tok.type == "list_item_open":
            i += 1
            item_parts: List[str] = []
            while i < len(tokens) and tokens[i].type != "list_item_close":
                if tokens[i].type == "inline":
                    item_parts.extend(list(_iter_inline_text(tokens[i].children or [])))
                i += 1
            item = "".join(item_parts).strip()
            if item:
                out_lines.append(item)
            i += 1
            continue

        # Paragraph text
        if tok.type == "paragraph_open":
            i += 1
            para_parts: List[str] = []
            while i < len(tokens) and tokens[i].type != "paragraph_close":
                if tokens[i].type == "inline":
                    para_parts.extend(list(_iter_inline_text(tokens[i].children or [])))
                i += 1
            para = "".join(para_parts).strip()
            if para:
                out_lines.append(para)
            i += 1
            continue

        i += 1

    cleaned_lines: List[str] = []
    for line in out_lines:
        line = " ".join(line.replace("\t", " ").split())
        if line:
            cleaned_lines.append(line)

    speech_text = "\n".join(cleaned_lines).strip()
    return ParsedMarkdown(text=speech_text, total_chars=len(speech_text))

