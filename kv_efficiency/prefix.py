import re

"""
How much of a new prompt can the KV cache reuse?

The KV cache saves the work the model did on the last prompt. It can only reuse the part at the START that is
exactly the same. As soon as one character is different, everything after it must be processed again, even text
that did not change.
"""

# The section headings that every prompt has (see _build in ctxdrift/pipeline.py).
# re.M lets ^ match at the start of every line, not only at the start of the text.
HEADING = re.compile(r"^### (TASK|REPOSITORY UPDATES|REPOSITORY|YOUR ROLE|PREVIOUS STAGE)", re.M)


def shared_prefix(a: str, b: str) -> int:
    # Count how many characters at the start of both prompts are the same.
    count = 0
    for char_a, char_b in zip(a, b):
        if char_a != char_b:
            break                  # first difference: stop counting
        count += 1
    return count


def split_sections(prompt: str) -> list:
    # Find where each section of the prompt starts and ends.
    # Returns a list like [("TASK", 0, 120), ("REPOSITORY", 120, 9000), ...].
    headings = list(HEADING.finditer(prompt))
    sections = []
    for i, heading in enumerate(headings):
        # A section ends where the next one starts. The last one ends at the end of the prompt.
        if i + 1 < len(headings):
            end = headings[i + 1].start()
        else:
            end = len(prompt)
        sections.append((heading.group(1), heading.start(), end))
    return sections


def recomputed_by_section(prompt: str, previous: str) -> dict:
    # For each section, count the characters that must be processed again.
    # Everything before the first difference with the previous prompt is reused.
    reused = shared_prefix(prompt, previous)
    result = {}
    for name, start, end in split_sections(prompt):
        # Only the part of the section after the reused part counts (and never less than 0).
        result[name] = max(0, end - max(start, reused))
    return result
