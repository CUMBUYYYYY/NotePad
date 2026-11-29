"""Renew login sessions for deliberate page navigation and form submissions."""
import time

from starlette.datastructures import Headers
from starlette.types import ASGIApp, Message, Receive, Scope, Send


def is_user_activity(scope: Scope) -> bool:
    method = scope.get('method', '')
    path = scope.get('path', '')
    if method not in ('GET', 'POST'):
        return False
    if path == '/login':
        return method == 'POST'
    headers = Headers(scope=scope)
    if headers.get('x-requested-with', '').lower() == 'xmlhttprequest':
        return False
    if headers.get('sec-fetch-mode') not in (None, 'navigate'):
        return False
    if headers.get('sec-fetch-dest') not in (None, 'document'):
        return False
    return (
        path in ('/', '/summary', '/events', '/events/create', '/groups', '/profile', '/admin/users')
        or path.startswith(('/calendar/', '/day/', '/event/', '/delete_event/', '/groups/'))
    )


class SessionActivityMiddleware:
    # Register inside SessionMiddleware so signed session data is already loaded.
    def __init__(self, app: ASGIApp, timeout_seconds: int = 1800):
        self.app = app
        self.timeout_seconds = timeout_seconds

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope['type'] != 'http':
            await self.app(scope, receive, send)
            return
        session = scope.get('session', {})
        now = time.time()
        if session.get('logged_in') and session.get('user_id'):
            last_activity = session.get('_last_activity')
            if last_activity is None:
                # Existing signed cookies receive a baseline on their first request.
                session['_last_activity'] = now
            elif not isinstance(last_activity, (int, float)) or now - last_activity >= self.timeout_seconds:
                session.clear()

        async def send_with_activity(message: Message) -> None:
            if (message['type'] == 'http.response.start'
                    and 200 <= message['status'] < 400
                    and is_user_activity(scope)):
                current_session = scope.get('session', {})
                if current_session.get('logged_in') and current_session.get('user_id'):
                    current_session['_last_activity'] = time.time()
            await send(message)

        await self.app(scope, receive, send_with_activity)
