from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login, logout
from django.contrib.auth.views import LoginView
from django.shortcuts import redirect
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST
from django.views.generic import FormView

from .forms import TeacherRegisterForm
from .utils import is_teacher


def _home_url(user):
    """Kirgandan keyin foydalanuvchi qayerga tushadi."""
    if is_teacher(user):
        return f"{reverse('profile')}?date={timezone.localdate():%Y-%m-%d}"
    if user.is_staff:
        return reverse("present_list")
    return reverse("kiosk")


class TeacherLoginView(LoginView):
    """Ustoz/admin uchun parol bilan kirish (admin sahifasiga o'tmaydi)."""
    template_name = "users/login.html"
    redirect_authenticated_user = True

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["registration_open"] = getattr(settings, "TEACHER_REGISTRATION_OPEN", True)
        return context

    def get_success_url(self):
        return self.get_redirect_url() or _home_url(self.request.user)


@require_POST
def logout_view(request):
    """Chiqish (faqat POST/CSRF): sessiyani tugatib kioskka qaytaradi."""
    logout(request)
    return redirect("kiosk")


class RegisterView(FormView):
    """Ustoz saytning o'zida ro'yxatdan o'tadi va darhol profiliga kiradi."""
    template_name = "users/register.html"
    form_class = TeacherRegisterForm

    def dispatch(self, request, *args, **kwargs):
        if not getattr(settings, "TEACHER_REGISTRATION_OPEN", True):
            messages.error(request, "Hozircha ro'yxatdan o'tish yopiq. Administrator bilan bog'laning.")
            return redirect("login")
        if request.user.is_authenticated:
            return redirect(_home_url(request.user))
        return super().dispatch(request, *args, **kwargs)

    def form_valid(self, form):
        user = form.save()
        login(self.request, user, backend="django.contrib.auth.backends.ModelBackend")
        messages.success(self.request, "Ro'yxatdan o'tdingiz. Xush kelibsiz!")
        return redirect(_home_url(user))
