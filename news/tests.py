import json
from datetime import time, timedelta
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from users.models import Teacher

from .attendance_service import record_camera_sighting
from .models import (
    Attendance, CameraSighting, DarsJadvali, Guruh, Semestr, Student, WrongRoomSighting,
)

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

    @override_settings(FACE_RATE_LIMIT=15)
    def test_face_checkin_rate_limit(self):
        from django.core.cache import cache
        cache.clear()
        url = reverse("checkin")
        for _ in range(15):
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

    def test_student_marked_only_once_per_lesson(self):
        url = reverse("checkin")
        payload = {"descriptor": _desc(0.0), "liveness": LIVE_LIVENESS}
        r1 = self._post_json(url, payload).json()
        r2 = self._post_json(url, payload).json()
        self.assertTrue(r1["ok"])
        self.assertFalse(r1["already"])
        self.assertTrue(r2["ok"])
        self.assertTrue(r2["already"])
        self.assertGreater(r1["lesson_end_ts"], 0)
        self.assertEqual(Attendance.objects.filter(student=self.s1).count(), 1)

    def test_groupless_student_is_not_marked_or_shown_in_absent_list(self):
        free = Student.objects.create(full_name="Guruhsiz Talaba", group=None, face=_desc(8.0))
        r_face = self._post_json(
            reverse("checkin"), {"descriptor": _desc(8.0), "liveness": LIVE_LIVENESS}
        ).json()
        self.assertFalse(r_face["ok"])
        r_pin = self._post_json(reverse("checkin"), {"pin": free.pin}).json()
        self.assertFalse(r_pin["ok"])
        self.assertEqual(Attendance.objects.filter(student=free).count(), 0)

        User.objects.create_user("staff", password="Kuchli-Parol-2026", is_staff=True)
        self.client.login(username="staff", password="Kuchli-Parol-2026")
        r_abs = self.client.get(reverse("absent_list"))
        self.assertNotIn(free, r_abs.context["absent"])

    def test_wrong_room_detection_marks_absent_and_logs_seen_room(self):
        now = timezone.localtime()
        day = now.date()
        start_t = (now - timedelta(minutes=5)).time().replace(microsecond=0)
        end_t = (now + timedelta(minutes=45)).time().replace(microsecond=0)
        if end_t <= start_t:
            start_t = time(0, 1)
            end_t = time(23, 59)

        sem = Semestr.objects.create(
            name="2026-2027",
            start_date=day - timedelta(days=10),
            end_date=day + timedelta(days=60),
            is_active=True,
        )
        DarsJadvali.objects.create(
            semester=sem,
            group=self.g1,
            teacher=self.t1,
            weekday=day.weekday(),
            start_time=start_t,
            end_time=end_t,
            subject="Web",
            room="G-6",
        )

        # Talaba G-7 xonadagi kameraga tushsa: davomat yozilmaydi, G-7 da aniqlandi deb qayd etiladi
        r_wrong = self._post_json(
            reverse("checkin"),
            {"descriptor": _desc(0.0), "liveness": LIVE_LIVENESS, "camera_room": "G-7"},
        ).json()
        self.assertFalse(r_wrong["ok"])
        self.assertTrue(r_wrong["wrong_room"])
        self.assertEqual(r_wrong["expected_room"], "G-6")
        self.assertEqual(r_wrong["seen_room"], "G-7")
        self.assertEqual(Attendance.objects.filter(student=self.s1).count(), 0)
        self.assertEqual(WrongRoomSighting.objects.filter(student=self.s1, seen_room="G-7").count(), 1)

        # O'tmaganlar va Tablo sahifalarida ko'rinishini tekshirish
        self.client.login(username="ustoz1", password="Kuchli-Parol-2026")
        r_abs = self.client.get(f"{reverse('absent_list')}?date={day:%Y-%m-%d}&group={self.g1.pk}")
        self.assertContains(r_abs, "G-7 xonada aniqlandi")
        r_board = self.client.get(f"{reverse('board')}?date={day:%Y-%m-%d}")
        self.assertContains(r_board, "Boshqa xonada aniqlanganlar")
        self.assertContains(r_board, "G-7")

        # Keyin o'z xonasiga (G-6) kirsa: davomat yoziladi va wrong_room o'chiriladi
        r_ok = self._post_json(
            reverse("checkin"),
            {"descriptor": _desc(0.0), "liveness": LIVE_LIVENESS, "camera_room": "g-6"},
        ).json()
        self.assertTrue(r_ok["ok"])
        self.assertEqual(Attendance.objects.filter(student=self.s1).count(), 1)
        self.assertEqual(WrongRoomSighting.objects.filter(student=self.s1).count(), 0)

    def test_adaptive_face_update_85_15(self):
        url = reverse("checkin")
        # Juda aniq tanish (masofa 0.20 <= 0.42, ikkinchidan farqi 0.80 >= 0.12)
        r1 = self._post_json(url, {"descriptor": _desc(0.20), "liveness": LIVE_LIVENESS}).json()
        self.assertTrue(r1["ok"])
        self.assertFalse(r1["already"])
        self.s1.refresh_from_db()
        # 0.85 * 0.0 + 0.15 * 0.20 = 0.03
        self.assertAlmostEqual(self.s1.face[0], 0.03, places=5)
        self.assertEqual(self.s1.face_adapt_count, 1)
        self.assertIsNotNone(self.s1.face_updated_at)

        # Shu darsda ikkinchi marta o'tganda (already=True) yuz qayta o'zgarmasligi kerak
        r2 = self._post_json(url, {"descriptor": _desc(0.20), "liveness": LIVE_LIVENESS}).json()
        self.assertTrue(r2["already"])
        self.s1.refresh_from_db()
        self.assertAlmostEqual(self.s1.face[0], 0.03, places=5)
        self.assertEqual(self.s1.face_adapt_count, 1)

        # Guruhlar sahifasida yangilanish soni ko'rinishini tekshirish
        self.client.login(username="ustoz1", password="Kuchli-Parol-2026")
        r_grp = self.client.get(reverse("groups"))
        self.assertContains(r_grp, "avtomatik yangilangan: 1 marta")

    def test_low_confidence_match_does_not_adapt_face(self):
        url = reverse("checkin")
        # Masofa 0.45 > 0.42 (lekin < 0.59 va farq 0.10 >= 0.05): davomat o'tadi, lekin bazadagi yuz o'zgarmaydi
        r = self._post_json(url, {"descriptor": _desc(1.45), "liveness": LIVE_LIVENESS}).json()
        self.assertTrue(r["ok"])
        self.s2.refresh_from_db()
        self.assertAlmostEqual(self.s2.face[0], 1.0, places=5)
        self.assertEqual(self.s2.face_adapt_count, 0)
        self.assertIsNone(self.s2.face_updated_at)

    def test_camera_sighting_dedup_and_different_cameras(self):
        t0 = timezone.now()
        s_a = record_camera_sighting(self.s1, camera_name="Kamera 1", camera_room="Foyer", now=t0)
        s_b = record_camera_sighting(
            self.s1, camera_name="kamera 1", camera_room="foyer", now=t0 + timedelta(seconds=20)
        )
        self.assertEqual(s_a.pk, s_b.pk)
        self.assertEqual(CameraSighting.objects.filter(student=self.s1).count(), 1)

        record_camera_sighting(
            self.s1, camera_name="Kamera 2", camera_room="G-7", now=t0 + timedelta(seconds=25)
        )
        self.assertEqual(CameraSighting.objects.filter(student=self.s1).count(), 2)

    def test_sight_only_records_location_without_attendance_or_face_adapt(self):
        url = reverse("checkin")
        # 0.52 >= 0.48 -> sight_only uchun yetarlicha aniq emas
        r_weak = self._post_json(url, {
            "camera_name": "Kamera 2",
            "camera_room": "G-7",
            "items": [{"track_id": 1, "descriptor": _desc(0.52), "sight_only": True}],
        }).json()
        self.assertTrue(r_weak["ok"])
        self.assertFalse(r_weak["results"][0]["ok"])
        self.assertEqual(CameraSighting.objects.filter(student=self.s1).count(), 0)

        # Aniq moslik (0.20 < 0.48) -> joylashuv yoziladi, lekin davomat va face moslashuv yozilmaydi
        r_ok = self._post_json(url, {
            "camera_name": "Kamera 2",
            "camera_room": "G-7",
            "items": [{"track_id": 2, "descriptor": _desc(0.20), "sight_only": True}],
        }).json()
        item_res = r_ok["results"][0]
        self.assertTrue(item_res["ok"])
        self.assertTrue(item_res["sight_only"])
        self.assertEqual(item_res["room"], "G-7")
        self.assertEqual(Attendance.objects.filter(student=self.s1).count(), 0)
        self.s1.refresh_from_db()
        self.assertEqual(self.s1.face_adapt_count, 0)
        self.assertEqual(
            CameraSighting.objects.filter(student=self.s1, camera_name="Kamera 2", room="G-7").count(),
            1,
        )

    def test_locate_view_search_filter_and_teacher_scoping(self):
        # self.s3 boshqa ustoz (self.t2) guruhida -> ustoz1 ko'rmasligi kerak
        t0 = timezone.now()
        record_camera_sighting(self.s1, camera_name="Kamera 1", camera_room="Foyer", now=t0 - timedelta(minutes=5))
        record_camera_sighting(self.s1, camera_name="Kamera 2", camera_room="G-7", now=t0)
        record_camera_sighting(self.s3, camera_name="Kamera 3", camera_room="G-9", now=t0)

        self.client.login(username="ustoz1", password="Kuchli-Parol-2026")
        resp = self.client.get(f"{reverse('locate')}?q={self.s1.full_name}")
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "Kamera 2")
        self.assertContains(resp, "G-7")
        self.assertContains(resp, "Foyer")  # talabaning kunlik harakat tarixida chiqadi
        self.assertNotContains(resp, self.s3.full_name)

        resp_room = self.client.get(f"{reverse('locate')}?room=Foyer")
        self.assertContains(resp_room, self.s1.full_name)
        self.assertContains(resp_room, "Kamera 1")

    def test_groupless_duplicate_face_does_not_block_grouped_student(self):
        # Guruhsiz (arxiv/test) talaba yuzi guruhdagi talabanikiga juda yaqin bo'lsa ham xalaqit bermasligi kerak
        Student.objects.create(full_name="Guruhsiz Nusxa", group=None, face=_desc(0.01))
        r = self._post_json(
            reverse("checkin"),
            {
                "descriptor": _desc(0.02),
                "liveness": LIVE_LIVENESS,
                "camera_name": "Kamera 1",
                "camera_room": "G-5",
            },
        ).json()
        self.assertTrue(r["ok"])
        self.assertEqual(r["student_id"], self.s1.pk)
        self.assertEqual(CameraSighting.objects.filter(student=self.s1, room="G-5").count(), 1)
