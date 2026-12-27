from fastapi import Request
from mtt_core.storage import Storage


def get_storage(request: Request) -> Storage:
    return request.app.state.storage


# Firmas mágicas de los formatos aceptados (validación del tipo real, §13.1)
def sniff_audio_mime(head: bytes) -> str | None:
    if head.startswith(b"ID3") or (len(head) > 1 and head[0] == 0xFF and head[1] & 0xE0 == 0xE0):
        return "audio/mpeg"
    if head.startswith(b"RIFF") and head[8:12] == b"WAVE":
        return "audio/wav"
    if head.startswith(b"fLaC"):
        return "audio/flac"
    return None
