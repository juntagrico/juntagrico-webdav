"""
In-memory WebDAV server for tests. Patches `requests.Session.request`, so no network is used.
"""
import io
from datetime import datetime, timezone
from email.utils import format_datetime
from urllib.parse import quote, unquote, urlsplit
from xml.sax.saxutils import escape

import requests

BASE_URL = 'https://dav.example.org/remote.php/dav/files/user'


class FakeWebdav:
    def __init__(self, files, base_path='/remote.php/dav/files/user', extra_entries=None):
        """
        :param files: dict mapping paths (relative to base_path, without leading slash) to
                      either bytes (a file), a tuple (bytes, content_type) or None (a folder).
                      Parent folders are created implicitly.
        :param extra_entries: additional raw hrefs injected into every PROPFIND response
        """
        self.base_path = base_path
        self.items = {'': None}
        self.extra_entries = extra_entries or []
        for path, content in files.items():
            parts = path.strip('/').split('/')
            for i in range(1, len(parts)):
                self.items.setdefault('/'.join(parts[:i]), None)
            self.items[path.strip('/')] = content
        self.calls = []
        self.dates = {}

    def _relative(self, url):
        path = unquote(urlsplit(url).path)
        if not path.startswith(self.base_path):
            return None
        return path[len(self.base_path):].strip('/')

    def _response(self, status, content=b'', headers=None):
        response = requests.Response()
        response.status_code = status
        response.raw = io.BytesIO(content)
        response.headers.update(headers or {})
        return response

    def _propentry(self, rel, content):
        href = quote(self.base_path + ('/' + rel if rel else '') + ('/' if content is None else ''))
        if content is None:
            props = '<d:resourcetype><d:collection/></d:resourcetype>'
        else:
            data = content[0] if isinstance(content, tuple) else content
            props = f'<d:resourcetype/><d:getcontentlength>{len(data)}</d:getcontentlength>'
        modified = format_datetime(self.modified(rel), usegmt=True)
        return (f'<d:response><d:href>{escape(href)}</d:href><d:propstat><d:prop>{props}'
                f'<d:getlastmodified>{modified}</d:getlastmodified>'
                f'</d:prop><d:status>HTTP/1.1 200 OK</d:status></d:propstat></d:response>')

    def modified(self, rel):
        return self.dates.get(rel, datetime(2024, 1, 1, 12, 0, tzinfo=timezone.utc))

    def handle(self, session, method, url, **kwargs):
        self.calls.append({'method': method, 'url': url, 'auth': session.auth, **kwargs})
        rel = self._relative(url)
        if rel is None or rel not in self.items:
            return self._response(404, b'Not Found')
        content = self.items[rel]
        if method == 'PROPFIND':
            entries = [self._propentry(rel, content)]
            if content is None:
                prefix = rel + '/' if rel else ''
                for other, other_content in self.items.items():
                    if other.startswith(prefix) and other != rel and '/' not in other[len(prefix):]:
                        entries.append(self._propentry(other, other_content))
                entries.extend(self.extra_entries)
            body = '<?xml version="1.0"?><d:multistatus xmlns:d="DAV:">' + ''.join(entries) + '</d:multistatus>'
            return self._response(207, body.encode(), {'Content-Type': 'application/xml; charset=utf-8'})
        if method == 'GET':
            if content is None:
                return self._response(200, b'<html>folder</html>', {'Content-Type': 'text/html'})
            data, content_type = content if isinstance(content, tuple) else (content, 'application/octet-stream')
            return self._response(200, data, {'Content-Type': content_type, 'Content-Length': str(len(data))})
        return self._response(405)
