"""Regression coverage for executable content disguised as an attachment."""
import base64
import re

import pytest

from app.db.models import Event, File

HTML = b'<!doctype html><script>alert(document.cookie)</script>'
PNG = base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/lS8AAAAASUVORK5CYII=')


def assert_download(response, content):
    assert response.status_code == 200
    assert response.content == content
    assert response.headers['content-type'] == 'application/octet-stream'
    assert response.headers['content-disposition'].startswith('attachment;')
    assert response.headers['x-content-type-options'] == 'nosniff'
    assert "sandbox; default-src 'none'" in response.headers['content-security-policy']
    assert response.headers['cache-control'] == 'private, no-store'


@pytest.mark.parametrize('route', ['/add_event', '/api/v1/events/'])
@pytest.mark.parametrize('mime,suffix', [('text/plain', '.txt'), ('image/png', '.png')])
def test_disguised_html_upload_downloads(route, mime, suffix, authenticated_client, db_session):
    client = authenticated_client
    page = client.get('/events/create')
    token = re.search(r'name="csrf_token" value="([^"]+)"', page.text)[1]
    data = {'title': 'Attachment test', 'event_date': '2026-11-30T15:00', 'category': 'work', 'csrf_token': token}
    response = client.post(route, data=data, files={'files': ('attack.html', HTML, mime)}, follow_redirects=False)
    assert response.status_code in (200, 201, 303)
    record = db_session.query(File).one()
    assert record.stored_name.endswith(suffix)
    assert_download(client.get(f'/uploads/{record.stored_name}'), HTML)


@pytest.mark.parametrize('filename,content,mime', [
    ('legacy.html', HTML, 'text/plain'),
    ('fake.png', HTML, 'image/png'),
    ('drawing.svg', b'<svg xmlns="http://www.w3.org/2000/svg" onload="alert(1)"/>', 'image/svg+xml'),
    ('document.pdf', b'%PDF-1.7 test', 'application/pdf'),
])
def test_legacy_attachments_download(filename, content, mime, authenticated_client, db_session, users, tmp_path):
    event = Event(title='Legacy', event_date='2026-11-30', user_id=users[0].id)
    db_session.add(event)
    db_session.flush()
    db_session.add(File(event_id=event.id, original_name=filename, stored_name=filename, file_type=mime))
    db_session.commit()
    (tmp_path / filename).write_bytes(content)
    assert_download(authenticated_client.get(f'/uploads/{filename}'), content)
    authenticated_client.post('/logout')
    authenticated_client.post('/login', data={'username': users[1].username, 'password': 'test-password'})
    assert authenticated_client.get(f'/uploads/{filename}').status_code == 404


def test_legacy_avatar_content_is_checked(authenticated_client, tmp_path):
    folder = tmp_path / 'avatars'
    folder.mkdir()
    (folder / 'fake.png').write_bytes(HTML)
    (folder / 'photo.html').write_bytes(PNG)
    assert_download(authenticated_client.get('/avatars/fake.png'), HTML)
    response = authenticated_client.get('/avatars/photo.html')
    assert response.status_code == 200
    assert response.content == PNG
    assert response.headers['content-type'] == 'image/png'
    assert response.headers['content-disposition'] == 'inline'
    assert response.headers['x-content-type-options'] == 'nosniff'
