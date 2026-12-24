"""Tipo de un adjunto por su CONTENIDO (firma de los primeros bytes), no por la extensión.

Corre en el cliente antes de cifrar (el servidor solo ve bytes cifrados). Espejo en
frontend/src/records/filetype.ts; spec/filetype-vectors.json comprueba que coinciden.
"""

ALLOWED = {
    "application/pdf": (b"%PDF-", (".pdf",)),
    "image/jpeg": (b"\xff\xd8\xff", (".jpg", ".jpeg")),
    "image/png": (b"\x89PNG\r\n\x1a\n", (".png",)),
}


# Audio de una sesión guardado con su nota (fase 13f). Solo entra por la transcripción:
# el botón de adjuntos sigue aceptando únicamente documentos.
AUDIO = {
    "audio/webm": (b"\x1aE\xdf\xa3", (".webm",)),  # MediaRecorder en Chrome y Firefox
    "audio/ogg": (b"OggS", (".ogg", ".oga", ".opus")),
    "audio/mpeg": (b"ID3", (".mp3",)),
    "audio/wav": (b"RIFF", (".wav",)),  # y "WAVE" en el byte 8
    "audio/mp4": (b"ftyp", (".m4a", ".mp4")),  # en el byte 4; MediaRecorder en Safari
}


class FileTypeError(ValueError):
    pass


# La especificación de PDF admite basura antes de "%PDF-" dentro del primer kilobyte.
HEAD_BYTES = 1024


def sniff(head: bytes) -> str | None:
    if b"%PDF-" in head[:HEAD_BYTES]:
        return "application/pdf"
    return next((mime for mime, (magic, _ext) in ALLOWED.items() if head.startswith(magic)), None)


def sniff_audio(head: bytes) -> str | None:
    if head[4:8] == b"ftyp":
        return "audio/mp4"
    if head.startswith(b"RIFF"):
        return "audio/wav" if head[8:12] == b"WAVE" else None
    return next((mime for mime, (magic, _ext) in AUDIO.items() if head.startswith(magic)), None)


def check(filename: str, head: bytes, audio: bool = False) -> str:
    """Tipo MIME si el contenido es un tipo permitido Y coincide con la extensión.
    Con `audio`, solo audio (el de la transcripción); sin él, solo documentos."""
    table = AUDIO if audio else ALLOWED
    mime = sniff_audio(head) if audio else sniff(head)
    if mime is None:
        raise FileTypeError("tipo_no_permitido")
    if not filename.lower().endswith(table[mime][1]):
        raise FileTypeError("extension_no_coincide")
    return mime
