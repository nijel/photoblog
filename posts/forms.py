import re
from hashlib import sha256
from secrets import token_urlsafe

from django import forms
from django.conf import settings
from django.core import signing
from django.core.cache import cache
from django.core.mail import EmailMessage
from django.utils.translation import gettext_lazy as _

CONTACT_CHALLENGE_SALT = "photoblog.contact"
CONTACT_CHALLENGE_MAX_AGE = 3600


def new_contact_challenge():
    return signing.TimestampSigner(salt=CONTACT_CHALLENGE_SALT).sign(token_urlsafe(16))


class ContactForm(forms.Form):
    subject = forms.CharField(label=_("Subject"), required=True, max_length=100)
    email = forms.EmailField(label=_("Your email"), required=True)
    message = forms.CharField(
        label=_("Message"),
        required=True,
        max_length=2000,
        widget=forms.Textarea,
    )

    def clean(self):
        cleaned_data = super().clean()
        if self.errors:
            return cleaned_data

        challenge = self.data.get("challenge", "")
        proof = self.data.get("proof", "")
        try:
            signing.TimestampSigner(salt=CONTACT_CHALLENGE_SALT).unsign(
                challenge, max_age=CONTACT_CHALLENGE_MAX_AGE
            )
        except signing.BadSignature as error:
            raise forms.ValidationError(
                _("The form verification expired. Please submit the form again."),
                code="invalid_challenge",
            ) from error

        if (
            not re.fullmatch(r"[0-9a-f]{8}", proof)
            or not sha256(f"{challenge}:{proof}".encode()).digest().startswith(b"\0\0")
            or not cache.add(
                f"contact-proof:{challenge}",
                value=True,
                timeout=CONTACT_CHALLENGE_MAX_AGE,
            )
        ):
            raise forms.ValidationError(
                _("The form could not be verified. Please submit it again."),
                code="invalid_proof",
            )
        return cleaned_data

    def send_email(self):
        EmailMessage(
            subject=self.cleaned_data["subject"],
            body=self.cleaned_data["message"],
            to=[settings.CONTACT_EMAIL],
            reply_to=[self.cleaned_data["email"]],
        ).send()
