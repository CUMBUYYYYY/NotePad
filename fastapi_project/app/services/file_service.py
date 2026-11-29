"""Store uploads and serve untrusted files without an executable web origin."""
from pathlib import Path
import secrets

from fastapi import HTTPException, UploadFile
from fastapi.responses import FileResponse

from app.core.config import settings

UPLOAD_EXTENSIONS = {
    'image/jpeg': '.jpg',
    'image/png': '.png',
    'image/gif': '.gif',
    'image/webp': '.webp',
    'application/pdf': '.pdf',
    'text/plain': '.txt',
}
ALLOWED_UPLOAD_TYPES = set(UPLOAD_EXTENSIONS)


def store_upload(upload: UploadFile, event_id: int | None = None, images_only: bool = False) -> str:
    content_type = (upload.content_type or '').lower()
    if content_type not in UPLOAD_EXTENSIONS or (images_only and not content_type.startswith('image/')):
        raise HTTPException(status_code=415, detail='Unsupported file type')
    data = upload.file.read(settings.MAX_CONTENT_LENGTH + 1)
    if len(data) > settings.MAX_CONTENT_LENGTH:
        raise HTTPException(status_code=413, detail='File is too large')
    # Client filenames never determine the stored suffix or overwrite another upload.
    name = f'{event_id or "upload"}_{secrets.token_hex(16)}{UPLOAD_EXTENSIONS[content_type]}'
    root = Path(settings.APP_UPLOAD_FOLDER)
    root.mkdir(parents=True, exist_ok=True)
    (root / name).write_bytes(data)
    return name


def raster_media_type(path: Path) -> str | None:
    with path.open('rb') as file:
        header = file.read(32)
    if header.startswith(b'\x89PNG\r\n\x1a\n'):
        return 'image/png'
    if header.startswith(b'\xff\xd8\xff'):
        return 'image/jpeg'
    if header.startswith((b'GIF87a', b'GIF89a')):
        return 'image/gif'
    if header[:4] == b'RIFF' and header[8:12] == b'WEBP':
        return 'image/webp'
    return None


def attachment_response(folder: Path, stored_name: str, download_name: str) -> FileResponse:
    root = folder.resolve()
    path = (root / Path(stored_name).name).resolve()
    if not path.is_relative_to(root) or not path.is_file():
        raise HTTPException(status_code=404, detail='File not found')
    # Neither filename suffix nor client Content-Type is trustworthy, including
    # for legacy uploads. Only raster formats can be rendered on this origin.
    media_type = raster_media_type(path)
    headers = {
        'X-Content-Type-Options': 'nosniff',
        'Content-Security-Policy': "sandbox; default-src 'none'; base-uri 'none'",
        'Cross-Origin-Resource-Policy': 'same-origin',
        'Cache-Control': 'private, no-store',
    }
    if media_type:
        return FileResponse(path, media_type=media_type, headers={**headers, 'Content-Disposition': 'inline'})
    filename = Path(download_name.replace('\\', '/')).name or 'download'
    return FileResponse(path, media_type='application/octet-stream', filename=filename,
                        content_disposition_type='attachment', headers=headers)
