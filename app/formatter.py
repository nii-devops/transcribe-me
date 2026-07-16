"""Speaker-name formatting and Word (.docx) export.

Whisper does not perform speaker diarization, but people frequently introduce
themselves ("my name is Sarah", "I'm David"). We detect those self-introductions
and, from that point on, prefix each sentence with the speaker's name in **bold**
-- both in the on-screen transcript and in the exported Word document.
"""
import re

from docx import Document
from docx.shared import Pt, RGBColor

# A name is one or two capitalised words (Whisper capitalises proper nouns).
# The trigger phrase is matched case-insensitively via a scoped (?i:...) flag,
# but the name capture stays case-sensitive so it must be a proper noun.
_NAME = r"([A-Z][a-z]+(?:\s+[A-Z][a-z]+)?)"

# Self-introduction patterns. Order matters (most specific first).
_INTRO_PATTERNS = [
    re.compile(r"(?i:\bmy name is)\s+" + _NAME),
    re.compile(r"(?i:\bmy name's)\s+" + _NAME),
    re.compile(r"(?i:\bthis is)\s+" + _NAME + r"\s+(?i:here|speaking)"),
    re.compile(r"(?i:\bi'm)\s+" + _NAME),
    re.compile(r"(?i:\bi am)\s+" + _NAME),
    re.compile(r"(?i:\byou can call me)\s+" + _NAME),
    re.compile(r"(?i:\bcall me)\s+" + _NAME),
]

# Words that look like names but are not, to reduce false positives after
# "I'm ..." / "I am ..." (e.g. "I'm Sorry", "I am American").
_NOT_NAMES = {
    "Sorry", "Fine", "Good", "Great", "Happy", "Sad", "Sure", "Okay", "Ok",
    "American", "British", "Here", "Ready", "Done", "Right", "Afraid", "Glad",
    "Not", "Just", "Still", "Also", "Really", "Very", "So", "Going", "Trying",
}


def detect_name(sentence):
    """Return an introduced name found in the sentence, or None."""
    for pattern in _INTRO_PATTERNS:
        match = pattern.search(sentence)
        if match:
            name = match.group(1).strip()
            first = name.split()[0]
            if first not in _NOT_NAMES:
                return name
    return None


def _split_sentences(text):
    """Split text into sentences, keeping terminal punctuation."""
    parts = re.split(r"(?<=[.!?])\s+", text.strip())
    return [p.strip() for p in parts if p.strip()]


def build_speaker_lines(text):
    """Turn raw transcript text into speaker-attributed lines.

    Returns a list of {"speaker": str|None, "text": str}. Once someone
    introduces themselves, subsequent sentences carry that name until another
    person introduces themselves.
    """
    lines = []
    current = None
    for sentence in _split_sentences(text):
        name = detect_name(sentence)
        if name:
            current = name
        lines.append({"speaker": current, "text": sentence})
    return lines


def to_plain_text(lines):
    """Render speaker lines as plain text (name prefixes included)."""
    out = []
    for line in lines:
        if line["speaker"]:
            out.append(f"{line['speaker']}: {line['text']}")
        else:
            out.append(line["text"])
    return "\n".join(out)


def write_docx(lines, path, title="Transcript", meta=None):
    """Write speaker lines to a formatted Word document.

    The speaker's name precedes each sentence in bold.
    """
    doc = Document()

    doc.add_heading(title, level=0)

    if meta:
        p = doc.add_paragraph()
        run = p.add_run(meta)
        run.italic = True
        run.font.size = Pt(9)
        run.font.color.rgb = RGBColor(0x80, 0x80, 0x80)

    doc.add_paragraph()  # spacer

    for line in lines:
        para = doc.add_paragraph()
        para.paragraph_format.space_after = Pt(6)
        if line["speaker"]:
            name_run = para.add_run(f"{line['speaker']}: ")
            name_run.bold = True
        para.add_run(line["text"])

    doc.save(path)
    return path
