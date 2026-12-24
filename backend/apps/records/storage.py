from django.conf import settings
from django.core.files.storage import FileSystemStorage


def storage() -> FileSystemStorage:
    """Carpeta de adjuntos cifrados (MONALI_ADJUNTOS_DIR). Se crea al pedirla: así las pruebas
    pueden cambiar la carpeta con override_settings."""
    return FileSystemStorage(location=settings.ADJUNTOS_DIR)
