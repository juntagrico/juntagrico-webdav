from django.test import SimpleTestCase

from juntagrico_webdav.client import InvalidPath, WebdavClient, clean_subpath
from juntagrico_webdav.models import WebdavServer


class CleanSubpathTests(SimpleTestCase):
    def test_valid(self):
        self.assertEqual(clean_subpath(''), ())
        self.assertEqual(clean_subpath('a'), ('a',))
        self.assertEqual(clean_subpath('Sub Folder/file (1).pdf'), ('Sub Folder', 'file (1).pdf'))
        self.assertEqual(clean_subpath('..hidden/a..b'), ('..hidden', 'a..b'))
        self.assertEqual(clean_subpath('100%'), ('100%',))

    def test_invalid(self):
        for path in ('/a', '..', 'a/..', 'a/../b', '.', 'a//b', 'a/', '%2e%2e', '%252E%252E', 'a%2fb',
                     'a%5cb', 'a\\b', 'a\x00', 'a\nb', '%' + '25' * 10 + '2e'):
            with self.subTest(path=path), self.assertRaises(InvalidPath):
                clean_subpath(path)


class UrlTests(SimpleTestCase):
    def make_client(self, url, path):
        return WebdavClient(WebdavServer(url=url, path=path, username='', password=''))

    def test_url_for(self):
        client = self.make_client('https://example.org/dav/', '/my folder/')
        self.assertEqual(client.url_for(()), 'https://example.org/dav/my%20folder')
        self.assertEqual(client.url_for((), folder=True), 'https://example.org/dav/my%20folder/')
        self.assertEqual(client.url_for(('a b', 'c#?.txt')), 'https://example.org/dav/my%20folder/a%20b/c%23%3F.txt')

    def test_already_quoted_path(self):
        client = self.make_client('https://example.org/dav', 'my%20folder')
        self.assertEqual(client.url_for(()), 'https://example.org/dav/my%20folder')

    def test_empty_path(self):
        client = self.make_client('https://example.org/dav', '')
        self.assertEqual(client.url_for(('a',)), 'https://example.org/dav/a')

    def test_no_auth_without_credentials(self):
        self.assertIsNone(self.make_client('https://example.org', '').session.auth)
