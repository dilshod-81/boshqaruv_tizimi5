import json
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from users.models import Teacher

from .models import Attendance, Guruh, Student

User = get_user_model()


def _desc(val, offset=0.0):
    """128-o'lchamli test deskriptori yaratadi."""
    v = [0.0] * 128
    v[0] = val
    v[1] = offset
    return v


LIVE_LIVENESS = {
    "frames": 6,
    "ear_delta": 0.095,
    "mar_delta": 0.02,
    "yaw_delta": 0.03,
    "pitch_delta": 0.02,
    "non_rigid": 0.025,
    "blink": True,
    "static_photo": False,
    "screen_detected": False,
}


class VideoCheckinTests(TestCase):
    def setUp(self):
        from django.core.cache import cache
        cache.clear()
        u1 = User.objects.create_user("ustoz1", password="Kuchli-Parol-2026")
        self.t1 = Teacher.objects.create(user=u1, full_name="Ustoz Bir", face=_desc(5.0))
        u2 = User.objects.create_user("ustoz2", password="Kuchli-Parol-2026")
        self.t2 = Teacher.objects.create(user=u2, full_name="Ustoz Ikki")

        self.g1 = Guruh.objects.create(name="AT-101", teacher=self.t1)
        self.g2 = Guruh.objects.create(name="AT-102", teacher=self.t2)

        self.s1 = Student.objects.create(full_name="Aliyev Vali", group=self.g1, face=_desc(0.0))
        self.s2 = Student.objects.create(full_name="Karimov Ali", group=self.g1, face=_desc(1.0))
        self.s3 = Student.objects.create(full_name="Nodirov Bobur", group=self.g2, face=_desc(2.0))

    def _post_json(self, url, payload):
        return self.client.post(
            url,
            data=json.dumps(payload),
            content_type="application/json",
        )

    def test_batch_checkin_marks_multiple_live_students(self):
        r = self._post_json(
            reverse("checkin"),
            {
                "items": [
                    {"track_id": 1, "descriptor": _desc(0.02), "liveness": LIVE_LIVENESS},
                    {"track_id": 2, "descriptor": _desc(1.01), "liveness": LIVE_LIVENESS},
                    {"track_id": 3, "descriptor": _desc(1.99), "liveness": LIVE_LIVENESS},
                ]
            },
        )
        self.assertEqual(r.status_code, 200)
        data = r.json()
        self.assertTrue(data["ok"])
        self.assertEqual(len(data["results"]), 3)
        self.assertTrue(all(item["ok"] for item in data["results"]))
        self.assertEqual(Attendance.objects.count(), 3)

    def test_static_photo_spoof_is_rejected(self):
        r = self._post_json(
            reverse("checkin"),
            {
                "items": [
                    {
                        "track_id": 1,
                        "descriptor": _desc(0.01),
                        "liveness": {
                            "frames": 6,
                            "ear_delta": 0.004,
                            "mar_delta": 0.003,
                            "yaw_delta": 0.005,
                            "pitch_delta": 0.004,
                            "non_rigid": 0.001,
                            "blink": False,
                            "static_photo": False,
                        },
                    }
                ]
            },
        )
        data = r.json()
        self.assertTrue(data["ok"])
        self.assertFalse(data["results"][0]["ok"])
        self.assertTrue(data["results"][0]["spoof"])
        self.assertEqual(Attendance.objects.count(), 0)

    def test_missing_liveness_is_rejected(self):
        r = self._post_json(reverse("checkin"), {"descriptor": _desc(0.0)})
        data = r.json()
        self.assertFalse(data["ok"])
        self.assertTrue(data["spoof"])
        self.assertEqual(Attendance.objects.count(), 0)

    def test_strict_mode_requires_blink_or_strong_motion(self):
        weak_liveness = {
            "frames": 6,
            "ear_delta": 0.04,
            "mar_delta": 0.03,
            "non_rigid": 0.015,
            "blink": False,
            "mouth_action": False,
            "static_photo": False,
            "screen_detected": False,
        }
        r = self._post_json(
            reverse("checkin"),
            {
                "strict": True,
                "items": [{"track_id": 1, "descriptor": _desc(0.0), "liveness": weak_liveness}],
            },
        )
        data = r.json()
        self.assertFalse(data["results"][0]["ok"])
        self.assertTrue(data["results"][0]["spoof"])
        self.assertEqual(Attendance.objects.count(), 0)

    def test_zoomed_phone_jitter_and_screen_frame_are_rejected(self):
        # Telefon/rasmni yaqinlashtirishdan kelgan kichik shovqin (ko'z yumishsiz) rad etiladi
        jitter = {
            "frames": 6,
            "ear_delta": 0.042,
            "mar_delta": 0.035,
            "yaw_delta": 0.04,
            "pitch_delta": 0.03,
            "non_rigid": 0.020,
            "blink": False,
            "static_photo": False,
            "screen_detected": False,
        }
        r1 = self._post_json(reverse("checkin"), {"descriptor": _desc(0.0), "liveness": jitter})
        self.assertFalse(r1.json()["ok"])
        self.assertTrue(r1.json()["spoof"])

        # Telefon ekrani ramkasi aniqlansa, hatto blink bo'lsa ham rad etiladi
        screen_spoof = dict(LIVE_LIVENESS, screen_detected=True)
        r2 = self._post_json(reverse("checkin"), {"descriptor": _desc(0.0), "liveness": screen_spoof})
        self.assertFalse(r2.json()["ok"])
        self.assertTrue(r2.json()["spoof"])
        self.assertEqual(Attendance.objects.count(), 0)

    def test_teacher_only_ignores_students_and_logs_in_teacher(self):
        r1 = self._post_json(
            reverse("checkin"),
            {"descriptor": _desc(0.0), "liveness": LIVE_LIVENESS, "teacher_only": True},
        )
        self.assertFalse(r1.json()["ok"])
        self.assertEqual(Attendance.objects.count(), 0)

        r2 = self._post_json(
            reverse("checkin"),
            {"descriptor": _desc(5.01), "liveness": LIVE_LIVENESS, "teacher_only": True},
        )
        d2 = r2.json()
        self.assertTrue(d2["ok"])
        self.assertTrue(d2["teacher"])
        self.assertIn("_auth_user_id", self.client.session)

    def test_video_attendance_page_and_teacher_scope(self):
        url = reverse("video_attendance_process")
        r_anon = self._post_json(
            url,
            {"source": "video_file", "items": [{"track_id": 1, "descriptor": _desc(0.0), "liveness": {"frames": 3}}]},
        )
        self.assertEqual(r_anon.status_code, 302)

        self.client.login(username="ustoz1", password="Kuchli-Parol-2026")
        r = self._post_json(
            url,
            {
                "source": "video_file",
                "items": [
                    {"track_id": 1, "descriptor": _desc(0.0), "liveness": {"frames": 3}},
                    {"track_id": 2, "descriptor": _desc(1.0), "liveness": {"frames": 3}},
                    {"track_id": 3, "descriptor": _desc(2.0), "liveness": {"frames": 3}},  # ustoz2 o'quvchisi!
                ],
            },
        )
        self.assertEqual(r.status_code, 200)
        data = r.json()
        self.assertTrue(data["ok"])
        self.assertEqual(data["summary"]["marked_new"], 2)
        self.assertEqual(data["summary"]["unknown"], 1)
        self.assertTrue(Attendance.objects.filter(student=self.s1).exists())
        self.assertTrue(Attendance.objects.filter(student=self.s2).exists())
        self.assertFalse(Attendance.objects.filter(student=self.s3).exists())

    def test_teacher_cannot_claim_other_teachers_unassigned_student(self):
        unassigned = Student.objects.create(
            full_name="Begona Talaba", group=None, created_by=self.t1
        )
        self.client.login(username="ustoz2", password="Kuchli-Parol-2026")
        r_groups = self.client.get(reverse("groups"))
        self.assertNotIn(unassigned, r_groups.context["free_students"])

        r_assign = self.client.post(
            reverse("student_assign"),
            {"student_id": unassigned.pk, "group_id": self.g2.pk},
        )
        self.assertEqual(r_assign.status_code, 302)
        unassigned.refresh_from_db()
        self.assertIsNone(unassigned.group)

    def test_face_checkin_rate_limit(self):
        from django.core.cache import cache
        cache.clear()
        url = reverse("checkin")
        for _ in range(120):
            self._post_json(url, {"descriptor": _desc(0.0), "liveness": LIVE_LIVENESS})
        r = self._post_json(url, {"descriptor": _desc(0.0), "liveness": LIVE_LIVENESS})
        self.assertEqual(r.status_code, 429)

    def test_security_headers_present(self):
        r = self.client.get(reverse("kiosk"))
        self.assertEqual(r.status_code, 200)
        csp = r.headers.get("Content-Security-Policy", "")
        self.assertIn("default-src 'self'", csp)
        self.assertNotIn("'unsafe-inline'", csp)
        self.assertIn("frame-ancestors 'none'", csp)
        self.assertEqual(r.headers.get("X-Frame-Options"), "DENY")
        self.assertEqual(r.headers.get("X-Content-Type-Options"), "nosniff")
        self.assertEqual(r.headers.get("Referrer-Policy"), "same-origin")
        self.assertEqual(r.headers.get("Cross-Origin-Resource-Policy"), "same-origin")
        self.assertIn("camera=(self)", r.headers.get("Permissions-Policy", ""))
