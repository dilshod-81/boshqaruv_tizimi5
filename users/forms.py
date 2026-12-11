from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import UserCreationForm
from django.db import transaction

from .models import Teacher

User = get_user_model()


class TeacherRegisterForm(UserCreationForm):
    """Saytning o'zida ustoz sifatida ro'yxatdan o'tish: User + Teacher birga yaratiladi.
    Yangi foydalanuvchiga is_staff / is_superuser berilmaydi."""
    full_name = forms.CharField(label="F.I.SH.", max_length=200)
    phone = forms.CharField(label="Telefon", max_length=20, required=False)

    class Meta(UserCreationForm.Meta):
        model = User
        fields = ("username",)
        labels = {"username": "Login"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["password1"].label = "Parol"
        self.fields["password2"].label = "Parolni takrorlang"
        self.fields["username"].help_text = ""
        self.error_messages["password_mismatch"] = "Ikkala parol bir xil emas."
        self.fields["full_name"].widget.attrs.update(autocomplete="name", autofocus=True)
        self.fields["phone"].widget.attrs.update(autocomplete="tel", placeholder="+998 ...")
        self.fields["username"].widget.attrs.update(autocomplete="username")
        self.fields["password1"].widget.attrs.update(autocomplete="new-password")
        self.fields["password2"].widget.attrs.update(autocomplete="new-password")
        self.order_fields(["full_name", "phone", "username", "password1", "password2"])

    def clean_full_name(self):
        name = " ".join(self.cleaned_data["full_name"].split())
        if len(name) < 3:
            raise forms.ValidationError("F.I.SH. ni to'liq kiriting.")
        return name

    def clean_phone(self):
        return self.cleaned_data.get("phone", "").strip()

    @transaction.atomic
    def save(self, commit=True):
        user = super().save(commit=True)
        Teacher.objects.create(
            user=user,
            full_name=self.cleaned_data["full_name"],
            phone=self.cleaned_data["phone"],
        )
        return user
