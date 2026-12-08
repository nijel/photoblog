from functools import partial

from django.db import models, transaction
from django.dispatch import receiver
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from .fields import MarkdownField
from .images import delete_image_files, rendition_url


class Category(models.Model):
    name = models.CharField(verbose_name=_("Name"), max_length=100)
    slug = models.SlugField(
        verbose_name=_("URL slug"),
        db_index=True,
    )

    class Meta:
        verbose_name = _("Category")
        verbose_name_plural = _("Categories")

    def __str__(self):
        return self.name

    def get_absolute_url(self):
        return reverse("archive", kwargs={"slug": self.slug})


class Entry(models.Model):
    title = models.CharField(verbose_name=_("Title"), max_length=100)
    slug = models.SlugField(
        verbose_name=_("URL slug"),
        db_index=True,
        unique_for_date="date",
    )
    category = models.ForeignKey(
        Category,
        verbose_name=_("Category"),
        on_delete=models.deletion.CASCADE,
    )
    date = models.DateTimeField(
        verbose_name=_("Date"),
        default=timezone.now,
        db_index=True,
    )
    summary = models.CharField(
        verbose_name=_("Summary"),
        max_length=300,
    )
    body = MarkdownField(verbose_name=_("Text"))
    image = models.ImageField(
        "Image",
        upload_to="posts/%Y/%m/%d/",
        width_field="width",
        height_field="height",
    )
    height = models.PositiveIntegerField(
        "Image Height",
        editable=False,
        blank=True,
        null=True,
    )
    width = models.PositiveIntegerField(
        "Image Width",
        editable=False,
        blank=True,
        null=True,
    )

    class Meta:
        verbose_name = _("Post")
        verbose_name_plural = _("Posts")
        ordering = ("-date",)

    def __str__(self):
        return self.title

    def get_absolute_url(self):
        return reverse(
            "detail",
            kwargs={
                "slug": self.slug,
                "year": self.date.year,
                "month": self.date.month,
                "day": self.date.day,
            },
        )

    @property
    def body_rendered(self):
        return self._meta.get_field("body").render(self.body)

    @property
    def listing_image_url(self):
        return rendition_url(self.image)

    @property
    def share_image_url(self):
        return rendition_url(self.image, share=True)

    def get_related(self):
        return self.category.entry_set.exclude(pk=self.pk)[:4]


@receiver(models.signals.post_delete, sender=Entry)
def delete_post_images(sender, instance, using, **kwargs):
    image = instance.image
    if image:
        transaction.on_commit(
            partial(delete_image_files, image.storage, image.name), using=using
        )
