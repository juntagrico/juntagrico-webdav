import gzip
import io

import urllib3

from . import JuntagricoWebdavTestCase
from .test_views import file_url, list_url

BILLION_LAUGHS = b'''<?xml version="1.0"?>
<!DOCTYPE lolz [
 <!ENTITY lol "lol">
 <!ENTITY lol2 "&lol;&lol;&lol;&lol;&lol;&lol;&lol;&lol;&lol;&lol;">
 <!ENTITY lol3 "&lol2;&lol2;&lol2;&lol2;&lol2;&lol2;&lol2;&lol2;&lol2;&lol2;">
 <!ENTITY lol4 "&lol3;&lol3;&lol3;&lol3;&lol3;&lol3;&lol3;&lol3;&lol3;&lol3;">
]>
<d:multistatus xmlns:d="DAV:"><d:response><d:href>&lol4;</d:href></d:response></d:multistatus>'''

EXTERNAL_ENTITY = b'''<?xml version="1.0"?>
<!DOCTYPE foo [<!ENTITY xxe SYSTEM "file:///etc/passwd">]>
<d:multistatus xmlns:d="DAV:"><d:response><d:href>/remote.php/dav/files/user/docs/&xxe;</d:href>
<d:propstat><d:prop><d:resourcetype/></d:prop></d:propstat></d:response></d:multistatus>'''

PLAIN_DOCTYPE = b'''<?xml version="1.0"?>
<!DOCTYPE multistatus>
<d:multistatus xmlns:d="DAV:"></d:multistatus>'''


class XmlSecurityTests(JuntagricoWebdavTestCase):
    def respond_with(self, status, content, headers=None):
        def respond(session, method, url, **kwargs):
            self.webdav.calls.append({'method': method, 'url': url, **kwargs})
            return self.webdav._response(status, content, headers)
        self.mock_request.side_effect = respond

    def assert_rejected(self, content, message='ungültige Antwort'):
        self.respond_with(207, content, {'Content-Type': 'application/xml'})
        with self.assertLogs('juntagrico_webdav', level='WARNING'):
            response = self.assertGet(list_url(self.user_server))
        self.assertContains(response, message)
        self.assertNotContains(response, 'lollol')
        self.assertNotContains(response, 'root:')
        return response

    def test_entity_expansion(self):
        self.assert_rejected(BILLION_LAUGHS)

    def test_external_entity(self):
        self.assert_rejected(EXTERNAL_ENTITY)

    def test_any_doctype_rejected(self):
        self.assert_rejected(PLAIN_DOCTYPE)

    def test_response_size_limit(self):
        huge = b'<d:multistatus xmlns:d="DAV:">' + b' ' * 2048 + b'</d:multistatus>'
        with self.settings(JUNTAGRICO_WEBDAV_MAX_LISTING_SIZE=1024):
            self.assert_rejected(huge, 'zu gross')

    def test_errors_not_cached(self):
        self.assert_rejected(BILLION_LAUGHS)
        self.mock_request.side_effect = self.webdav.handle
        response = self.assertGet(list_url(self.user_server))
        self.assertIn('a.txt', [e.name for e in response.context['files']])


class RedirectTests(JuntagricoWebdavTestCase):
    def test_redirects_not_followed(self):
        def respond(session, method, url, **kwargs):
            self.webdav.calls.append({'method': method, 'url': url, **kwargs})
            return self.webdav._response(302, b'', {'Location': 'http://169.254.169.254/latest/meta-data/'})
        self.mock_request.side_effect = respond
        with self.assertLogs('juntagrico_webdav', level='WARNING'):
            response = self.assertGet(list_url(self.user_server))
        self.assertContains(response, '302')
        with self.assertLogs('juntagrico_webdav', level='WARNING'):
            self.assertGet(file_url(self.user_server, 'a.txt'), 502)
        self.assertEqual(len(self.webdav.calls), 2)
        for call in self.webdav.calls:
            self.assertIs(call['allow_redirects'], False)

    def test_all_requests_disable_redirects(self):
        self.assertGet(list_url(self.user_server))
        self.assertGet(file_url(self.user_server, 'a.txt'))
        for call in self.webdav.calls:
            self.assertIs(call['allow_redirects'], False)


class CompressedDownloadTests(JuntagricoWebdavTestCase):
    def test_content_length_not_forwarded_for_compressed_content(self):
        data = b'hello ' * 100
        compressed = gzip.compress(data)

        headers = {'Content-Type': 'text/plain', 'Content-Encoding': 'gzip', 'Content-Length': str(len(compressed))}

        def respond(session, method, url, **kwargs):
            response = self.webdav._response(200, b'', headers)
            # like requests: urllib3 decompresses while streaming
            response.raw = urllib3.HTTPResponse(io.BytesIO(compressed), headers=headers, preload_content=False)
            return response
        self.mock_request.side_effect = respond
        response = self.assertGet(file_url(self.user_server, 'a.txt'))
        self.assertEqual(b''.join(response.streaming_content), data)
        self.assertFalse(response.has_header('Content-Length'))
