import base64
import re
import struct

from app.db.models import Comment, Event
from app.services.collaboration import create_group, join_group

PNG = base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/lS8AAAAASUVORK5CYII=')


def csrf(client):
    response = client.get('/profile')
    assert response.status_code == 200
    return re.search(r'name="csrf_token" value="([^"]+)"', response.text)[1]


def test_header_shows_uploaded_avatar_and_file_is_accessible(authenticated_client, db_session, users, tmp_path):
    client = authenticated_client
    response = client.post('/profile', data={'csrf_token': csrf(client)}, files={'avatar': ('photo.png', PNG, 'image/png')})
    assert response.status_code == 200
    filename = db_session.get(type(users[0]), users[0].id).avatar
    assert (tmp_path / 'avatars' / filename).read_bytes() == PNG
    page = client.get('/calendar/2026/11').text
    header = re.search(r'<header class="site-header">.*?</header>', page, re.S)[0]
    assert f'/avatars/{filename}' in header
    assert 'person-avatar' in header
    response = client.get(f'/avatars/{filename}')
    assert response.status_code == 200 and response.content == PNG
    assert response.headers['content-type'].startswith('image/png')


def test_repeated_filename_does_not_overwrite_avatars(authenticated_client, db_session, users, tmp_path):
    client = authenticated_client
    filenames = []
    for name in ('alice', 'bob', 'alice'):
        assert client.post('/login', data={'username': name, 'password': 'test-password'}, follow_redirects=False).status_code == 303
        assert client.post('/profile', data={'csrf_token': csrf(client)}, files={'avatar': ('same-name.png', PNG, 'image/png')}).status_code == 200
        user = next(user for user in users if user.username == name)
        filenames.append(user.avatar)
    assert len(set(filenames)) == 3
    assert all((tmp_path / 'avatars' / name).read_bytes() == PNG for name in filenames)


def test_participant_and_comment_author_avatars(authenticated_client, db_session, users, tmp_path):
    client = authenticated_client
    group = create_group(db_session, users[0].id, 'Команда')
    join_group(db_session, users[1].id, group.invite_code)
    avatar_dir = tmp_path / 'avatars'
    avatar_dir.mkdir()
    for user in users[:2]:
        user.avatar = f'{user.username}.png'
        (avatar_dir / user.avatar).write_bytes(PNG)
    event = Event(title='Обучение', event_date='2026-11-30', user_id=users[0].id, group_id=group.id)
    db_session.add(event)
    db_session.flush()
    db_session.add(Comment(event_id=event.id, user_id=users[1].id, body='Участвую'))
    db_session.commit()
    page = client.get('/groups').text
    assert '/avatars/alice.png' in page and '/avatars/bob.png' in page
    page = client.get(f'/event/{event.id}').text
    assert '/avatars/alice.png' in page
    comments_page = client.get(f'/event/{event.id}/comments').text
    assert '/avatars/bob.png' in comments_page


def test_header_without_avatar_uses_initial(authenticated_client):
    header = re.search(r'<header class="site-header">.*?</header>', authenticated_client.get('/calendar/2026/11').text, re.S)[0]
    assert 'person-avatar' in header
    assert '<span>A</span>' in header
    assert '<img' not in header


def test_favicon_is_public_valid_ico_with_six_sizes(client):
    response = client.get('/favicon.ico')
    assert response.status_code == 200
    assert response.headers['content-type'] == 'image/vnd.microsoft.icon'
    data = response.content
    assert struct.unpack('<HHH', data[:6]) == (0, 1, 6)
    for index, size in enumerate((16, 32, 48, 64, 128, 256)):
        width, height, _, _, _, _, length, offset = struct.unpack_from('<BBBBHHII', data, 6 + 16 * index)
        assert (width or 256) == size and (height or 256) == size
        assert data[offset:offset + 8] == b'\x89PNG\r\n\x1a\n'
        assert offset + length <= len(data)
    assert client.get('/static/favicon.svg').status_code == 200
    assert '/favicon.ico?v=1' in client.get('/login').text
    assert '/static/favicon.svg?v=1' in client.get('/login').text
