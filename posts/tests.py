import re
import time
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from html import unescape
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from django.core import mail
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.paginator import Paginator
from django.db import transaction
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from django.utils.html import escape
from PIL import Image, ImageDraw

from .forms import CONTACT_CHALLENGE_MAX_AGE
from .models import Category, Entry
from .views import get_page_range


class EntryTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.category = Category.objects.create(name="Crafts", slug="crafts")
        cls.other_category = Category.objects.create(name="Photos", slug="photos")

    def setUp(self):
        media = self.enterContext(TemporaryDirectory())
        self.enterContext(override_settings(MEDIA_ROOT=media, OG_POST=999))
        self.addCleanup(cache.clear)

    def create_entry(self, slug, *, category=None, date=None, photo=None):
        if photo is None:
            photo = self.upload_photo(
                f"{slug}.jpg", Image.new("RGB", (640, 480), "navy")
            )
        return Entry.objects.create(
            title=slug.title(),
            slug=slug,
            category=category or self.category,
            date=date or datetime(2024, 6, 15, 12, tzinfo=UTC),
            summary="Summary",
            body="**Content**",
            image=photo,
        )

    def upload_photo(self, name, image, **options):
        with BytesIO() as data:
            image.save(
                data, format=Image.registered_extensions()[Path(name).suffix], **options
            )
            return SimpleUploadedFile(name, data.getvalue())

    def test_empty_archive(self):
        self.assertNotContains(self.client.get(reverse("index")), 'property="og:image"')

    def test_archive_uses_configured_image_or_first_post(self):
        entry = self.create_entry("first")
        newer = self.create_entry("newer", date=entry.date + timedelta(days=1))
        fallback = self.client.get(reverse("index"))
        self.assertEqual(list(fallback.context["object_list"]), [newer, entry])
        self.assertContains(
            fallback,
            newer.share_image_url,
        )

        with override_settings(OG_POST=entry.pk):
            selected = self.client.get(reverse("index"))
        self.assertContains(
            selected,
            entry.share_image_url,
        )
        self.assertNotContains(
            selected,
            newer.share_image_url,
        )

    def test_category_filters_posts(self):
        entry = self.create_entry("craft")
        self.create_entry("photo", category=self.other_category)
        response = self.client.get(self.category.get_absolute_url())
        self.assertEqual(list(response.context["object_list"]), [entry])
        self.assertEqual(
            self.client.get(reverse("archive", args=["missing"])).status_code,
            404,
        )

    def test_archive_second_page(self):
        first = self.create_entry("oldest")
        for days in range(1, 21):
            self.create_entry(f"post-{days}", date=first.date + timedelta(days=days))
        response = self.client.get(reverse("index"), {"page": 2})
        self.assertEqual(list(response.context["object_list"]), [first])
        self.assertEqual(response.context["page_range"], [1, 2])
        self.assertContains(response, 'aria-current="page"')
        category_page = self.client.get(reverse("archive", args=["crafts", 2]))
        self.assertContains(category_page, 'href="/typ/crafts/?page=1"')

    def test_detail_and_related_posts(self):
        entry = self.create_entry("main")
        related = [
            self.create_entry(f"related-{i}", date=entry.date - timedelta(days=i))
            for i in range(1, 6)
        ]
        other = self.create_entry("other", category=self.other_category)
        response = self.client.get(entry.get_absolute_url())
        self.assertContains(response, "<strong>Content</strong>", html=True)
        self.assertEqual(list(entry.get_related()), related[:4])
        self.assertContains(response, related[0].get_absolute_url())
        self.assertNotContains(response, other.get_absolute_url())
        wrong_day = reverse("detail", args=[2024, 6, 16, entry.slug])
        self.assertEqual(self.client.get(wrong_day).status_code, 404)

    def test_detail_renders_updated_markdown_source(self):
        entry = self.create_entry("markdown")
        body = "Updated *Markdown* with <small>inline HTML</small>."
        Entry.objects.filter(pk=entry.pk).update(body=body)
        entry.refresh_from_db()

        self.assertEqual(entry.body, body)
        response = self.client.get(entry.get_absolute_url())
        self.assertContains(
            response,
            "<p>Updated <em>Markdown</em> with <small>inline HTML</small>.</p>",
            html=True,
        )
        self.assertNotContains(response, "<strong>Content</strong>", html=True)

    def test_share_links_and_previews_use_the_post_permalink(self):
        entry = self.create_entry("sharing")
        entry.title = 'Háčkování & "šití"?'
        entry.save(update_fields=["title"])

        origin = "https://bypetula.cz"
        permalink = origin + entry.get_absolute_url()
        image_url = f"{origin}{entry.share_image_url}"
        response = self.client.get(
            entry.get_absolute_url(),
            {"utm_source": "example"},
            secure=True,
            headers={"host": "bypetula.cz"},
        )
        links = [
            urlsplit(unescape(href))
            for href in re.findall(r'href="([^"]+)"', response.text)
        ]
        social_links = {
            host: (url.path, parse_qs(url.query))
            for url in links
            if (host := url.hostname)
            in {"www.pinterest.com", "www.facebook.com", "wa.me"}
        }
        self.assertEqual(
            social_links,
            {
                "www.pinterest.com": (
                    "/pin/create/button/",
                    {
                        "url": [permalink],
                        "media": [image_url],
                        "description": [entry.title],
                    },
                ),
                "www.facebook.com": ("/sharer.php", {"u": [permalink]}),
                "wa.me": ("/", {"text": [f"{entry.title}\n{permalink}"]}),
            },
        )
        self.assertContains(response, f'<link rel="canonical" href="{permalink}">')
        self.assertContains(response, f'<meta property="og:url" content="{permalink}">')
        self.assertContains(
            response, f'<meta property="og:image" content="{image_url}">'
        )
        self.assertContains(
            response, f'<meta property="og:title" content="{escape(entry.title)}">'
        )
        self.assertContains(response, f'value="{permalink}" readonly')
        self.assertContains(response, f'<noscript><a href="{permalink}">')

    def test_sitemaps_exclude_future_posts(self):
        entry = self.create_entry("published")
        future = self.create_entry("future", date=timezone.now() + timedelta(days=2))
        archive = self.client.get(reverse("index"))
        self.assertEqual(list(archive.context["object_list"]), [entry])
        self.assertEqual(self.client.get(future.get_absolute_url()).status_code, 404)
        self.assertContains(self.client.get("/sitemap.xml"), "/sitemap-prispevky.xml")
        sitemap = self.client.get("/sitemap-prispevky.xml")
        self.assertContains(sitemap, entry.get_absolute_url())
        self.assertNotContains(sitemap, future.get_absolute_url())
        self.assertContains(
            self.client.get("/sitemap-typy.xml"),
            self.category.get_absolute_url(),
        )

    def test_image_renditions_and_cleanup(self):
        entry = self.create_entry("photo")
        image = entry.image
        self.assertEqual((entry.width, entry.height), (640, 480))
        original = Path(image.path)
        intermediate = original.parent / "__filtered__" / "photo__watermark__.jpg"
        intermediate.parent.mkdir()
        intermediate.write_bytes(b"old intermediate")
        unrelated = intermediate.with_name("other__watermark__.jpg")
        unrelated.touch()
        share_url = entry.share_image_url
        crop_url = entry.listing_image_url
        media_root = Path(image.storage.location)
        self.assertIn(
            "/photo__watermark__-2a034e7fe9c80b0dd8d5b4a5328d9728.jpg", share_url
        )
        self.assertIn("/photo-1c7054354dffb383568943e0e6e78ee8.jpg", crop_url)
        self.assertContains(self.client.get(reverse("index")), crop_url)
        with Image.open(media_root / share_url.removeprefix("/media/")) as share:
            self.assertEqual(share.size, (640, 480))
        files = [
            file
            for file in media_root.rglob("*")
            if file.is_file() and file != unrelated
        ]
        self.assertEqual(len(files), 4)
        with (
            self.captureOnCommitCallbacks(execute=True) as rolled_back,
            self.assertRaisesMessage(ValueError, "roll back"),
            transaction.atomic(),
        ):
            Entry.objects.filter(pk=entry.pk).delete()
            raise ValueError("roll back")
        self.assertEqual(rolled_back, [])
        self.assertTrue(all(file.exists() for file in files))
        with self.captureOnCommitCallbacks(execute=True) as callbacks:
            entry.delete()
            self.assertTrue(all(file.exists() for file in files))
        self.assertEqual(len(callbacks), 1)
        for file in files:
            self.assertFalse(file.exists(), file)
        self.assertTrue(unrelated.exists())

    def test_listing_crop_is_centered_and_uses_existing_file(self):
        source = Image.new("RGB", (800, 400), "red")
        ImageDraw.Draw(source).rectangle((200, 0, 599, 399), fill="blue")
        entry = self.create_entry("crop", photo=self.upload_photo("crop.png", source))
        media_root = Path(entry.image.storage.location)
        destination = (
            media_root
            / "__sized__"
            / Path(entry.image.name).parent
            / "crop-b10b4fb68a07d0eceba21ab6941530a2.png"
        )
        destination.parent.mkdir(parents=True)
        Image.new("RGB", (400, 400), "green").save(destination)
        expected_url = f"/media/{destination.relative_to(media_root).as_posix()}"
        self.assertEqual(entry.listing_image_url, expected_url)
        with Image.open(destination) as existing:
            self.assertEqual(existing.getpixel((0, 0)), (0, 128, 0))
        destination.unlink()
        self.assertEqual(entry.listing_image_url, expected_url)
        with Image.open(destination) as crop:
            self.assertEqual(crop.size, (400, 400))
            self.assertEqual(crop.getcolors(), [(160000, (0, 0, 255))])

    def test_share_image_fits_bounds_and_has_watermark(self):
        photo = self.upload_photo("watermark.png", Image.new("RGB", (640, 1280)))
        entry = self.create_entry("watermark", photo=photo)
        media_root = Path(entry.image.storage.location)
        with Image.open(
            media_root / entry.share_image_url.removeprefix("/media/")
        ) as share:
            self.assertEqual(share.size, (400, 800))
            self.assertIsNone(share.crop((0, 0, 400, 500)).getbbox())
            self.assertTrue(share.crop((0, 500, 400, 800)).getbbox())
        self.assertFalse((Path(entry.image.path).parent / "__filtered__").exists())

    def test_share_image_applies_exif_orientation(self):
        source = Image.new("RGB", (640, 480))
        exif = source.getexif()
        exif[274] = 6
        entry = self.create_entry(
            "rotation", photo=self.upload_photo("rotate.jpg", source, exif=exif)
        )
        media_root = Path(entry.image.storage.location)
        with Image.open(
            media_root / entry.share_image_url.removeprefix("/media/")
        ) as share:
            self.assertEqual(share.size, (480, 640))

    def test_failed_render_leaves_no_partial_file(self):
        entry = self.create_entry("retry")
        media_root = Path(entry.image.storage.location)

        def fail_render(image, output, *, share):
            output.write(b"partial image")
            raise OSError("render failed")

        with (
            patch("posts.images.render_rendition", side_effect=fail_render),
            self.assertRaisesMessage(OSError, "render failed"),
        ):
            _ = entry.listing_image_url
        self.assertFalse(
            any(file.is_file() for file in (media_root / "__sized__").rglob("*"))
        )
        self.assertTrue(
            (media_root / entry.listing_image_url.removeprefix("/media/")).is_file()
        )


class PaginationTests(TestCase):
    def test_short_and_elided_ranges(self):
        self.assertEqual(
            get_page_range(Paginator(range(10), 1).page(1)),
            list(range(1, 11)),
        )
        paginator = Paginator(range(30), 1)
        self.assertEqual(get_page_range(paginator.page(1)), [1, 2, 3, 4, ".", 29, 30])
        self.assertEqual(
            get_page_range(paginator.page(15)),
            [1, 2, ".", 12, 13, 14, 15, 16, 17, 18, ".", 29, 30],
        )
        self.assertEqual(
            get_page_range(paginator.page(30)),
            [1, 2, ".", 27, 28, 29, 30],
        )


@override_settings(
    CONTACT_EMAIL="owner@example.com",
    DEFAULT_FROM_EMAIL="blog@example.com",
)
class ContactTests(TestCase):
    data = {
        "subject": "Hello",
        "email": "visitor@example.com",
        "message": "A message",
    }

    def test_contact_renders_with_no_posts(self):
        response = self.client.get(reverse("contact"))
        self.assertContains(response, 'name="subject"')
        self.assertContains(response, 'name="website"')
        self.assertContains(response, 'name="proof"')
        self.assertContains(response, response.context["challenge"])
        self.assertIn("no-store", response.headers["Cache-Control"])

    def test_honeypot_submission_is_discarded(self):
        response = self.client.post(
            reverse("contact"), {**self.data, "website": "https://spam.example"}
        )
        self.assertRedirects(response, reverse("contact"))
        self.assertEqual(len(mail.outbox), 0)

    def test_contact_renders_field_error_and_keeps_entered_values(self):
        response = self.client.post(
            reverse("contact"), {**self.data, "email": "invalid"}
        )
        self.assertContains(response, 'aria-invalid="true"')
        self.assertContains(response, 'id="id_email_error"')
        self.assertContains(response, 'value="Hello"')
        self.assertContains(response, 'value="invalid"')

    def test_missing_and_forged_challenges_are_rejected(self):
        for challenge in ("", "forged"):
            with self.subTest(challenge=challenge):
                response = self.client.post(
                    reverse("contact"), {**self.data, "challenge": challenge}
                )
                self.assertTrue(
                    response.context["form"].has_error("__all__", "invalid_challenge")
                )
                self.assertNotEqual(response.context["challenge"], challenge)
                self.assertContains(response, 'class="errorlist nonfield"')
        self.assertEqual(len(mail.outbox), 0)

    def test_expired_challenge_is_rejected(self):
        with patch(
            "django.core.signing.time.time",
            return_value=time.time() - CONTACT_CHALLENGE_MAX_AGE - 1,
        ):
            challenge = self.client.get(reverse("contact")).context["challenge"]
        response = self.client.post(
            reverse("contact"), {**self.data, "challenge": challenge}
        )
        self.assertTrue(
            response.context["form"].has_error("__all__", "invalid_challenge")
        )
        self.assertEqual(len(mail.outbox), 0)

    def test_missing_and_incorrect_proofs_are_rejected(self):
        challenge = self.client.get(reverse("contact")).context["challenge"]
        incorrect_proof = next(
            proof
            for proof in ("00000000", "00000001", "00000002")
            if not sha256(f"{challenge}:{proof}".encode()).digest().startswith(b"\0\0")
        )
        for proof in ("", "g0000000", incorrect_proof):
            with self.subTest(proof=proof):
                response = self.client.post(
                    reverse("contact"),
                    {**self.data, "challenge": challenge, "proof": proof},
                )
                self.assertTrue(
                    response.context["form"].has_error("__all__", "invalid_proof")
                )
                self.assertNotEqual(response.context["challenge"], challenge)
        self.assertEqual(len(mail.outbox), 0)

    def test_successful_submission_sends_mail_once(self):
        challenge = self.client.get(reverse("contact")).context["challenge"]
        for nonce in range(2**32):
            proof = f"{nonce:08x}"
            if sha256(f"{challenge}:{proof}".encode()).digest().startswith(b"\0\0"):
                break
        data = {**self.data, "challenge": challenge, "proof": proof}
        response = self.client.post(reverse("contact"), data)
        self.assertRedirects(response, reverse("contact"))

        replay = self.client.post(reverse("contact"), data)
        self.assertTrue(replay.context["form"].has_error("__all__", "invalid_proof"))
        (message,) = mail.outbox
        self.assertEqual(message.subject, self.data["subject"])
        self.assertEqual(message.body, self.data["message"])
        self.assertEqual(message.from_email, "blog@example.com")
        self.assertEqual(message.reply_to, [self.data["email"]])
        self.assertEqual(message.to, ["owner@example.com"])
