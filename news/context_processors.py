from .models import Author


def site_authors(request):
    """Saytning pastki qismidagi "Mualliflar" (base.html) uchun."""
    return {"site_authors": Author.objects.filter(is_visible=True)}
