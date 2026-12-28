"""Anonymous material for the offline editorial preview."""

import struct
import zlib

from django.core.files.base import ContentFile

from .models import Material, Voice, VoiceVersion
from .providers import ANECDOTE
from .services import default_voice


def handoff_png():
    def chunk(name, data):
        body = name + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))

    width, height = 640, 320
    pixels = []
    for y in range(height):
        row = bytearray([0])
        for x in range(width):
            in_block = 97 < y < 223 and any(low < x < low + 130 for low in (65, 255, 445))
            in_connector = 156 < y < 164 and 195 <= x <= 445
            tone = (32, 78, 121) if in_block else (42, 88, 65) if in_connector else (233, 240, 247)
            row.extend(tone)
        pixels.append(row)
    header = struct.pack(">2I5B", width, height, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(b"".join(pixels))) + chunk(b"IEND", b"")


def seed_material(owner):
    from gtm.styles import install
    install(owner, "linkedin")
    voice = default_voice(owner)
    current = voice.versions.order_by("-number").first()
    if current.number == 1 and not current.samples:
        VoiceVersion.objects.create(
            voice=voice, number=2,
            samples=["Write the decision down. Keep the point specific. Show the next practical step."],
            preferences=current.preferences,
        )
    alternate, created = Voice.objects.get_or_create(owner=owner, label="Alternate preview voice")
    if created:
        VoiceVersion.objects.create(
            voice=alternate, number=1, reference_url="https://www.linkedin.com/in/calibre-fixture-reference",
            samples=["Short advice. One point at a time. Leave the conclusion where it belongs."],
            preferences=["Keep the post concise."],
        )
    for kind, title, excerpt, confirmed in (
        ("note", "Synthetic founder notebook note", ANECDOTE, True),
        ("case", "Synthetic handoff example", "The experiment uses three anonymous stations: intake, review, and delivery.", False),
        ("public", "Synthetic public research excerpt", "The sandbox uses a 14-day measurement window for new experiments.", False),
    ):
        Material.objects.get_or_create(owner=owner, title=title, defaults={
            "kind": kind, "excerpt": excerpt, "provenance": "Anonymous fixture commissioned for the offline preview",
            "permitted": True, "author_confirmed": confirmed,
        })
    asset, created = Material.objects.get_or_create(owner=owner, title="Synthetic handoff map", defaults={
        "kind": "asset", "provenance": "Synthetic workflow diagram drawn for this fixture", "permitted": True,
    })
    if created:
        asset.file.save("handoff-map.png", ContentFile(handoff_png()))
    return voice, alternate
