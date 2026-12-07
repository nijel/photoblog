from django import forms
from django.conf import settings
from django.core.mail import EmailMessage
from django.utils.translation import gettext_lazy as _
from django_recaptcha.fields import ReCaptchaField
from django_recaptcha.widgets import ReCaptchaV3


class ContactForm(forms.Form):
    subject = forms.CharField(label=_("Subject"), required=True, max_length=100)
    email = forms.EmailField(label=_("Your email"), required=True)
    message = forms.CharField(
        label=_("Message"),
        required=True,
        max_length=2000,
        widget=forms.Textarea,
    )
    captcha = ReCaptchaField(widget=ReCaptchaV3(action="contact"))

    def send_email(self):
        EmailMessage(
            subject=self.cleaned_data["subject"],
            body=self.cleaned_data["message"],
            to=[settings.CONTACT_EMAIL],
            reply_to=[self.cleaned_data["email"]],
        ).send()
