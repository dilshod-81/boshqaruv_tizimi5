def is_teacher(user):
    """Ustoz profili bor va faol foydalanuvchi."""
    return (
        user.is_authenticated
        and hasattr(user, "teacher_profile")
        and user.teacher_profile.is_active
    )
