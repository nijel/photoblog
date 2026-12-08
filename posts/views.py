from urllib.parse import quote, urlencode

from django.conf import settings
from django.http import HttpResponseRedirect
from django.shortcuts import get_object_or_404
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from django.views.generic.dates import ArchiveIndexView, DateDetailView
from django.views.generic.edit import FormView

from .forms import ContactForm, new_contact_challenge
from .models import Category, Entry

ON_EACH_SIDE = 3
ON_ENDS = 2
DOT = "."


def get_page_range(page_obj):
    paginator = page_obj.paginator
    page_num = page_obj.number - 1
    num_pages = paginator.num_pages

    # If there are 10 or fewer pages, display links to every page.
    # Otherwise, do some fancy
    if num_pages <= 10:
        page_range = range(num_pages)
    else:
        # Insert "smart" pagination links, so that there are always ON_ENDS
        # links at either end of the list of pages, and there are always
        # ON_EACH_SIDE links at either end of the "current page" link.
        page_range = []
        if page_num > (ON_EACH_SIDE + ON_ENDS):
            page_range += [
                *range(ON_ENDS),
                DOT,
                *range(page_num - ON_EACH_SIDE, page_num + 1),
            ]
        else:
            page_range.extend(range(page_num + 1))
        if page_num < (num_pages - ON_EACH_SIDE - ON_ENDS - 1):
            page_range += [
                *range(page_num + 1, page_num + ON_EACH_SIDE + 1),
                DOT,
                *range(num_pages - ON_ENDS, num_pages),
            ]
        else:
            page_range.extend(range(page_num + 1, num_pages))
    return [page + 1 if isinstance(page, int) else page for page in page_range]


class ArchiveView(ArchiveIndexView):
    model = Entry
    date_field = "date"
    paginate_by = 20
    allow_empty = True

    def get_queryset(self):
        return super().get_queryset().prefetch_related("category")

    def get_context_data(self, **kwargs):
        result = super().get_context_data(**kwargs)
        result["page_range"] = get_page_range(result["page_obj"])
        return result


class CategoryView(ArchiveView):
    template_name = "posts/entry_category.html"
    allow_empty = False

    def get(self, request, slug, **kwargs):
        self.kwargs["category"] = get_object_or_404(Category, slug=slug)
        return super().get(request, kwargs)

    def get_queryset(self):
        return super().get_queryset().filter(category=self.kwargs["category"])

    def get_context_data(self, **kwargs):
        result = super().get_context_data(**kwargs)
        result["category"] = self.kwargs["category"]
        return result


class EntryDetailView(DateDetailView):
    model = Entry
    date_field = "date"
    month_format = "%m"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        entry = self.object
        photo = str(entry.image.filters.watermark.thumbnail["800x800"])
        post_url = self.request.build_absolute_uri(entry.get_absolute_url())
        image_url = self.request.build_absolute_uri(photo)
        pinterest = urlencode(
            {"url": post_url, "media": image_url, "description": entry.title}
        )
        facebook = urlencode({"u": post_url})
        whatsapp = urlencode({"text": f"{entry.title}\n{post_url}"}, quote_via=quote)
        context.update(
            photo=photo,
            post_url=post_url,
            image_url=image_url,
            share_urls={
                "pinterest": f"https://www.pinterest.com/pin/create/button/?{pinterest}",
                "facebook": f"https://www.facebook.com/sharer.php?{facebook}",
                "whatsapp": f"https://wa.me/?{whatsapp}",
            },
        )
        return context


@method_decorator(never_cache, name="dispatch")
class ContactView(FormView):
    template_name = "contact.html"
    form_class = ContactForm
    success_url = "/kontakt/"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["challenge"] = new_contact_challenge()
        context["contact_email"] = settings.CONTACT_EMAIL
        return context

    def post(self, request, *args, **kwargs):
        if request.POST.get("website"):
            return HttpResponseRedirect(self.get_success_url())
        return super().post(request, *args, **kwargs)

    def form_valid(self, form):
        form.send_email()
        return super().form_valid(form)
