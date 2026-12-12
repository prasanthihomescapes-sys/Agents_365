"""Shared UI presentation helpers for Streamlit views."""
import re

_FENCE_OPEN_RE = re.compile(r"^( {0,3})(`{3,}|~{3,})(.*)$")
_ATX_HEADING_RE = re.compile(r"^( {0,3})(#{1,6})([ \t]+.*|[ \t]*)$")


def _split_line_ending(raw_line: str) -> tuple[str, str]:
    if raw_line.endswith("\r\n"):
        return raw_line[:-2], "\r\n"
    if raw_line.endswith("\n"):
        return raw_line[:-1], "\n"
    return raw_line, ""


def _parse_fence_open(line: str) -> tuple[str, int] | None:
    match = _FENCE_OPEN_RE.match(line)
    if not match:
        return None
    fence = match.group(2)
    info = match.group(3)
    char = fence[0]
    if char == "`" and "`" in info:
        return None
    return char, len(fence)


def _is_fence_close(line: str, fence_char: str, fence_len: int) -> bool:
    stripped = line.lstrip(" ")
    leading_spaces = len(line) - len(stripped)
    if leading_spaces > 3:
        return False
    count = 0
    for ch in stripped:
        if ch == fence_char:
            count += 1
        else:
            break
    if count < fence_len:
        return False
    return stripped[count:].strip(" \t") == ""


def demote_markdown_headings(
    markdown_text: str,
    min_level: int = 2,
    strip_leading_h1: bool = False,
) -> str:
    """Shift ATX markdown heading levels so the shallowest heading is at least min_level.

    Heading levels are capped at H6. Lines inside fenced code blocks (triple
    backticks or tildes) are left untouched. When strip_leading_h1 is True, an
    initial ATX H1 line (outside a code fence) is removed before computing the
    heading shift so callers that render their own heading do not duplicate it.
    """
    if not isinstance(min_level, int) or isinstance(min_level, bool) or not 1 <= min_level <= 6:
        raise ValueError("min_level must be an integer between 1 and 6")
    if not markdown_text:
        return markdown_text

    lines = [_split_line_ending(raw) for raw in markdown_text.splitlines(keepends=True)]

    if strip_leading_h1:
        for idx, (text, _ending) in enumerate(lines):
            if text.strip() == "":
                continue
            if _parse_fence_open(text) is not None:
                break
            match = _ATX_HEADING_RE.match(text)
            if match and len(match.group(2)) == 1:
                end_idx = idx + 1
                if end_idx < len(lines) and lines[end_idx][0].strip() == "":
                    end_idx += 1
                lines = lines[:idx] + lines[end_idx:]
            break

    fence_state: tuple[str, int] | None = None
    heading_positions: dict[int, tuple[str, int, str]] = {}
    lowest_level: int | None = None

    for idx, (text, _ending) in enumerate(lines):
        if fence_state is not None:
            if _is_fence_close(text, fence_state[0], fence_state[1]):
                fence_state = None
            continue

        opened = _parse_fence_open(text)
        if opened is not None:
            fence_state = opened
            continue

        match = _ATX_HEADING_RE.match(text)
        if match:
            level = len(match.group(2))
            heading_positions[idx] = (match.group(1), level, match.group(3))
            if lowest_level is None or level < lowest_level:
                lowest_level = level

    if lowest_level is None:
        return "".join(text + ending for text, ending in lines)

    shift = max(0, min_level - lowest_level)
    if shift == 0:
        return "".join(text + ending for text, ending in lines)

    output: list[str] = []
    for idx, (text, ending) in enumerate(lines):
        if idx in heading_positions:
            indent, level, rest = heading_positions[idx]
            new_level = min(6, level + shift)
            output.append(f"{indent}{'#' * new_level}{rest}{ending}")
        else:
            output.append(text + ending)
    return "".join(output)
