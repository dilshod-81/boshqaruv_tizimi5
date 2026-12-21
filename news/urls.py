from django.urls import path

from . import views

urlpatterns = [
    # kiosk (login kerak emas)
    path("", views.KioskView.as_view(), name="kiosk"),
    path("checkin/", views.CheckinView.as_view(), name="checkin"),
    path("kiosk/presence/", views.KioskPresenceView.as_view(), name="kiosk_presence"),
    path("kiosk/config/", views.KioskConfigView.as_view(), name="kiosk_config"),

    # ustoz/admin uchun video davomat (kamera + video fayl)
    path("video-attendance/", views.VideoAttendanceView.as_view(), name="video_attendance"),
    path("video-attendance/process/", views.VideoAttendanceBatchView.as_view(), name="video_attendance_process"),

    # yuz kiritish (staff yoki ustoz o'z o'quvchisi uchun)
    path("enroll/<int:student_id>/", views.EnrollPageView.as_view(), name="enroll"),
    path("enroll/<int:student_id>/save/", views.SaveFaceView.as_view(), name="save_face"),
    path("enroll/teacher/<int:teacher_id>/", views.TeacherEnrollPageView.as_view(), name="enroll_teacher"),
    path("enroll/teacher/<int:teacher_id>/save/", views.SaveTeacherFaceView.as_view(), name="save_teacher_face"),
    path("face-login/", views.FaceLoginPageView.as_view(), name="face_login"),

    # dars jadvali (hamma uchun ochiq, guruhlar va o'qituvchilar)
    path("timetable/", views.TimetableView.as_view(), name="timetable"),
    path("timetable/pdf/", views.TimetablePdfView.as_view(), name="timetable_pdf"),

    # ustoz profili va dars mavzulari
    path("profile/", views.TeacherProfileView.as_view(), name="profile"),
    path("profile/edit/", views.TeacherSelfEditView.as_view(), name="teacher_edit"),
    path("schedule/add/", views.ScheduleCreateView.as_view(), name="schedule_add"),
    path("schedule/<int:pk>/delete/", views.ScheduleDeleteView.as_view(), name="schedule_delete"),
    path("lessons/save/", views.LessonSaveView.as_view(), name="lesson_save"),
    path("lessons/<int:pk>/delete/", views.LessonDeleteView.as_view(), name="lesson_delete"),

    # guruhlar va o'quvchilarni boshqarish
    path("groups/", views.GroupsView.as_view(), name="groups"),
    path("groups/export/", views.GroupRosterExportView.as_view(), name="group_export"),
    path("groups/create/", views.GroupCreateView.as_view(), name="group_create"),
    path("groups/<int:pk>/rename/", views.GroupRenameView.as_view(), name="group_rename"),
    path("groups/<int:pk>/delete/", views.GroupDeleteView.as_view(), name="group_delete"),
    path("students/add/", views.StudentCreateView.as_view(), name="student_add"),
    path("students/assign/", views.StudentAssignView.as_view(), name="student_assign"),
    path("students/<int:pk>/", views.StudentDetailView.as_view(), name="student_detail"),
    path("students/<int:pk>/edit/", views.StudentUpdateView.as_view(), name="student_edit"),
    path("students/<int:pk>/delete/", views.StudentDeleteView.as_view(), name="student_delete"),
    path("students/<int:pk>/excuse/", views.ExcuseToggleView.as_view(), name="excuse_toggle"),

    # bir kunlik ro'yxatlar
    path("present/", views.PresentListView.as_view(), name="present_list"),
    path("absent/", views.AbsentListView.as_view(), name="absent_list"),
    path("board/", views.BoardView.as_view(), name="board"),
    path("locate/", views.StudentLocateView.as_view(), name="locate"),
    path("report/", views.ReportView.as_view(), name="report"),

    # PDF hisobotlar
    path("daily-pdf/", views.DailyPdfView.as_view(), name="daily_pdf"),
    path("weekly-pdf/", views.WeeklyPdfView.as_view(), name="weekly_pdf"),
    path("semester-pdf/", views.SemesterPdfView.as_view(), name="semester_pdf"),
]