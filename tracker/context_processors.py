from pathlib import Path
from django.conf import settings


ALLOWED_BG_EXTENSIONS = {'.jpg', '.jpeg', '.png', '.webp', '.gif', '.bmp', '.avif'}


def app_appearance(request):
    bg_dir = Path(settings.MEDIA_ROOT) / 'backgrounds'
    bg_url = ''
    if bg_dir.is_dir():
        candidates = [
            p for p in bg_dir.iterdir()
            if p.is_file() and p.suffix.lower() in ALLOWED_BG_EXTENSIONS
        ]
        if candidates:
            latest = max(candidates, key=lambda p: p.stat().st_mtime_ns)
            bg_url = f'/media/backgrounds/{latest.name}'
    return {'custom_bg_url': bg_url}
