"""scikit-learn NearestNeighbors asosida ko'p namunali va keshlangan yuz qidirish indeksi."""
import math
import threading
import uuid

import numpy as np
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.db.models.signals import post_delete, post_save
from sklearn.neighbors import NearestNeighbors

from users.models import Teacher

from .models import Guruh, Student

THRESHOLD = 0.59           # kichikroq = qattiqroq tanish (uzoqroq masofa uchun 0.59)
MARGIN = 0.05              # eng yaqin ikki o'quvchi orasidagi minimal farq
LONG_DISTANCE_THRESHOLD = 0.68
LONG_DISTANCE_MARGIN = 0.025
TEACHER_THRESHOLD = 0.57   # ustoz yuzi bilan kirish chegarasi

MAX_FACE_SAMPLES = 5       # asosiy vektordan tashqari saqlanadigan qo'shimcha namunalar
ENROLL_MIN_DIVERSITY = 0.06
ADAPT_MIN_DIVERSITY = 0.14

_CACHE_VERSION_KEY = "face_index:version"
_INDEX_LOCK = threading.Lock()
_MEM_CACHE = {}
_SIGNALS_CONNECTED = False


def valid_descriptor(desc):
    return (
        isinstance(desc, list)
        and len(desc) == 128
        and all(
            isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)
            for x in desc
        )
    )


def round_descriptor(desc):
    return [round(float(x), 6) for x in desc]


def iter_person_descriptors(obj):
    """Shaxsning asosiy (face) va qo'shimcha (face_samples) vektorlarini beradi."""
    if valid_descriptor(obj.face):
        yield obj.face
    for sample in getattr(obj, "face_samples", None) or []:
        if valid_descriptor(sample):
            yield sample


def select_diverse_samples(
    descriptors,
    baseline=None,
    max_samples=MAX_FACE_SAMPLES,
    min_dist=ENROLL_MIN_DIVERSITY,
):
    """Ro'yxatdan bir-biridan yetarlicha farq qiladigan deskriptorlarni tanlab oladi."""
    reference = [baseline] if valid_descriptor(baseline) else []
    kept = []
    for raw in descriptors or []:
        if not valid_descriptor(raw):
            continue
        vec = round_descriptor(raw)
        pool = reference + kept
        if pool and min(math.dist(vec, existing) for existing in pool) < min_dist:
            continue
        kept.append(vec)
        if len(kept) >= max_samples:
            break
    return kept


def append_diverse_sample(
    obj,
    new_desc,
    max_samples=MAX_FACE_SAMPLES,
    min_dist=ADAPT_MIN_DIVERSITY,
):
    """Yangi yuz vektori mavjud namunalardan farqli bo'lsa, face_samples ga qo'shadi."""
    if not valid_descriptor(new_desc):
        return False
    existing = list(iter_person_descriptors(obj))
    if existing and min(math.dist(new_desc, vec) for vec in existing) < min_dist:
        return False
    samples = [round_descriptor(s) for s in (getattr(obj, "face_samples", None) or []) if valid_descriptor(s)]
    samples.append(round_descriptor(new_desc))
    if len(samples) > max_samples:
        samples = samples[-max_samples:]
    obj.face_samples = samples
    return True


class FaceIndex:
    """128 o'lchamli yuz vektorlari uchun NearestNeighbors indeksi."""

    def __init__(self, vectors, owners):
        self.owners = owners
        self.sample_count = len(owners)
        if self.sample_count == 0:
            self.owner_count = 0
            self.max_per_owner = 0
            self.nn = None
            return

        counts = {}
        for kind, obj in owners:
            key = (kind, obj.pk)
            counts[key] = counts.get(key, 0) + 1
        self.owner_count = len(counts)
        self.max_per_owner = max(counts.values())

        matrix = np.asarray(vectors, dtype=np.float64)
        self.nn = NearestNeighbors(
            n_neighbors=min(self.sample_count, self.max_per_owner + 1),
            metric="euclidean",
            algorithm="brute",
        )
        self.nn.fit(matrix)

    @classmethod
    def from_queryset(cls, students_qs=None, include_teachers=True, include_students=True):
        vectors = []
        owners = []

        if include_students:
            if students_qs is None:
                # Guruhga biriktirilmagan yozuvlar davomatdan o'tmaydi va boshqa talabani tanishga xalaqit bermasligi kerak
                students_qs = Student.objects.filter(is_active=True, group__isnull=False)
            for st in students_qs.exclude(face__isnull=True).select_related("group"):
                for vec in iter_person_descriptors(st):
                    vectors.append(vec)
                    owners.append(("student", st))

        if include_teachers:
            teachers_qs = (
                Teacher.objects.filter(is_active=True, user__isnull=False, user__is_active=True)
                .exclude(face__isnull=True)
                .select_related("user")
            )
            for t in teachers_qs:
                for vec in iter_person_descriptors(t):
                    vectors.append(vec)
                    owners.append(("teacher", t))

        return cls(vectors, owners)

    def match_many(self, descriptors, distance_hints=None):
        """Bir nechta yuz vektorini bitta NearestNeighbors so'rovida moslashtiradi."""
        if not descriptors:
            return []
        if self.sample_count == 0 or self.nn is None:
            return [(None, None, 9.0, 9.0, THRESHOLD)] * len(descriptors)

        queries = np.asarray(descriptors, dtype=np.float64)
        k = min(self.sample_count, self.max_per_owner + 1)
        dists, indices = self.nn.kneighbors(queries, n_neighbors=k, return_distance=True)

        results = []
        if distance_hints is None:
            distance_hints = [False] * len(descriptors)

        for row in range(len(descriptors)):
            best_idx = int(indices[row, 0])
            best_d = float(dists[row, 0])
            kind, obj = self.owners[best_idx]
            owner_key = (kind, obj.pk)

            second_d = 9.0
            for col in range(1, k):
                idx2 = int(indices[row, col])
                k2, o2 = self.owners[idx2]
                if (k2, o2.pk) != owner_key:
                    second_d = float(dists[row, col])
                    break

            is_long_distance = bool(distance_hints[row])
            limit = TEACHER_THRESHOLD if kind == "teacher" else (
                LONG_DISTANCE_THRESHOLD if is_long_distance else THRESHOLD
            )
            margin = LONG_DISTANCE_MARGIN if is_long_distance and kind == "student" else MARGIN
            if best_d < limit and (second_d - best_d) >= margin:
                results.append((kind, obj, best_d, second_d, limit))
            else:
                results.append((None, None, best_d, second_d, limit))
        return results

    def match(self, desc, distance_hint=False):
        return self.match_many([desc], [distance_hint])[0]


def _get_version():
    version = cache.get(_CACHE_VERSION_KEY)
    if version is None:
        version = uuid.uuid4().hex
        cache.set(_CACHE_VERSION_KEY, version, None)
    return version


def invalidate_face_index(*args, **kwargs):
    """Talaba yoki ustoz yuzi/holati o'zgarganda keshlangan indeksni yangilaydi."""
    with _INDEX_LOCK:
        _MEM_CACHE.clear()
    cache.set(_CACHE_VERSION_KEY, uuid.uuid4().hex, None)


def get_face_index(students_qs=None, include_teachers=True, include_students=True):
    """Umumiy so'rovlar uchun keshlangan, filtrlangan so'rovlar uchun yangi FaceIndex qaytaradi."""
    if students_qs is not None:
        return FaceIndex.from_queryset(
            students_qs=students_qs,
            include_teachers=include_teachers,
            include_students=include_students,
        )

    version = _get_version()
    cache_key = (bool(include_students), bool(include_teachers), version)
    with _INDEX_LOCK:
        cached = _MEM_CACHE.get(cache_key)
        if cached is not None:
            return cached

    index = FaceIndex.from_queryset(
        students_qs=None,
        include_teachers=include_teachers,
        include_students=include_students,
    )
    with _INDEX_LOCK:
        # Eski versiyalarni xotirada ushlab qolmaslik uchun versiya o'zgarganlarini tozalaymiz
        stale_keys = [k for k in _MEM_CACHE if k[2] != version]
        for k in stale_keys:
            _MEM_CACHE.pop(k, None)
        _MEM_CACHE[cache_key] = index
    return index


def connect_invalidation_signals():
    global _SIGNALS_CONNECTED
    if _SIGNALS_CONNECTED:
        return
    User = get_user_model()
    for model in (Student, Teacher, Guruh, User):
        post_save.connect(invalidate_face_index, sender=model, weak=False)
        post_delete.connect(invalidate_face_index, sender=model, weak=False)
    _SIGNALS_CONNECTED = True
