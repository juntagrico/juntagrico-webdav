from datetime import datetime, timezone

import requests
from django.urls import reverse

from juntagrico_webdav.models import WebdavServer

from . import PASSWORD, JuntagricoWebdavTestCase


def list_url(server, path=None):
    if path is None:
        return reverse('webdav:list', args=[server.id])
    return reverse('webdav:list', args=[server.id, path])


def file_url(server, path):
    return reverse('webdav:get-file', args=[server.id, path])


class ListTests(JuntagricoWebdavTestCase):
    def names(self, response):
        return [e.name for e in response.context['files']]

    def test_list_root(self):
        response = self.assertGet(list_url(self.user_server))
        # folders first, then files sorted by name. Nothing outside the configured folder
        self.assertEqual(self.names(response), ['empty', 'Sub Folder', 'a.txt', 'b.pdf', 'page.html'])
        self.assertContains(response, file_url(self.user_server, 'a.txt'))
        self.assertContains(response, list_url(self.user_server, 'Sub Folder'))
        self.assertNotContains(response, 'secret.txt')

    def test_request_options(self):
        self.assertGet(list_url(self.user_server))
        call = self.webdav.calls[-1]
        self.assertEqual(call['method'], 'PROPFIND')
        self.assertEqual(call['url'], 'https://dav.example.org/remote.php/dav/files/user/docs/')
        self.assertEqual(call['headers']['Depth'], '1')
        self.assertEqual(call['auth'], ('user', PASSWORD))
        self.assertTrue(call['verify'])
        self.assertIsNotNone(call['timeout'])
        self.assertEqual(len(self.webdav.calls), 1)

    def test_timeout_setting(self):
        with self.settings(JUNTAGRICO_WEBDAV_TIMEOUT=3):
            self.assertGet(list_url(self.user_server))
        self.assertEqual(self.webdav.calls[-1]['timeout'], 3)

    def test_sort_desc(self):
        self.user_server.sortby = WebdavServer.SortOrder.BY_NAME_DESC
        self.user_server.save()
        response = self.assertGet(list_url(self.user_server))
        self.assertEqual(self.names(response), ['Sub Folder', 'empty', 'page.html', 'b.pdf', 'a.txt'])

    def test_sort_by_date(self):
        self.webdav.dates = {
            'docs/a.txt': datetime(2024, 3, 1, 12, tzinfo=timezone.utc),
            'docs/b.pdf': datetime(2024, 1, 1, 12, tzinfo=timezone.utc),
            'docs/page.html': datetime(2024, 2, 1, 12, tzinfo=timezone.utc),
        }
        self.user_server.sortby = WebdavServer.SortOrder.BY_DATE_ASC
        self.user_server.save()
        response = self.assertGet(list_url(self.user_server))
        self.assertEqual(self.names(response), ['empty', 'Sub Folder', 'b.pdf', 'page.html', 'a.txt'])
        self.assertContains(response, '01.03.2024')
        self.user_server.sortby = WebdavServer.SortOrder.BY_DATE_DESC
        self.user_server.save()
        response = self.assertGet(list_url(self.user_server))
        self.assertEqual(self.names(response), ['Sub Folder', 'empty', 'a.txt', 'page.html', 'b.pdf'])

    def test_subfolder(self):
        response = self.assertGet(list_url(self.user_server, 'Sub Folder'))
        self.assertEqual(self.names(response), ['Deeper', 'inner file.txt'])
        self.assertEqual(self.webdav.calls[-1]['url'],
                         'https://dav.example.org/remote.php/dav/files/user/docs/Sub%20Folder/')
        # breadcrumb and link back
        self.assertEqual(response.context['breadcrumbs'], [{'name': 'Sub Folder', 'path': 'Sub Folder'}])
        self.assertEqual(response.context['parent_path'], '')
        self.assertContains(response, f'href="{list_url(self.user_server)}"')
        self.assertContains(response, list_url(self.user_server, 'Sub Folder/Deeper'))
        self.assertContains(response, file_url(self.user_server, 'Sub Folder/inner file.txt'))

    def test_nested_subfolder(self):
        response = self.assertGet(list_url(self.user_server, 'Sub Folder/Deeper'))
        self.assertEqual(self.names(response), ['deep.txt'])
        self.assertEqual([c['name'] for c in response.context['breadcrumbs']], ['Sub Folder', 'Deeper'])
        self.assertContains(response, f'href="{list_url(self.user_server, "Sub Folder")}"')

    def test_empty_subfolder(self):
        response = self.assertGet(list_url(self.user_server, 'empty'))
        self.assertEqual(self.names(response), [])

    def test_missing_subfolder(self):
        self.assertGet(list_url(self.user_server, 'nope'), 404)

    def test_list_file_as_folder(self):
        self.assertGet(list_url(self.user_server, 'a.txt'), 404)

    def test_subfolders_disabled(self):
        self.user_server.show_subfolders = False
        self.user_server.save()
        response = self.assertGet(list_url(self.user_server))
        self.assertEqual(self.names(response), ['a.txt', 'b.pdf', 'page.html'])
        self.assertGet(list_url(self.user_server, 'Sub Folder'), 404)
        self.assertGet(file_url(self.user_server, 'Sub Folder/inner file.txt'), 404)
        # files on top level still work
        self.assertGet(file_url(self.user_server, 'a.txt'))

    def test_ignores_foreign_hrefs(self):
        self.webdav.extra_entries = [
            self.webdav._propentry('secret.txt', b'x'),  # outside of configured folder
            self.webdav._propentry('docs/Sub Folder/Deeper', None),  # not a direct child
            '<d:response><d:href>/remote.php/dav/files/user/docs/..%2Fsecret.txt</d:href></d:response>',
            '<d:response><d:href>/remote.php/dav/files/user/docs/x/../../secret2.txt</d:href></d:response>',
            '<d:response><d:href></d:href></d:response>',
        ]
        response = self.assertGet(list_url(self.user_server))
        self.assertEqual(self.names(response), ['empty', 'Sub Folder', 'a.txt', 'b.pdf', 'page.html'])

    def test_absolute_hrefs(self):
        """some servers return absolute urls as href"""
        entry = self.webdav._propentry('docs/a.txt', b'x').replace(
            '<d:href>', '<d:href>https://dav.example.org')
        self.webdav.extra_entries = [entry.replace('a.txt', 'absolute.txt')]
        response = self.assertGet(list_url(self.user_server))
        self.assertIn('absolute.txt', self.names(response))


class DownloadTests(JuntagricoWebdavTestCase):
    def test_download(self):
        response = self.assertGet(file_url(self.user_server, 'a.txt'))
        self.assertEqual(b''.join(response.streaming_content), b'hello a')
        self.assertEqual(response['Content-Type'], 'text/plain')
        self.assertEqual(response['Content-Length'], '7')
        self.assertEqual(response['X-Content-Type-Options'], 'nosniff')
        self.assertTrue(response['Content-Disposition'].startswith('inline'))
        call = self.webdav.calls[-1]
        self.assertEqual(call['method'], 'GET')
        self.assertTrue(call['stream'])
        self.assertTrue(call['verify'])
        self.assertIsNotNone(call['timeout'])

    def test_download_from_subfolder(self):
        response = self.assertGet(file_url(self.user_server, 'Sub Folder/Deeper/deep.txt'))
        self.assertEqual(b''.join(response.streaming_content), b'deep')
        self.assertEqual(self.webdav.calls[-1]['url'],
                         'https://dav.example.org/remote.php/dav/files/user/docs/Sub%20Folder/Deeper/deep.txt')

    def test_html_is_not_rendered_inline(self):
        response = self.assertGet(file_url(self.user_server, 'page.html'))
        self.assertTrue(response['Content-Disposition'].startswith('attachment'))
        self.assertIn('page.html', response['Content-Disposition'])

    def test_missing_file(self):
        self.assertGet(file_url(self.user_server, 'missing.txt'), 404)

    def test_xml_error_document(self):
        self.webdav.items['docs/error.xml'] = (b'<error/>', 'application/xml')
        self.assertGet(file_url(self.user_server, 'error.xml'), 404)

    def test_server_error(self):
        self.set_error(status=500)
        response = self.assertGet(file_url(self.user_server, 'a.txt'), 502)
        self.assertContains(response, '500', status_code=502)


class TraversalTests(JuntagricoWebdavTestCase):
    """Nothing outside of the configured folder may ever be requested."""

    attempts = [
        '..', '../secret.txt', 'Sub Folder/../../secret.txt', '.', './a.txt',
        '%2e%2e', '%2e%2e/secret.txt', '%252e%252e/secret.txt', '%25252e%25252e/secret.txt',
        '..%2fsecret.txt', '..%252fsecret.txt', '..%5csecret.txt', '..\\secret.txt',
        'Sub Folder//inner file.txt', 'a.txt%00.pdf', 'a\x00.txt',
        '%2fetc%2fpasswd', '%252fetc%252fpasswd',
    ]

    def assert_rejected(self, url):
        response = self.client.get(url)
        self.assertIn(response.status_code, (301, 404), msg=url)
        self.assertNotIn(b'outside of configured folder', b''.join(getattr(response, 'streaming_content', [])))

    def test_traversal(self):
        self.client.force_login(self.member2.user)
        base_list = list_url(self.user_server)
        base_file = file_url(self.user_server, 'x')[:-2]
        for attempt in self.attempts:
            with self.subTest(attempt=attempt):
                self.assert_rejected(f'{base_list}{attempt}/')
                self.assert_rejected(f'{base_file}{attempt}/')
        # absolute paths
        self.assert_rejected(f'{base_list}/secret.txt/')
        self.assert_rejected(f'{base_file}/secret.txt/')
        # no request has left the configured folder
        for call in self.webdav.calls:
            self.assertTrue(call['url'].startswith('https://dav.example.org/remote.php/dav/files/user/docs/'),
                            call['url'])
            self.assertNotIn('secret', call['url'])


class PermissionTests(JuntagricoWebdavTestCase):
    def test_anonymous(self):
        for url in (list_url(self.user_server), list_url(self.user_server, 'Sub Folder'),
                    file_url(self.user_server, 'a.txt')):
            response = self.client.get(url)
            self.assertEqual(response.status_code, 302)
            self.assertIn('login', response.url)
        self.assertEqual(self.webdav.calls, [])

    def test_member_on_admin_server(self):
        for url in (list_url(self.admin_server), list_url(self.admin_server, 'Sub Folder'),
                    file_url(self.admin_server, 'a.txt'), file_url(self.admin_server, 'Sub Folder/inner file.txt')):
            self.assertGet(url, 302)
        self.assertEqual(self.webdav.calls, [])

    def test_admin_on_admin_server(self):
        self.assertGet(list_url(self.admin_server), member=self.admin)
        self.assertGet(list_url(self.admin_server, 'Sub Folder'), member=self.admin)
        self.assertGet(file_url(self.admin_server, 'Sub Folder/inner file.txt'), member=self.admin)

    def test_inactive_server(self):
        self.user_server.active = False
        self.user_server.save()
        self.assertGet(list_url(self.user_server), 404)
        self.assertGet(file_url(self.user_server, 'a.txt'), 404)
        self.assertGet(list_url(self.user_server), 404, member=self.admin)
        self.assertEqual(self.webdav.calls, [])

    def test_unknown_server(self):
        self.assertGet(reverse('webdav:list', args=[9999]), 404)

    def test_menu(self):
        response = self.assertGet(reverse('home'))
        self.assertContains(response, list_url(self.user_server))
        self.assertNotContains(response, list_url(self.admin_server))
        response = self.assertGet(reverse('home'), member=self.admin)
        self.assertContains(response, list_url(self.admin_server))


class ErrorHandlingTests(JuntagricoWebdavTestCase):
    """Server errors are shown as message without leaking credentials"""

    def assert_error(self, text, url=None):
        with self.assertLogs('juntagrico_webdav', level='WARNING') as logs:
            response = self.assertGet(url or list_url(self.user_server))
        self.assertContains(response, text)
        self.assertNotContains(response, PASSWORD)
        self.assertNotContains(response, 'dav.example.org')
        for line in logs.output:
            self.assertNotIn(PASSWORD, line)
            self.assertNotIn('dav.example.org', line)
        return response

    def test_connection_error(self):
        self.set_error(requests.ConnectionError(f'https://user:{PASSWORD}@dav.example.org/ refused'))
        self.assert_error('nicht erreichbar')

    def test_timeout(self):
        self.set_error(requests.ConnectTimeout(f'https://user:{PASSWORD}@dav.example.org/ timed out'))
        self.assert_error('Zeitüberschreitung')

    def test_read_timeout_in_subfolder(self):
        self.set_error(requests.ReadTimeout('read timed out'))
        response = self.assert_error('Zeitüberschreitung', list_url(self.user_server, 'Sub Folder'))
        # breadcrumb still allows to go back
        self.assertContains(response, f'href="{list_url(self.user_server)}"')

    def test_401(self):
        self.set_error(status=401)
        self.assert_error('Zugriff verweigert (401)')

    def test_403(self):
        self.set_error(status=403)
        self.assert_error('Zugriff verweigert (403)')

    def test_500(self):
        self.set_error(status=500)
        self.assert_error('Fehler zurückgegeben: 500')

    def test_root_404(self):
        self.set_error(status=404)
        response = self.assertGet(list_url(self.user_server))
        self.assertContains(response, 'nicht gefunden')

    def test_invalid_xml(self):
        def respond(session, method, url, **kwargs):
            return self.webdav._response(207, b'Not XML content at all')
        self.mock_request.side_effect = respond
        response = self.assertGet(list_url(self.user_server))
        self.assertContains(response, 'ungültige Antwort')

    def test_download_connection_error(self):
        self.set_error(requests.ConnectionError(f'https://user:{PASSWORD}@dav.example.org/ refused'))
        with self.assertLogs('juntagrico_webdav', level='WARNING'):
            response = self.assertGet(file_url(self.user_server, 'a.txt'), 502)
        self.assertNotContains(response, PASSWORD, status_code=502)
