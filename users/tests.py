from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from .models import Teacher

User = get_user_model()

VALID = {
    "full_name": "Aliyev Vali Karimovich",
    "phone": "+998901234567",
    "username": "vali",
    "password1": "Kuchli-Parol-2026",
    "password2": "Kuchli-Parol-2026",
}


class RegisterTests(TestCase):
    def test_page_opens(self):
        self.assertEqual(self.client.get(reverse("register")).status_code, 200)

    def test_register_creates_user_and_teacher_and_logs_in(self):
        r = self.client.post(reverse("register"), VALID)
        self.assertEqual(r.status_code, 302)
        self.assertIn("/profile/", r["Location"])
        user = User.objects.get(username="vali")
        self.assertFalse(user.is_staff)
        self.assertFalse(user.is_superuser)
        t = user.teacher_profile
        self.assertEqual(t.full_name, "Aliyev Vali Karimovich")
        self.assertTrue(t.is_active)
        # avtomatik kirgan: profil sahifasi ochiladi
        self.assertEqual(self.client.get(reverse("profile")).status_code, 200)

    def test_duplicate_username_rejected(self):
        User.objects.create_user("vali", password="x12345678!")
        r = self.client.post(reverse("register"), VALID)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(Teacher.objects.count(), 0)

    def test_password_mismatch_rejected(self):
        r = self.client.post(reverse("register"), {**VALID, "password2": "boshqa"})
        self.assertEqual(r.status_code, 200)
        self.assertFalse(User.objects.filter(username="vali").exists())

    def test_weak_password_rejected(self):
        r = self.client.post(reverse("register"), {**VALID, "password1": "12345678", "password2": "12345678"})
        self.assertEqual(r.status_code, 200)
        self.assertFalse(User.objects.filter(username="vali").exists())

    def test_no_orphan_user_without_teacher(self):
        self.client.post(reverse("register"), VALID)
        self.assertEqual(User.objects.count(), Teacher.objects.count())

    @override_settings(TEACHER_REGISTRATION_OPEN=False)
    def test_closed_registration(self):
        r = self.client.post(reverse("register"), VALID)
        self.assertRedirects(r, reverse("login"), fetch_redirect_response=False)
        self.assertFalse(User.objects.filter(username="vali").exists())

    def test_logged_in_user_redirected_away(self):
        self.client.post(reverse("register"), VALID)
        r = self.client.get(reverse("register"))
        self.assertEqual(r.status_code, 302)


class LoginTests(TestCase):
    def setUp(self):
        u = User.objects.create_user("ustoz", password="Kuchli-Parol-2026")
        Teacher.objects.create(user=u, full_name="Ustoz Ustozov")

    def test_login_page_has_register_link(self):
        self.assertContains(self.client.get(reverse("login")), reverse("register"))

    def test_teacher_login_goes_to_profile(self):
        r = self.client.post(reverse("login"), {"username": "ustoz", "password": "Kuchli-Parol-2026"})
        self.assertEqual(r.status_code, 302)
        self.assertIn("/profile/", r["Location"])

    def test_wrong_password(self):
        r = self.client.post(reverse("login"), {"username": "ustoz", "password": "xato"})
        self.assertEqual(r.status_code, 200)

    def test_logout_requires_post_and_goes_to_kiosk(self):
        self.client.login(username="ustoz", password="Kuchli-Parol-2026")
        self.assertEqual(self.client.get(reverse("logout")).status_code, 405)
        self.assertRedirects(self.client.post(reverse("logout")), reverse("kiosk"))

    def test_kiosk_and_navbar_render_for_anonymous(self):
        r = self.client.get(reverse("kiosk"))
        self.assertEqual(r.status_code, 200)
