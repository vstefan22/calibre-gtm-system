from io import BytesIO

from PIL import Image, ImageDraw, ImageOps

from .layout import InputError, clean, font, header, layout

TEMPLATE = "classic_dark"
VERSION = 1


def png(image):
    buffer = BytesIO()
    image.info.clear()
    image.save(buffer, "PNG", compress_level=6)
    return buffer.getvalue()


def avatar_png(upload):
    if upload.size > 5 * 1024**2:
        raise InputError("Upload a JPEG or PNG up to 5 MB.")
    try:
        with Image.open(upload, formats=("PNG", "JPEG")) as image:
            if image.width * image.height > 16_000_000 or getattr(image, "is_animated", False):
                raise InputError("Choose a still picture up to 16 megapixels.")
            image = ImageOps.exif_transpose(image).convert("RGBA")
            return png(ImageOps.fit(image, (512, 512), Image.Resampling.LANCZOS))
    except InputError:
        raise
    except (Image.DecompressionBombError, OSError, SyntaxError, ValueError) as exc:
        raise InputError("Choose a valid JPEG or PNG picture.") from exc


def render(name, handle, quote, avatar=None):
    name, handle = clean(name), clean(handle)
    face, height, lines = layout(clean(quote))
    image = Image.new("RGB", (1600, 1600), "black")
    draw = ImageDraw.Draw(image)
    top = (1600 - height - 272) // 2
    tile = Image.new("RGB", (192, 192), "#29323A")
    if avatar:
        with Image.open(BytesIO(avatar)) as picture:
            picture = picture.convert("RGBA").resize(tile.size, Image.Resampling.LANCZOS)
            tile.paste(picture, mask=picture.getchannel("A"))
    else:
        parts = name.split()
        initials = (parts[0][0] + (parts[-1][0] if len(parts) > 1 else "")).upper()
        ImageDraw.Draw(tile).text((96, 94), initials, "#E2E8ED", font(78, True), anchor="mm")
    mask = Image.new("L", (768, 768))
    ImageDraw.Draw(mask).ellipse((0, 0, 767, 767), fill=255)
    image.paste(tile, (132, top), mask.resize(tile.size, Image.Resampling.LANCZOS))
    for value, bold, offset, color in ((name, True, 56, "white"), (handle, False, 138, "#929BA5")):
        label = header(value, bold)
        x, y, _, bottom = label.getbbox(value)
        draw.text((360 - x, top + offset - (bottom + y) // 2), value, color, label)
    for line, x, y in lines:
        draw.text((132 + x, top + 272 + y), line, "white", face, anchor="ls")
    return png(image)
