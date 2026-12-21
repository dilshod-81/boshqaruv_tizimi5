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
    StudentPresence,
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

    def test_non_strict_checkin_marks_immediately_without_blink(self):
        r = self._post_json(
            reverse("checkin"),
            {
                "items": [
                    {
                        "track_id": 1,
                        "descriptor": _desc(0.01),
                        "liveness": {
                            "frames": 2,
                            "static_photo": False,
                            "screen_detected": False,
                            "strict": False,
                        },
                    }
                ]
            },
        )
        self.assertEqual(r.status_code, 200)
        data = r.json()
        self.assertTrue(data["ok"])
        self.assertTrue(data["results"][0]["ok"])
        self.assertEqual(Attendance.objects.count(), 1)

    def test_non_strict_video_camera_marks_immediately_without_blink(self):
        self.client.login(username="ustoz1", password="Kuchli-Parol-2026")
        r = self._post_json(
            reverse("video_attendance_process"),
            {
                "source": "camera",
                "strict": False,
                "items": [
                    {
                        "track_id": 1,
                        "descriptor": _desc(0.01),
                        "liveness": {
                            "frames": 2,
                            "static_photo": False,
                            "screen_detected": False,
                            "strict": False,
                        },
                    }
                ],
            },
        )
        self.assertEqual(r.status_code, 200)
        data = r.json()
        self.assertTrue(data["ok"])
        self.assertEqual(data["summary"]["marked_new"], 1)
        self.assertEqual(Attendance.objects.count(), 1)

    def test_static_photo_spoof_is_rejected(self):
        r = self._post_json(
            reverse("checkin"),
            {
                "strict": True,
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
                ],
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
        # Qattiq rejimda telefon/rasmni yaqinlashtirishdan kelgan shovqin (ko'z yumishsiz) rad etiladi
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
        r1 = self._post_json(
            reverse("checkin"),
            {"strict": True, "descriptor": _desc(0.0), "liveness": jitter},
        )
        self.assertFalse(r1.json()["ok"])
        self.assertTrue(r1.json()["spoof"])

        # Telefon ekrani ramkasi aniqlansa, hatto oddiy rejimda ham rad etiladi
        screen_spoof = dict(LIVE_LIVENESS, screen_detected=True)
        r2 = self._post_json(reverse("checkin"), {"descriptor": _desc(0.0), "liveness": screen_spoof})
        self.assertFalse(r2.json()["ok"])
        self.assertTrue(r2.json()["spoof"])
        self.assertEqual(Attendance.objects.count(), 0)

    def test_teacher_only_requires_strict_liveness_and_logs_in_teacher(self):
        r_no_blink = self._post_json(
            reverse("checkin"),
            {
                "descriptor": _desc(5.01),
                "liveness": {"frames": 2, "static_photo": False, "screen_detected": False},
                "teacher_only": True,
            },
        )
        self.assertFalse(r_no_blink.json()["ok"])
        self.assertTrue(r_no_blink.json()["spoof"])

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

    def test_video_batch_does_not_copy_student_result_to_distinct_face(self):
        self.client.login(username="ustoz1", password="Kuchli-Parol-2026")
        r = self._post_json(
            reverse("video_attendance_process"),
            {
                "source": "camera",
                "camera_name": "Kamera 1",
                "camera_room": "G-5",
                "items": [
                    {"track_id": 1, "descriptor": _desc(0.0), "liveness": LIVE_LIVENESS},
                    {"track_id": 2, "descriptor": _desc(0.36), "liveness": LIVE_LIVENESS},
                ],
            },
        ).json()

        self.assertTrue(r["ok"])
        self.assertTrue(r["results"][0]["ok"])
        self.assertFalse(r["results"][1]["ok"])
        self.assertEqual(r["results"][1]["error"], "Tanilmadi")
        self.assertEqual(r["summary"]["unknown"], 1)

    def test_long_distance_hint_relaxes_student_match_threshold(self):
        url = reverse("checkin")
        descriptor = _desc(0.0, 0.65)

        normal = self._post_json(
            url,
            {
                "items": [{
                    "track_id": 1,
                    "descriptor": descriptor,
                    "liveness": LIVE_LIVENESS,
                }],
            },
        ).json()
        self.assertFalse(normal["results"][0]["ok"])

        distant = self._post_json(
            url,
            {
                "items": [{
                    "track_id": 2,
                    "descriptor": descriptor,
                    "liveness": LIVE_LIVENESS,
                    "distance_hint": True,
                }],
            },
        ).json()
        self.assertTrue(distant["results"][0]["ok"])
        self.assertEqual(distant["results"][0]["student_id"], self.s1.pk)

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

        r_locate = self.client.get(f"{reverse('locate')}?date={day:%Y-%m-%d}&q={self.s1.full_name}")
        self.assertContains(r_locate, "Boshqa xonada")
        self.assertContains(r_locate, "G-7")

        # Keyin o'z xonasiga (G-6) kirsa: davomat yoziladi va wrong_room o'chiriladi
        r_ok = self._post_json(
            reverse("checkin"),
            {"descriptor": _desc(0.0), "liveness": LIVE_LIVENESS, "camera_room": "g-6"},
        ).json()
        self.assertTrue(r_ok["ok"])
        self.assertEqual(Attendance.objects.filter(student=self.s1).count(), 1)
        self.assertEqual(WrongRoomSighting.objects.filter(student=self.s1).count(), 0)

        # Kamera xona kiritilmasa, darsning kutilgan xonasini kamera ko'rinishiga yozamiz
        r_empty_room = self._post_json(
            reverse("checkin"),
            {"descriptor": _desc(1.0), "liveness": LIVE_LIVENESS},
        ).json()
        self.assertTrue(r_empty_room["ok"])
        self.assertEqual(
            CameraSighting.objects.filter(student=self.s2).latest("seen_at").room,
            "G-6",
        )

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

    def test_locate_view_uses_saved_wrong_room_after_lesson_ends(self):
        day = timezone.localdate() - timedelta(days=1)
        seen_at = timezone.now() - timedelta(days=1)
        CameraSighting.objects.create(
            student=self.s1,
            date=day,
            camera_name="Kamera 1",
            room="G-7",
            seen_at=seen_at,
        )
        WrongRoomSighting.objects.create(
            student=self.s1,
            date=day,
            expected_room="G-6",
            seen_room="G-7",
            seen_at=seen_at,
        )

        self.client.login(username="ustoz1", password="Kuchli-Parol-2026")
        resp = self.client.get(f"{reverse('locate')}?date={day:%Y-%m-%d}&q={self.s1.full_name}")
        self.assertContains(resp, "Boshqa xonada")
        self.assertContains(resp, "G-7")
        self.assertContains(resp, "darsi: G-6")

    def test_locate_view_falls_back_to_presence_room_for_blank_sighting(self):
        day = timezone.localdate()
        CameraSighting.objects.create(
            student=self.s1,
            date=day,
            camera_name="Kamera 1",
            room="",
            seen_at=timezone.now(),
        )
        StudentPresence.objects.create(
            student=self.s1,
            date=day,
            room="G-5",
            status=StudentPresence.STATUS_IN,
        )

        self.client.login(username="ustoz1", password="Kuchli-Parol-2026")
        resp = self.client.get(f"{reverse('locate')}?date={day:%Y-%m-%d}&q={self.s1.full_name}")
        self.assertContains(resp, "G-5")
        self.assertNotContains(resp, "Ko'rsatilmagan")
        self.assertEqual(resp.context["latest_rows"][0]["display_room"], "G-5")
        self.assertEqual(resp.context["timeline"][0].display_room, "G-5")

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

    def test_multi_sample_matching_recognizes_alternate_pose_and_ignores_self_margin(self):
        # s1 asosiy vektori _desc(0.0), qo'shimcha namuna _desc(0.35, 0.35) (masalan, yon burchak)
        self.s1.face_samples = [_desc(0.35, 0.35), _desc(0.36, 0.35)]
        self.s1.save(update_fields=["face_samples"])

        # _desc(0.38, 0.50) asosiy _desc(0.0) dan 0.628 > 0.59 uzoqda, lekin _desc(0.35, 0.35) ga 0.153 masofada
        # Shuningdek s1 ning ikkinchi yaqin namunasi (_desc(0.36, 0.35)) marginni buzmasligi kerak
        r = self._post_json(
            reverse("checkin"),
            {"descriptor": _desc(0.38, 0.50), "liveness": LIVE_LIVENESS},
        ).json()
        self.assertTrue(r["ok"])
        self.assertEqual(r["student_id"], self.s1.pk)

    def test_save_face_stores_diverse_samples_and_caps_duplicates(self):
        self.client.login(username="ustoz1", password="Kuchli-Parol-2026")
        raw_samples = [
            _desc(0.01),       # baseline (0.0) ga juda yaqin -> tashlab ketiladi
            _desc(0.10),       # >= 0.06 -> saqlanadi
            _desc(0.11),       # 0.10 ga juda yaqin -> tashlab ketiladi
            _desc(0.20, 0.10), # >= 0.06 -> saqlanadi
        ]
        r = self.client.post(
            reverse("save_face", args=[self.s1.pk]),
            {
                "descriptor": json.dumps(_desc(0.0)),
                "descriptors": json.dumps(raw_samples),
            },
        )
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json()["ok"])
        self.s1.refresh_from_db()
        self.assertEqual(len(self.s1.face_samples), 2)

    def test_adaptive_face_appends_diverse_sample_once(self):
        url = reverse("checkin")
        r = self._post_json(url, {"descriptor": _desc(0.20), "liveness": LIVE_LIVENESS}).json()
        self.assertTrue(r["ok"])
        self.s1.refresh_from_db()
        self.assertEqual(len(self.s1.face_samples), 1)
        self.assertAlmostEqual(self.s1.face_samples[0][0], 0.20, places=5)

    def test_face_index_cache_and_signal_invalidation(self):
        from django.core.cache import cache
        from .face_index import get_face_index

        idx1 = get_face_index()
        idx2 = get_face_index()
        self.assertIs(idx1, idx2)

        # Yangi talaba qo'shilganda signal indeksni yangilashi kerak
        s4 = Student.objects.create(full_name="Yangi Talaba", group=self.g1, face=_desc(3.5))
        idx3 = get_face_index()
        self.assertIsNot(idx1, idx3)
        kind, obj, *_ = idx3.match(_desc(3.51))
        self.assertEqual(kind, "student")
        self.assertEqual(obj.pk, s4.pk)

        # cache.clear() dan keyin ham eski xotira keshini qaytarmasligi kerak
        cache.clear()
        idx4 = get_face_index()
        self.assertIsNot(idx3, idx4)

    def test_two_camera_corridor_exit_and_classroom_return(self):
        from .models import StudentMovementEvent, StudentPresence

        day = timezone.localdate()
        sem = Semestr.objects.create(
            name="Two camera test",
            start_date=day - timedelta(days=10),
            end_date=day + timedelta(days=10),
            is_active=True,
        )
        DarsJadvali.objects.create(
            semester=sem,
            group=self.g1,
            teacher=self.t1,
            weekday=day.weekday(),
            start_time=time(0, 0),
            end_time=time(23, 59, 59),
            subject="Web",
            room="G-6",
        )

        url = reverse("checkin")
        # 1. Sinf kamerasida talaba keldi
        r_in = self._post_json(
            url,
            {
                "camera_name": "Kamera 1",
                "camera_room": "G-6",
                "camera_role": "classroom",
                "items": [{"track_id": 1, "descriptor": _desc(0.0), "liveness": LIVE_LIVENESS}],
            },
        ).json()
        self.assertTrue(r_in["ok"])
        self.assertEqual(r_in["room_stats"]["in_room"], 1)
        self.assertEqual(r_in["room_stats"]["out"], 0)
        pres = StudentPresence.objects.get(student=self.s1)
        self.assertEqual(pres.status, StudentPresence.STATUS_IN)

        # 2. Koridor kamerasi (0.52 masofa < 0.55 koridor chegarasi) talabani chiqqanini sezadi
        r_out = self._post_json(
            url,
            {
                "camera_name": "Kamera 2",
                "camera_room": "Koridor",
                "camera_role": "corridor",
                "items": [{"track_id": 2, "descriptor": _desc(0.0, 0.52)}],
            },
        ).json()
        self.assertTrue(r_out["ok"])
        self.assertEqual(r_out["results"][0]["movement"]["event"], "left")
        pres.refresh_from_db()
        self.assertEqual(pres.status, StudentPresence.STATUS_OUT)
        self.assertEqual(pres.exit_count, 1)

        # Koridorda qayta ko'rinsa ikki marta Chiqdi yozmasligi kerak
        r_out2 = self._post_json(
            url,
            {
                "camera_name": "Kamera 2",
                "camera_room": "Koridor",
                "camera_role": "corridor",
                "items": [{"track_id": 3, "descriptor": _desc(0.0, 0.52)}],
            },
        ).json()
        self.assertIsNone(r_out2["results"][0]["movement"]["event"])
        pres.refresh_from_db()
        self.assertEqual(pres.exit_count, 1)

        # 3. 10 soniyadan keyin sinf kamerasiga qaytib kirsa Qaytdi yoziladi
        pres.last_out_at = timezone.now() - timedelta(seconds=10)
        pres.save(update_fields=["last_out_at"])
        r_ret = self._post_json(
            url,
            {
                "camera_name": "Kamera 1",
                "camera_room": "G-6",
                "camera_role": "classroom",
                "items": [{"track_id": 4, "descriptor": _desc(0.01), "sight_only": True}],
            },
        ).json()
        self.assertTrue(r_ret["ok"])
        self.assertEqual(r_ret["results"][0]["movement"]["event"], "returned")
        pres.refresh_from_db()
        self.assertEqual(pres.status, StudentPresence.STATUS_IN)
        self.assertGreaterEqual(pres.away_seconds_total, 10)
        self.assertEqual(
            StudentMovementEvent.objects.filter(student=self.s1).count(),
            3,  # entered, left, returned
        )

    def test_classroom_absence_timeout_fallback_when_corridor_misses(self):
        from .models import StudentMovementEvent, StudentPresence

        day = timezone.localdate()
        now = timezone.localtime()
        sem = Semestr.objects.create(
            name="Timeout test",
            start_date=day - timedelta(days=10),
            end_date=day + timedelta(days=10),
            is_active=True,
        )
        DarsJadvali.objects.create(
            semester=sem,
            group=self.g1,
            teacher=self.t1,
            weekday=day.weekday(),
            start_time=time(0, 0),
            end_time=time(23, 59, 59),
            subject="Web",
            room="G-6",
        )

        r_in = self._post_json(
            reverse("checkin"),
            {
                "camera_name": "Kamera 1",
                "camera_room": "G-6",
                "camera_role": "classroom",
                "descriptor": _desc(0.0),
                "liveness": LIVE_LIVENESS,
            },
        ).json()
        self.assertTrue(r_in["ok"])

        pres = StudentPresence.objects.get(student=self.s1)
        pres.last_in_seen_at = timezone.now() - timedelta(seconds=90)
        pres.save(update_fields=["last_in_seen_at"])

        # Koridor kamerasi tanimasa ham, sinf kamerasi ping qilganda timeout Chiqdi deb belgilaydi
        resp = self.client.get(f"{reverse('kiosk_presence')}?room=G-6&camera_name=Kamera%201&ping=1").json()
        self.assertTrue(resp["ok"])
        self.assertEqual(resp["in_room"], 0)
        self.assertEqual(resp["out"], 1)
        self.assertEqual(len(resp["timeout_events"]), 1)
        self.assertEqual(resp["timeout_events"][0]["source"], "timeout")
        self.assertFalse(resp["schedule_closed"])

        pres.refresh_from_db()
        self.assertEqual(pres.status, StudentPresence.STATUS_OUT)
        self.assertEqual(pres.exit_count, 1)

        # Board va Locate sahifalarida chiqish hodisasi ko'rinishi kerak
        self.client.login(username="ustoz1", password="Kuchli-Parol-2026")
        r_board = self.client.get(reverse("board"))
        self.assertContains(r_board, "Chiqdi")
        r_loc = self.client.get(f"{reverse('locate')}?student={self.s1.pk}")
        self.assertContains(r_loc, "Tashqarida")
        self.assertEqual(StudentMovementEvent.objects.filter(student=self.s1, event="left").count(), 1)

    def test_classroom_absence_timeout_is_not_created_outside_schedule(self):
        from .models import StudentMovementEvent, StudentPresence

        day = timezone.localdate()
        sem = Semestr.objects.create(
            name="Outside schedule test",
            start_date=day - timedelta(days=10),
            end_date=day + timedelta(days=10),
            is_active=True,
        )
        DarsJadvali.objects.create(
            semester=sem,
            group=self.g1,
            teacher=self.t1,
            weekday=(day.weekday() + 1) % 7,
            start_time=time(0, 0),
            end_time=time(23, 59, 59),
            subject="Web",
            room="G-6",
        )

        now = timezone.now()
        presence = StudentPresence.objects.create(
            student=self.s1,
            date=timezone.localdate(),
            room="G-6",
            status=StudentPresence.STATUS_IN,
            last_in_seen_at=now - timedelta(seconds=90),
        )

        checkin = self._post_json(
            reverse("checkin"),
            {
                "descriptor": _desc(0.0),
                "liveness": LIVE_LIVENESS,
                "camera_room": "G-6",
            },
        ).json()
        self.assertFalse(checkin["ok"])
        self.assertTrue(checkin["schedule_closed"])

        resp = self.client.get(
            f"{reverse('kiosk_presence')}?room=G-6&camera_name=Kamera%201&ping=1"
        ).json()
        self.assertTrue(resp["ok"])
        self.assertEqual(resp["timeout_events"], [])
        self.assertEqual(resp["recent_events"], [])
        self.assertTrue(resp["schedule_closed"])

        presence.refresh_from_db()
        self.assertEqual(presence.status, StudentPresence.STATUS_IN)
        self.assertEqual(StudentMovementEvent.objects.filter(student=self.s1).count(), 0)

    def test_video_file_records_sighting_and_presence(self):
        from .models import StudentMovementEvent, StudentPresence

        self.client.login(username="ustoz1", password="Kuchli-Parol-2026")
        r = self._post_json(
            reverse("video_attendance_process"),
            {
                "source": "video_file",
                "camera_name": "Video fayl",
                "camera_room": "G-5",
                "items": [{"track_id": 1, "descriptor": _desc(0.0), "liveness": {"frames": 3}}],
            },
        ).json()
        self.assertTrue(r["ok"])
        self.assertEqual(r["summary"]["marked_new"], 1)
        self.assertEqual(CameraSighting.objects.filter(student=self.s1, room="G-5").count(), 1)
        self.assertEqual(StudentPresence.objects.filter(student=self.s1, status="in_room").count(), 1)
        self.assertEqual(StudentMovementEvent.objects.filter(student=self.s1, event="entered").count(), 1)

    def test_enroll_teacher_loads_liveness_before_enroll_script(self):
        self.client.login(username="ustoz1", password="Kuchli-Parol-2026")
        r = self.client.get(reverse("enroll_teacher", args=[self.t1.pk]))
        self.assertEqual(r.status_code, 200)
        html = r.content.decode("utf-8")
        self.assertIn("js/liveness.js", html)
        self.assertIn("js/enroll.js", html)
        self.assertLess(html.index("js/liveness.js"), html.index("js/enroll.js"))

    def test_schedule_validity_period_allows_non_overlapping_dates_and_filters_attendance(self):
        from django.core.exceptions import ValidationError
        from .attendance_service import active_slots, mark_attendance

        now = timezone.localtime()
        day = now.date()
        start_t = (now - timedelta(minutes=5)).time().replace(microsecond=0)
        end_t = (now + timedelta(minutes=45)).time().replace(microsecond=0)
        if end_t <= start_t:
            start_t = time(0, 1)
            end_t = time(23, 59)

        sem = Semestr.objects.create(
            name="2026-2027",
            start_date=day - timedelta(days=20),
            end_date=day + timedelta(days=40),
            is_active=True,
        )
        # Eski muddat: kecha tugagan
        old_slot = DarsJadvali.objects.create(
            semester=sem,
            group=self.g1,
            teacher=self.t1,
            weekday=day.weekday(),
            start_time=start_t,
            end_time=end_t,
            valid_from=day - timedelta(days=14),
            valid_until=day - timedelta(days=1),
            subject="Eski fan",
            room="G-5",
        )
        self.assertEqual(list(active_slots(self.g1, day)), [])

        # Xuddi shu ustoz, vaqt va xonaga bugundan boshlanadigan yangi dars qo'yish mumkin
        new_slot = DarsJadvali(
            semester=sem,
            group=self.g1,
            teacher=self.t1,
            weekday=day.weekday(),
            start_time=start_t,
            end_time=end_t,
            valid_from=day,
            valid_until=day + timedelta(days=14),
            subject="Yangi fan",
            room="G-5",
        )
        new_slot.full_clean()
        new_slot.save()

        # Muddatlar kesishsa rad etiladi
        clash = DarsJadvali(
            semester=sem,
            group=self.g1,
            teacher=self.t1,
            weekday=day.weekday(),
            start_time=start_t,
            end_time=end_t,
            valid_from=day + timedelta(days=7),
            valid_until=day + timedelta(days=21),
            subject="To'qnashuv",
            room="G-6",
        )
        with self.assertRaises(ValidationError):
            clash.full_clean()

        # Teskari sanalar rad etiladi, lekin semestrdan tashqariga chiqqan muddatga ruxsat beriladi
        bad_order = DarsJadvali(
            semester=sem,
            group=self.g1,
            teacher=self.t1,
            weekday=day.weekday(),
            start_time=start_t,
            end_time=end_t,
            valid_from=day + timedelta(days=5),
            valid_until=day + timedelta(days=2),
        )
        with self.assertRaises(ValidationError):
            bad_order.full_clean()

        extended = DarsJadvali(
            semester=sem,
            group=self.g1,
            teacher=self.t1,
            weekday=(day.weekday() + 2) % 7,
            start_time=start_t,
            end_time=end_t,
            valid_from=day,
            valid_until=sem.end_date + timedelta(days=10),
        )
        extended.full_clean()

        # Muddati tugagan guruhda kunlik (jadvalsiz) davomat ham yozilmasligi kerak
        expired_group = Guruh.objects.create(name="Kunduzgi-2", teacher=self.t1)
        expired_student = Student.objects.create(
            full_name="Tugagan Talaba", group=expired_group, face=_desc(3.0)
        )
        DarsJadvali.objects.create(
            semester=sem,
            group=expired_group,
            teacher=self.t1,
            weekday=day.weekday(),
            start_time=start_t,
            end_time=end_t,
            valid_until=day - timedelta(days=1),
            subject="Kunduzgi",
            room="G-9",
        )
        res_exp = mark_attendance(expired_student, now=now, camera_room="G-9")
        self.assertFalse(res_exp["ok"])
        self.assertEqual(Attendance.objects.filter(student=expired_student).count(), 0)

        # Davomat va profil faqat amal qilayotgan (new_slot) darsini oladi
        self.assertEqual(list(active_slots(self.g1, day)), [new_slot])
        res = mark_attendance(self.s1, now=now, camera_room="G-5")
        self.assertTrue(res["ok"])
        att = Attendance.objects.get(student=self.s1)
        self.assertEqual(att.lesson.schedule_id, new_slot.pk)

        self.client.login(username="ustoz1", password="Kuchli-Parol-2026")
        r_prof = self.client.get(f"{reverse('profile')}?date={day:%Y-%m-%d}")
        self.assertContains(r_prof, "Yangi fan")
        self.assertContains(r_prof, new_slot.period_label)
        # "Jadvalga dars qo'shish" formasi orqali muddat bilan saqlash
        other_day = (day.weekday() + 1) % 7
        r_add = self.client.post(
            reverse("schedule_add"),
            {
                "semester": sem.pk,
                "group": self.g1.pk,
                "weekday": other_day,
                "start_time": "09:00",
                "end_time": "10:20",
                "subject": "Muddatli dars",
                "room": "G-8",
                "tur": "amaliy",
                "valid_from": f"{day:%Y-%m-%d}",
                "valid_until": f"{day + timedelta(days=10):%Y-%m-%d}",
            },
        )
        self.assertEqual(r_add.status_code, 302)
        created = DarsJadvali.objects.get(subject="Muddatli dars")
        self.assertEqual(created.valid_from, day)
        self.assertEqual(created.valid_until, day + timedelta(days=10))
        self.assertNotEqual(old_slot.pk, new_slot.pk)

    def test_group_roster_export_xlsx_csv_and_pdf(self):
        import io
        import zipfile

        no_face = Student.objects.create(full_name="Yuzsiz Talaba", group=self.g1, face=None)
        export_url = reverse("group_export")

        # Login qilmasdan kirish taqiqlanadi
        self.assertEqual(self.client.get(export_url).status_code, 302)

        # Ustoz o'z guruhini haqiqiy Excel (.xlsx) jadval ko'rinishida yuklab oladi
        self.client.login(username="ustoz1", password="Kuchli-Parol-2026")
        r_xlsx = self.client.get(f"{export_url}?group={self.g1.pk}&format=xlsx")
        self.assertEqual(r_xlsx.status_code, 200)
        self.assertIn("spreadsheetml.sheet", r_xlsx["Content-Type"])
        with zipfile.ZipFile(io.BytesIO(r_xlsx.content)) as zf:
            sheet_xml = zf.read("xl/worksheets/sheet1.xml").decode("utf-8")
        self.assertIn(self.s1.full_name, sheet_xml)
        self.assertIn(self.s1.pin, sheet_xml)
        self.assertIn("Kiritilgan", sheet_xml)
        self.assertIn(no_face.full_name, sheet_xml)
        self.assertIn("Kiritilmagan", sheet_xml)
        self.assertNotIn(self.s3.full_name, sheet_xml)

        # Ustoz o'z guruhini CSV ko'rinishida yuklab oladi (nuqta-vergul ajratuvchi bilan)
        r_csv = self.client.get(f"{export_url}?group={self.g1.pk}&format=csv")
        self.assertEqual(r_csv.status_code, 200)
        self.assertIn("text/csv", r_csv["Content-Type"])
        body = r_csv.content.decode("utf-8-sig")
        self.assertIn("T/r;F.I.SH.;Guruh;PIN;Yuz holati;Yangilangan", body)
        self.assertIn(f"{self.s1.full_name};{self.g1.name};{self.s1.pin};Kiritilgan", body)
        self.assertIn(f"{no_face.full_name};{self.g1.name};{no_face.pin};Kiritilmagan", body)
        self.assertNotIn(self.s3.full_name, body)

        # Ustoz o'z guruhini PDF ko'rinishida yuklab oladi
        r_pdf = self.client.get(f"{export_url}?group={self.g1.pk}&format=pdf")
        self.assertEqual(r_pdf.status_code, 200)
        self.assertEqual(r_pdf["Content-Type"], "application/pdf")
        self.assertTrue(r_pdf.content.startswith(b"%PDF"))

        # Boshqa ustoz guruhini so'rash 404 qaytaradi
        self.assertEqual(self.client.get(f"{export_url}?group={self.g2.pk}&format=xlsx").status_code, 404)

        # Guruhlar sahifasida yuklab olish tugmalari chiqadi
        r_groups = self.client.get(reverse("groups"))
        self.assertContains(r_groups, f"{export_url}?group={self.g1.pk}&amp;format=pdf")
        self.assertContains(r_groups, f"{export_url}?group={self.g1.pk}&amp;format=xlsx")

        # Staff barcha guruhlarni ustoz ustuni bilan yuklab oladi
        User.objects.create_user("staff_export", password="Kuchli-Parol-2026", is_staff=True)
        self.client.login(username="staff_export", password="Kuchli-Parol-2026")
        r_all = self.client.get(f"{export_url}?format=csv")
        self.assertEqual(r_all.status_code, 200)
        all_body = r_all.content.decode("utf-8-sig")
        self.assertIn("T/r;F.I.SH.;Guruh;Ustoz;PIN;Yuz holati;Yangilangan", all_body)
        self.assertIn(self.s1.full_name, all_body)
        self.assertIn(self.s3.full_name, all_body)

    def test_student_detail_daily_weekly_semester_and_scoping(self):
        from .models import Dars

        today = timezone.localdate()
        monday = today - timedelta(days=today.weekday())
        sem = Semestr.objects.create(
            name="2026-2027",
            start_date=today - timedelta(days=20),
            end_date=today + timedelta(days=20),
            is_active=True,
        )
        # Bugun kelgan, haftada yana bir kunda sababsiz qolgan (dars o'tgan)
        lesson_today = Dars.objects.create(
            group=self.g1, date=today, teacher=self.t1,
            start_time=time(9, 0), end_time=time(10, 20), topic="Python",
        )
        Attendance.objects.create(student=self.s1, date=today, lesson=lesson_today)

        other_day = monday if monday != today else monday + timedelta(days=1)
        lesson_other = Dars.objects.create(
            group=self.g1, date=other_day, teacher=self.t1,
            start_time=time(9, 0), end_time=time(10, 20), topic="SQL",
        )
        Attendance.objects.create(student=self.s2, date=other_day, lesson=lesson_other)

        url = reverse("student_detail", args=[self.s1.pk])
        # Login kerak
        self.assertEqual(self.client.get(url).status_code, 302)

        # Ustoz o'z talabasining kunlik, haftalik va semestr ma'lumotlarini ko'radi
        self.client.login(username="ustoz1", password="Kuchli-Parol-2026")
        r = self.client.get(f"{url}?date={today:%Y-%m-%d}")
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, self.s1.full_name)
        self.assertContains(r, self.s1.pin)
        self.assertContains(r, "Kiritilgan")
        self.assertContains(r, "Python")
        self.assertContains(r, "2026-2027")
        self.assertEqual(r.context["daily_status"], "came")
        self.assertEqual(r.context["week_total_days"], 2)
        self.assertEqual(r.context["week_came_count"], 1)
        self.assertEqual(r.context["week_abs_count"], 1)
        self.assertEqual(r.context["week_pct"], 50)
        self.assertEqual(r.context["sem_total_days"], 2)
        self.assertEqual(r.context["sem_came_days"], 1)
        self.assertEqual(r.context["sem_abs_days"], 1)
        self.assertEqual(r.context["sem_pct"], 50)

        # Boshqa ustoz talabasiga kirish 404 beradi
        r_other = self.client.get(reverse("student_detail", args=[self.s3.pk]))
        self.assertEqual(r_other.status_code, 404)

        # Guruhlar, O'tganlar va O'tmaganlar sahifalarida talaba havolasi chiqadi
        self.assertContains(self.client.get(reverse("groups")), url)
        self.assertContains(
            self.client.get(f"{reverse('present_list')}?date={today:%Y-%m-%d}&group={self.g1.pk}"),
            url,
        )
        self.assertContains(
            self.client.get(f"{reverse('absent_list')}?date={other_day:%Y-%m-%d}&group={self.g1.pk}"),
            url,
        )

    def test_semester_selector_in_daybar_pdf_and_student_detail(self):
        today = timezone.localdate()
        sem1 = Semestr.objects.create(
            name="1-semestr",
            start_date=today - timedelta(days=60),
            end_date=today - timedelta(days=10),
            is_active=True,
        )
        sem7 = Semestr.objects.create(
            name="7-semestr",
            start_date=today - timedelta(days=5),
            end_date=today + timedelta(days=15),
            is_active=True,
        )

        self.client.login(username="ustoz1", password="Kuchli-Parol-2026")
        r_pres = self.client.get(f"{reverse('present_list')}?date={today:%Y-%m-%d}&group={self.g1.pk}&semester={sem1.pk}")
        self.assertEqual(r_pres.status_code, 200)
        self.assertContains(r_pres, 'name="semester"')
        self.assertContains(r_pres, sem1.name)
        self.assertContains(r_pres, sem7.name)
        self.assertContains(r_pres, f"semester={sem1.pk}")

        # Semestr PDF tanlangan semestrni (sem1) ishlatadi
        r_pdf = self.client.get(f"{reverse('semester_pdf')}?date={today:%Y-%m-%d}&group={self.g1.pk}&semester={sem1.pk}")
        self.assertEqual(r_pdf.status_code, 200)
        self.assertEqual(r_pdf["Content-Type"], "application/pdf")
        self.assertIn(f"semestr_davomat_{sem1.start_date:%Y-%m-%d}_{sem1.end_date:%Y-%m-%d}.pdf", r_pdf["Content-Disposition"])

        # Talaba profilida ham tanlangan semestr ochiladi
        r_det = self.client.get(f"{reverse('student_detail', args=[self.s1.pk])}?date={today:%Y-%m-%d}&semester={sem1.pk}")
        self.assertEqual(r_det.status_code, 200)
        self.assertEqual(r_det.context["sem_name"], "1-semestr")
        self.assertEqual(r_det.context["sem_start"], sem1.start_date)
        self.assertEqual(r_det.context["sem_end"], sem1.end_date)

    def test_daily_present_and_absent_filtered_pdf_and_xlsx(self):
        import io
        import zipfile
        from .models import Sababli

        today = timezone.localdate()
        excused_s = Student.objects.create(full_name="Sababli Talaba", group=self.g1)
        Attendance.objects.create(student=self.s1, date=today)
        Sababli.objects.create(student=excused_s, date=today)
        WrongRoomSighting.objects.create(
            student=self.s2, date=today, expected_room="G-5", seen_room="G-8"
        )

        self.client.login(username="ustoz1", password="Kuchli-Parol-2026")
        daily_url = reverse("daily_pdf")

        # Faqat o'tganlar (PDF va XLSX)
        r_pres_pdf = self.client.get(f"{daily_url}?date={today:%Y-%m-%d}&group={self.g1.pk}&status=present")
        self.assertEqual(r_pres_pdf.status_code, 200)
        self.assertEqual(r_pres_pdf["Content-Type"], "application/pdf")
        self.assertIn(f"otganlar_{today:%Y-%m-%d}.pdf", r_pres_pdf["Content-Disposition"])

        r_pres_xlsx = self.client.get(
            f"{daily_url}?date={today:%Y-%m-%d}&group={self.g1.pk}&status=present&format=xlsx"
        )
        self.assertEqual(r_pres_xlsx.status_code, 200)
        with zipfile.ZipFile(io.BytesIO(r_pres_xlsx.content)) as zf:
            pres_xml = zf.read("xl/worksheets/sheet1.xml").decode("utf-8")
        self.assertIn(self.s1.full_name, pres_xml)
        self.assertNotIn(self.s2.full_name, pres_xml)
        self.assertNotIn(excused_s.full_name, pres_xml)

        # Faqat o'tmaganlar (PDF va XLSX)
        r_abs_pdf = self.client.get(f"{daily_url}?date={today:%Y-%m-%d}&group={self.g1.pk}&status=absent")
        self.assertEqual(r_abs_pdf.status_code, 200)
        self.assertEqual(r_abs_pdf["Content-Type"], "application/pdf")
        self.assertIn(f"otmaganlar_{today:%Y-%m-%d}.pdf", r_abs_pdf["Content-Disposition"])

        r_abs_xlsx = self.client.get(
            f"{daily_url}?date={today:%Y-%m-%d}&group={self.g1.pk}&status=absent&format=xlsx"
        )
        self.assertEqual(r_abs_xlsx.status_code, 200)
        with zipfile.ZipFile(io.BytesIO(r_abs_xlsx.content)) as zf:
            abs_xml = zf.read("xl/worksheets/sheet1.xml").decode("utf-8")
        self.assertNotIn(self.s1.full_name, abs_xml)
        self.assertIn(self.s2.full_name, abs_xml)
        self.assertIn("G-8 xonada aniqlandi", abs_xml)
        self.assertIn(excused_s.full_name, abs_xml)
        self.assertIn("Sababli", abs_xml)

        # Sahifalarda tugmalar bor
        r_p_page = self.client.get(f"{reverse('present_list')}?date={today:%Y-%m-%d}&group={self.g1.pk}")
        self.assertContains(r_p_page, "status=present")
        r_a_page = self.client.get(f"{reverse('absent_list')}?date={today:%Y-%m-%d}&group={self.g1.pk}")
        self.assertContains(r_a_page, "status=absent")

        # Guruh tanlanmaganda ham O'tganlar sahifasida faqat o'tganlar (va o'tgani bor guruh) ko'rinadi
        g_empty = Guruh.objects.create(name="Bo'sh-Kelgan-Yoq", teacher=self.t1)
        Student.objects.create(full_name="Kelmagan Guruh Talabasi", group=g_empty)
        r_p_all = self.client.get(f"{reverse('present_list')}?date={today:%Y-%m-%d}")
        p_group_names = [r["group"].name for r in r_p_all.context["group_rows"]]
        self.assertIn(self.g1.name, p_group_names)
        self.assertNotIn(g_empty.name, p_group_names)
        self.assertContains(r_p_all, self.s1.full_name)
        self.assertNotContains(r_p_all, self.s2.full_name)

        # Guruh tanlanmaganda ham O'tmaganlar sahifasida faqat o'tmaganlar (va o'tmagani bor guruh) ko'rinadi
        g_full = Guruh.objects.create(name="Hamma-Kelgan-Guruh", teacher=self.t1)
        s_full = Student.objects.create(full_name="To'liq Kelgan Talaba", group=g_full)
        Attendance.objects.create(student=s_full, date=today)
        r_a_all = self.client.get(f"{reverse('absent_list')}?date={today:%Y-%m-%d}")
        a_group_names = [r["group"].name for r in r_a_all.context["group_rows"]]
        self.assertIn(self.g1.name, a_group_names)
        self.assertNotIn(g_full.name, a_group_names)
        self.assertContains(r_a_all, self.s2.full_name)
        self.assertNotContains(r_a_all, s_full.full_name)

    def test_consecutive_lessons_for_same_group_are_reported_separately(self):
        import io
        import zipfile
        from .models import Dars

        today = timezone.localdate()
        sem = Semestr.objects.create(
            name="2026-2027",
            start_date=today - timedelta(days=10),
            end_date=today + timedelta(days=20),
            is_active=True,
        )
        l1 = Dars.objects.create(
            group=self.g1,
            date=today,
            teacher=self.t1,
            start_time=time(9, 0),
            end_time=time(10, 20),
            topic="1-para mavzu",
        )
        l2 = Dars.objects.create(
            group=self.g1,
            date=today,
            teacher=self.t1,
            start_time=time(10, 30),
            end_time=time(11, 50),
            topic="2-para mavzu",
        )
        # s1 ikkala paraga ham keldi, s2 faqat 1-paraga kelib 2-paradan qoldi
        Attendance.objects.create(student=self.s1, date=today, lesson=l1)
        Attendance.objects.create(student=self.s2, date=today, lesson=l1)
        Attendance.objects.create(student=self.s1, date=today, lesson=l2)

        self.client.login(username="ustoz1", password="Kuchli-Parol-2026")

        # 1. O'tganlar sahifasida har bir para alohida qator va bo'limda chiqadi
        r_pres = self.client.get(f"{reverse('present_list')}?date={today:%Y-%m-%d}&group={self.g1.pk}")
        self.assertEqual(r_pres.status_code, 200)
        p_rows = r_pres.context["group_rows"]
        self.assertEqual(len(p_rows), 2)
        self.assertEqual([r["came"] for r in p_rows], [2, 1])
        self.assertEqual(len(r_pres.context["lesson_sections"]), 2)
        self.assertContains(r_pres, "09:00–10:20")
        self.assertContains(r_pres, "10:30–11:50")

        # 2. O'tmaganlar sahifasida s2 2-parada kelmagan sifatida ko'rinadi
        r_abs = self.client.get(f"{reverse('absent_list')}?date={today:%Y-%m-%d}&group={self.g1.pk}")
        self.assertEqual(r_abs.status_code, 200)
        a_rows = r_abs.context["group_rows"]
        self.assertEqual(len(a_rows), 2)
        self.assertEqual([r["absent"] for r in a_rows], [0, 1])
        self.assertIn(self.s2, r_abs.context["absent"])
        self.assertEqual(r_abs.context["absent_entries_count"], 1)

        # 3. Tablo ham ketma-ket darslarni birlashtirmaydi
        r_board = self.client.get(f"{reverse('board')}?date={today:%Y-%m-%d}&group={self.g1.pk}")
        self.assertEqual(r_board.status_code, 200)
        self.assertEqual(len(r_board.context["group_rows"]), 2)
        self.assertEqual(r_board.context["came_count"], 3)
        self.assertEqual(r_board.context["absent_count"], 1)

        # 4. Kunlik Excel (umumiy va faqat o'tmaganlar) ikkala parani ham alohida chiqaradi
        r_daily_xlsx = self.client.get(
            f"{reverse('daily_pdf')}?date={today:%Y-%m-%d}&group={self.g1.pk}&format=xlsx"
        )
        self.assertEqual(r_daily_xlsx.status_code, 200)
        with zipfile.ZipFile(io.BytesIO(r_daily_xlsx.content)) as zf:
            daily_xml = zf.read("xl/worksheets/sheet1.xml").decode("utf-8")
        self.assertIn("09:00 - 10:20", daily_xml)
        self.assertIn("10:30 - 11:50", daily_xml)
        self.assertIn("Kelmagan", daily_xml)

        r_abs_xlsx = self.client.get(
            f"{reverse('daily_pdf')}?date={today:%Y-%m-%d}&group={self.g1.pk}&status=absent&format=xlsx"
        )
        self.assertEqual(r_abs_xlsx.status_code, 200)
        with zipfile.ZipFile(io.BytesIO(r_abs_xlsx.content)) as zf:
            abs_xml = zf.read("xl/worksheets/sheet1.xml").decode("utf-8")
        self.assertIn(self.s2.full_name, abs_xml)
        self.assertIn("10:30 - 11:50", abs_xml)
        self.assertNotIn(self.s1.full_name, abs_xml)

        # 5. Haftalik va Semestr PDF'lar xatosiz yaratiladi
        r_wpdf = self.client.get(f"{reverse('weekly_pdf')}?date={today:%Y-%m-%d}&group={self.g1.pk}")
        self.assertEqual(r_wpdf.status_code, 200)
        self.assertEqual(r_wpdf["Content-Type"], "application/pdf")

        r_spdf = self.client.get(
            f"{reverse('semester_pdf')}?date={today:%Y-%m-%d}&group={self.g1.pk}&semester={sem.pk}"
        )
        self.assertEqual(r_spdf.status_code, 200)
        self.assertEqual(r_spdf["Content-Type"], "application/pdf")

        # 6. Talaba sahifasida kunlik, haftalik va semestr hisobotlari para kesimida bo'ladi
        r_s2 = self.client.get(
            f"{reverse('student_detail', args=[self.s2.pk])}?date={today:%Y-%m-%d}&semester={sem.pk}"
        )
        self.assertEqual(r_s2.status_code, 200)
        self.assertEqual(r_s2.context["daily_status"], "partial")
        self.assertEqual(len(r_s2.context["daily_lesson_rows"]), 2)
        self.assertEqual(r_s2.context["week_total_days"], 2)
        self.assertEqual(r_s2.context["week_came_count"], 1)
        self.assertEqual(r_s2.context["week_abs_count"], 1)
        self.assertEqual(r_s2.context["week_pct"], 50)
        self.assertEqual(r_s2.context["sem_total_days"], 2)
        self.assertEqual(r_s2.context["sem_came_days"], 1)
        self.assertEqual(r_s2.context["sem_abs_days"], 1)
        self.assertEqual(r_s2.context["sem_pct"], 50)

        r_s1 = self.client.get(
            f"{reverse('student_detail', args=[self.s1.pk])}?date={today:%Y-%m-%d}&semester={sem.pk}"
        )
        self.assertEqual(r_s1.status_code, 200)
        self.assertEqual(r_s1.context["daily_status"], "came")
        self.assertEqual(r_s1.context["week_total_days"], 2)
        self.assertEqual(r_s1.context["week_came_count"], 2)
        self.assertEqual(r_s1.context["week_pct"], 100)
        self.assertEqual(r_s1.context["sem_total_days"], 2)
        self.assertEqual(r_s1.context["sem_came_days"], 2)
        self.assertEqual(r_s1.context["sem_pct"], 100)

    def test_kiosk_camera_and_room_controls_are_admin_only(self):
        day = timezone.localdate()
        sem = Semestr.objects.create(
            name="Kiosk role test",
            start_date=day - timedelta(days=5),
            end_date=day + timedelta(days=5),
            is_active=True,
        )
        DarsJadvali.objects.create(
            semester=sem,
            group=self.g1,
            teacher=self.t1,
            weekday=day.weekday(),
            start_time=time(9, 0),
            end_time=time(10, 20),
            room="G-5",
        )

        # 1. Talaba (anonim) online link orqali kirganda faqat bitta kamera ochiladi, kamera/xona/qattiq himoya yo'q
        r_student = self.client.get(reverse("kiosk"))
        self.assertEqual(r_student.status_code, 200)
        self.assertFalse(r_student.context["is_admin"])
        self.assertEqual(r_student.context["rooms"], [])
        self.assertNotContains(r_student, 'id="addCamBtn"')
        self.assertNotContains(r_student, 'id="strictToggle"')
        self.assertNotContains(r_student, "Qattiq himoya")
        self.assertNotContains(r_student, 'id="roomOptions"')
        self.assertContains(r_student, 'data-is-admin="0"')
        self.assertContains(r_student, 'data-presence-url=""')

        # 2. Oddiy ustoz ham admin emas
        self.client.login(username="ustoz1", password="Kuchli-Parol-2026")
        r_teacher = self.client.get(reverse("kiosk"))
        self.assertEqual(r_teacher.status_code, 200)
        self.assertFalse(r_teacher.context["is_admin"])
        self.assertNotContains(r_teacher, 'id="addCamBtn"')
        self.assertNotContains(r_teacher, 'id="strictToggle"')
        self.assertNotContains(r_teacher, 'id="roomOptions"')
        self.assertContains(r_teacher, 'data-is-admin="0"')

        # 3. Admin (is_staff) kirganda kamera, qattiq himoya va xona tanlash ko'rinadi
        User.objects.create_user("admin_kiosk", password="Kuchli-Parol-2026", is_staff=True)
        self.client.login(username="admin_kiosk", password="Kuchli-Parol-2026")
        r_admin = self.client.get(reverse("kiosk"))
        self.assertEqual(r_admin.status_code, 200)
        self.assertTrue(r_admin.context["is_admin"])
        self.assertEqual(r_admin.context["rooms"], ["G-5"])
        self.assertContains(r_admin, 'id="addCamBtn"')
        self.assertContains(r_admin, 'id="strictToggle"')
        self.assertContains(r_admin, 'id="roomOptions"')
        self.assertContains(r_admin, 'value="G-5"')
        self.assertContains(r_admin, 'data-is-admin="1"')
        self.assertContains(r_admin, f'data-presence-url="{reverse("kiosk_presence")}"')

    def test_video_attendance_room_selection_and_room_scoped_checkin(self):
        from .models import StudentPresence

        day = timezone.localdate()
        sem = Semestr.objects.create(
            name="Video room test",
            start_date=day - timedelta(days=5),
            end_date=day + timedelta(days=5),
            is_active=True,
        )
        DarsJadvali.objects.create(
            semester=sem,
            group=self.g1,
            teacher=self.t1,
            weekday=day.weekday(),
            start_time=time(0, 0),
            end_time=time(23, 59, 59),
            room="G-5",
        )
        DarsJadvali.objects.create(
            semester=sem,
            group=self.g2,
            teacher=self.t2,
            weekday=day.weekday(),
            start_time=time(0, 0),
            end_time=time(23, 59, 59),
            room="G-6",
        )

        # Oddiy ustozga kamera/xona tanlash ko'rinmaydi
        self.client.login(username="ustoz1", password="Kuchli-Parol-2026")
        r_teacher = self.client.get(reverse("video_attendance"))
        self.assertEqual(r_teacher.status_code, 200)
        self.assertFalse(r_teacher.context["is_admin"])
        self.assertNotContains(r_teacher, 'id="roomSelect"')
        self.assertNotContains(r_teacher, 'id="addCamBtn"')
        self.assertContains(r_teacher, 'data-is-admin="0"')

        # Admin kirganda Xona ro'yxati va + Kamera qo'shish ko'rinadi
        User.objects.create_user("admin_video", password="Kuchli-Parol-2026", is_staff=True)
        self.client.login(username="admin_video", password="Kuchli-Parol-2026")
        r_admin = self.client.get(reverse("video_attendance"))
        self.assertEqual(r_admin.status_code, 200)
        self.assertTrue(r_admin.context["is_admin"])
        self.assertEqual(r_admin.context["rooms"], ["G-5", "G-6"])
        self.assertContains(r_admin, 'id="roomSelect"')
        self.assertContains(r_admin, 'id="fileRoomSelect"')
        self.assertContains(r_admin, 'id="addCamBtn"')
        self.assertContains(r_admin, 'data-is-admin="1"')

        # Admin Kamera 1 uchun G-5 xonasini tanlaganda:
        # s1 (darsi G-5 da) -> G-5 ga davomat qilinadi; s3 (darsi G-6 da) -> wrong_room bo'ladi
        resp = self._post_json(
            reverse("video_attendance_process"),
            {
                "source": "camera",
                "camera_name": "Kamera 1",
                "camera_room": "G-5",
                "items": [
                    {"track_id": 1, "descriptor": _desc(0.0), "liveness": LIVE_LIVENESS},
                    {"track_id": 2, "descriptor": _desc(2.0), "liveness": LIVE_LIVENESS},
                ],
            },
        ).json()
        self.assertTrue(resp["ok"])
        self.assertTrue(resp["results"][0]["ok"])
        self.assertEqual(resp["results"][0]["room"], "G-5")
        self.assertTrue(resp["results"][1]["wrong_room"])
        self.assertEqual(resp["results"][1]["expected_room"], "G-6")
        self.assertEqual(resp["results"][1]["seen_room"], "G-5")
        self.assertTrue(Attendance.objects.filter(student=self.s1).exists())
        self.assertFalse(Attendance.objects.filter(student=self.s3).exists())
        self.assertEqual(CameraSighting.objects.filter(student=self.s1, room="G-5").count(), 1)
        self.assertEqual(StudentPresence.objects.filter(student=self.s1, room="G-5").count(), 1)

    def test_admin_selected_kiosk_room_applies_to_student_link_checkin(self):
        from .models import KioskConfig, StudentPresence

        day = timezone.localdate()
        sem = Semestr.objects.create(
            name="Kiosk config test",
            start_date=day - timedelta(days=5),
            end_date=day + timedelta(days=5),
            is_active=True,
        )
        DarsJadvali.objects.create(
            semester=sem,
            group=self.g1,
            teacher=self.t1,
            weekday=day.weekday(),
            start_time=time(0, 0),
            end_time=time(23, 59, 59),
            room="G-5",
        )
        DarsJadvali.objects.create(
            semester=sem,
            group=self.g2,
            teacher=self.t2,
            weekday=day.weekday(),
            start_time=time(0, 0),
            end_time=time(23, 59, 59),
            room="G-6",
        )

        # Anonim yoki oddiy ustoz kiosk sozlamasini o'zgartira olmaydi
        r_anon = self._post_json(reverse("kiosk_config"), {"active_room": "G-5"})
        self.assertEqual(r_anon.status_code, 403)
        self.client.login(username="ustoz1", password="Kuchli-Parol-2026")
        r_teacher = self._post_json(reverse("kiosk_config"), {"active_room": "G-5"})
        self.assertEqual(r_teacher.status_code, 403)

        # Admin G-5 xonasini va kamerasini tanlaydi
        User.objects.create_user("admin_cfg", password="Kuchli-Parol-2026", is_staff=True)
        self.client.login(username="admin_cfg", password="Kuchli-Parol-2026")
        r_set = self._post_json(
            reverse("kiosk_config"),
            {"active_room": "G-5", "camera_name": "USB Kamera"},
        )
        self.assertEqual(r_set.status_code, 200)
        self.assertEqual(KioskConfig.get_active_room(), "G-5")

        # Talaba anonim link (/) orqali kirib yuz ko'rsatganda (camera_room yubormaydi)
        # s1 (darsi G-5 da) -> G-5 ga davomat qilinadi; s3 (darsi G-6 da) -> G-5 ga tushgani uchun wrong_room
        self.client.logout()
        r_kiosk = self.client.get(reverse("kiosk"))
        self.assertEqual(r_kiosk.context["active_room"], "G-5")
        self.assertContains(r_kiosk, "Faol xona: G-5")

        r_chk = self._post_json(
            reverse("checkin"),
            {
                "camera_name": "Kamera",
                "camera_role": "classroom",
                "items": [
                    {"track_id": 1, "descriptor": _desc(0.0), "liveness": LIVE_LIVENESS},
                    {"track_id": 2, "descriptor": _desc(2.0), "liveness": LIVE_LIVENESS},
                ],
            },
        ).json()
        self.assertTrue(r_chk["ok"])
        self.assertTrue(r_chk["results"][0]["ok"])
        self.assertTrue(r_chk["results"][1]["wrong_room"])
        self.assertEqual(r_chk["results"][1]["seen_room"], "G-5")
        self.assertEqual(
            CameraSighting.objects.filter(student=self.s1, room="G-5", camera_name="USB Kamera").count(),
            1,
        )
        self.assertEqual(StudentPresence.objects.filter(student=self.s1, room="G-5").count(), 1)

        # Admin faol xonani tozalasa ("Barcha xonalar"), s3 ham o'z darsiga belgilana oladi
        self.client.login(username="admin_cfg", password="Kuchli-Parol-2026")
        r_clear = self._post_json(reverse("kiosk_config"), {"active_room": ""})
        self.assertEqual(r_clear.status_code, 200)
        self.assertEqual(KioskConfig.get_active_room(), "")

        self.client.logout()
        r_chk2 = self._post_json(
            reverse("checkin"),
            {"descriptor": _desc(2.0), "liveness": LIVE_LIVENESS},
        ).json()
        self.assertTrue(r_chk2["ok"])
        self.assertTrue(Attendance.objects.filter(student=self.s3).exists())


class TimetableTests(TestCase):
    def setUp(self):
        from datetime import date
        u1 = User.objects.create_user("tt_ustoz1", password="Kuchli-Parol-2026")
        self.t1 = Teacher.objects.create(user=u1, full_name="Nafisa Toshnazarova")
        u2 = User.objects.create_user("tt_ustoz2", password="Kuchli-Parol-2026")
        self.t2 = Teacher.objects.create(user=u2, full_name="Dilshod Xaydarov")

        self.g1 = Guruh.objects.create(name="26-SPM-01", teacher=self.t1)
        self.g2 = Guruh.objects.create(name="26-SPM-02", teacher=self.t2)

        self.sem = Semestr.objects.create(
            name="1-semestr",
            start_date=date(2026, 9, 1),
            end_date=date(2026, 12, 31),
            is_active=True,
        )

        # Umumiy ma'ruza (o'qituvchi jadvalida bitta katakka birlashishi kerak)
        DarsJadvali.objects.create(
            semester=self.sem,
            group=self.g1,
            teacher=self.t1,
            weekday=0,
            start_time=time(11, 30),
            end_time=time(12, 50),
            subject="Oliy ta'limda innovatsiya",
            room="room 1",
            tur="maruza",
        )
        DarsJadvali.objects.create(
            semester=self.sem,
            group=self.g2,
            teacher=self.t1,
            weekday=0,
            start_time=time(11, 30),
            end_time=time(12, 50),
            subject="Oliy ta'limda innovatsiya",
            room="room 1",
            tur="maruza",
        )
        # Qisman muddatli amaliy dars
        DarsJadvali.objects.create(
            semester=self.sem,
            group=self.g1,
            teacher=self.t2,
            weekday=2,
            start_time=time(15, 0),
            end_time=time(16, 20),
            valid_from=date(2026, 10, 15),
            valid_until=date(2026, 12, 1),
            subject="Yangi O'zbekiston strategiyasi",
            room="201",
            tur="amaliy",
        )

    def test_public_group_and_teacher_timetable_views(self):
        r_grp = self.client.get(reverse("timetable"), {"tab": "groups", "group": self.g1.pk})
        self.assertEqual(r_grp.status_code, 200)
        self.assertContains(r_grp, "26-SPM-01")
        self.assertContains(r_grp, "(M) OLIY TA&#x27;LIMDA INNOVATSIYA")
        self.assertContains(r_grp, "NAFISA TOSHNAZAROVA")
        self.assertContains(r_grp, "15.10–01.12")
        self.assertNotContains(r_grp, 'style="')

        r_tch = self.client.get(reverse("timetable"), {"tab": "teachers", "teacher": self.t1.pk})
        self.assertEqual(r_tch.status_code, 200)
        self.assertContains(r_tch, "NAFISA TOSHNAZAROVA")
        self.assertContains(r_tch, "26-SPM-01, 26-SPM-02")

    def test_timetable_pdf_exports(self):
        for params in [
            {"tab": "groups", "group": self.g1.pk},
            {"tab": "groups", "all": "1"},
            {"tab": "teachers", "teacher": self.t1.pk},
            {"tab": "teachers", "all": "1"},
        ]:
            r = self.client.get(reverse("timetable_pdf"), params)
            self.assertEqual(r.status_code, 200)
            self.assertEqual(r["Content-Type"], "application/pdf")
            self.assertTrue(r.content.startswith(b"%PDF"))
