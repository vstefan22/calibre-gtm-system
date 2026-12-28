"""Geometry in output pixels. All positioning is based on visible ink bounds."""

import unicodedata
from functools import lru_cache
from pathlib import Path

from fontTools.ttLib import TTFont, TTLibError
from PIL import ImageFont

FONTS = Path(__file__).parent / "fonts"
WIDTH = 1336
BODY = WIDTH - 192 - 80


class InputError(ValueError):
    pass


def path(bold):
    return FONTS / ("Inter-Bold.ttf" if bold else "Inter-Regular.ttf")


@lru_cache
def coverage():
    try:
        with TTFont(path(False)) as regular, TTFont(path(True)) as bold:
            return regular.getBestCmap().keys() & bold.getBestCmap().keys()
    except (OSError, TTLibError) as exc:
        raise OSError("The bundled Inter fonts are unavailable.") from exc


def clean(value):
    value = unicodedata.normalize("NFC", value.replace("\r\n", "\n").replace("\r", "\n"))
    value = "\n".join(" ".join(line.split()) for line in value.split("\n")).strip()
    if not value or len(value) > 3000:
        raise InputError("Enter between 1 and 3,000 characters.")
    invalid = sorted(
        {
            c
            for c in value
            if c != "\n" and (ord(c) not in coverage() or not (" " <= c <= "~" or c in "‘’“”–—…•£€©®™±×÷"))
        }
    )
    if invalid:
        raise InputError("Replace unsupported characters: " + ", ".join(invalid[:8]))
    return value


def font(size, bold=False):
    return ImageFont.truetype(path(bold), size, layout_engine=ImageFont.Layout.BASIC)


def header(value, bold):
    value = clean(value)
    if "\n" not in value:
        for size in range(72, 47, -2) if bold else range(58, 39, -2):
            face = font(size, bold)
            left, _, right, _ = face.getbbox(value)
            if right - left <= WIDTH - 228:
                return face
    raise InputError("Shorten the display name or handle to fit one line.")


def wrap(text, face, limit):
    def fits(line):
        if len(line) > 120:
            return False
        left, _, right, _ = face.getbbox(line)
        return right - left <= WIDTH

    lines = []
    for paragraph in text.split("\n"):
        start = len(lines)
        line = ""
        for word in paragraph.split():
            if not fits(word):
                return None
            candidate = (line + " " + word).strip()
            if fits(candidate):
                line = candidate
            else:
                lines.append(line)
                line = word
                if len(lines) >= limit:
                    return None
        if len(lines) > start and line and " " not in line:
            lead, _, last = lines[-1].rpartition(" ")
            if lead and fits(last + " " + line) and face.getlength(lead) >= face.getlength(line):
                lines[-1], line = lead, last + " " + line
        lines.append(line)
        if len(lines) > limit:
            return None
    return lines


def layout(text):
    for size in range(148, 75, -2):
        face = font(size)
        step = round(size * 1.15)
        lines = wrap(text, face, BODY // step + 1)
        if not lines:
            continue
        boxes = [face.getbbox(line, anchor="ls") for line in lines]
        height = (len(lines) - 1) * step + boxes[-1][3] - boxes[0][1]
        if height <= BODY and all(a[3] < step + b[1] for a, b in zip(boxes, boxes[1:])):
            return (
                face,
                height,
                [(line, -box[0], i * step - boxes[0][1]) for i, (line, box) in enumerate(zip(lines, boxes))],
            )
    raise InputError("Shorten the quote, remove extra breaks or split long words to fit the card.")
