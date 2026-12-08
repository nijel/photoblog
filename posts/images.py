import os
from hashlib import md5
from pathlib import Path, PurePosixPath
from tempfile import mkstemp

from django.conf import settings
from PIL import Image, ImageDraw, ImageFont, ImageOps

LISTING_SIZE = 400
SHARE_SIZE = 800
IMAGE_QUALITY = 70
WATERMARK_FONT = Path(__file__).resolve().parent.parent / "font" / "conthrax-sb.ttf"


def image_name_parts(name):
    path = PurePosixPath(name)
    stem, dot, extension = path.name.rpartition(".")
    if not dot:
        stem, extension = path.name, "jpg"
    return path.parent, stem, extension


def legacy_watermark_name(name):
    parent, stem, extension = image_name_parts(name)
    return str(parent / "__filtered__" / f"{stem}__watermark__.{extension}").replace(
        " ", ""
    )


def rendition_name(name, *, share):
    if share:
        name = legacy_watermark_name(name)
        key = f"thumbnail-{SHARE_SIZE}x{SHARE_SIZE}"
    else:
        # Keep the old center point in the filename key for published URLs.
        key = f"crop-c0-5__0-5-{LISTING_SIZE}x{LISTING_SIZE}"
    parent, stem, extension = image_name_parts(name)
    if extension.lower() in {"jpg", "jpeg", "webp"}:
        key = f"{key}-{IMAGE_QUALITY}"
    digest = md5(key.encode(), usedforsecurity=False).hexdigest()
    return str(
        PurePosixPath("__sized__") / parent / f"{stem}-{digest}.{extension}"
    ).replace(" ", "")


def center_crop(image):
    width, height = image.size
    side = min(width, height)
    left = width // 2 - side // 2
    top = height // 2 - side // 2
    cropped = image.crop((left, top, left + side, top + side))
    return cropped.resize((LISTING_SIZE, LISTING_SIZE), Image.Resampling.LANCZOS)


def add_watermark(image):
    overlay = Image.new("RGBA", image.size)
    font_size = max(1, int(image.height * 0.1))
    font = ImageFont.truetype(WATERMARK_FONT, font_size)
    ImageDraw.Draw(overlay).text(
        (10 + font_size * 0.2, image.height - 10 - font_size - font_size * 0.2),
        settings.WATERMARK_TEXT,
        font=font,
        fill=(255, 255, 255, 70),
    )
    return Image.alpha_composite(image.convert("RGBA"), overlay).convert("RGB")


def render_rendition(image, output, *, share):
    with (
        image.storage.open(image.name, "rb") as original,
        Image.open(original) as source,
    ):
        image_format = source.format
        ImageOps.exif_transpose(source, in_place=True)
        working_image = source
        options = {"icc_profile": source.info.get("icc_profile")}
        if image_format in {"JPEG", "WEBP"}:
            options["quality"] = IMAGE_QUALITY
        if image_format == "JPEG":
            options["progressive"] = False
            if source.mode != "RGB":
                working_image = source.convert("RGB")
        if share:
            rendition = add_watermark(working_image)
            rendition.thumbnail((SHARE_SIZE, SHARE_SIZE), Image.Resampling.LANCZOS)
        else:
            rendition = center_crop(working_image)
        rendition.save(output, format=image_format, **options)


def rendition_url(image, *, share=False):
    if not image:
        return ""
    storage = image.storage
    name = rendition_name(image.name, share=share)
    destination = Path(storage.path(name))
    if not destination.is_file():
        destination.parent.mkdir(parents=True, exist_ok=True)
        descriptor, temporary_name = mkstemp(
            dir=destination.parent, prefix=".rendition-"
        )
        temporary_path = Path(temporary_name)
        try:
            with os.fdopen(descriptor, "wb") as output:
                render_rendition(image, output, share=share)
                if settings.FILE_UPLOAD_PERMISSIONS is not None:
                    os.fchmod(output.fileno(), settings.FILE_UPLOAD_PERMISSIONS)
            # Concurrent renders can only publish a complete file at this path.
            temporary_path.replace(destination)
        finally:
            temporary_path.unlink(missing_ok=True)
        # Deletion can finish while another request is still rendering the image.
        if not storage.exists(image.name):
            storage.delete(name)
            raise FileNotFoundError(image.name)
    return storage.url(name)


def delete_image_files(storage, name):
    storage.delete(name)
    storage.delete(rendition_name(name, share=False))
    storage.delete(rendition_name(name, share=True))
    storage.delete(legacy_watermark_name(name))
