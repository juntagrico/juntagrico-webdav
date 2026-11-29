from unittest.mock import patch

import requests
from django.core.cache import cache
from juntagrico.tests import JuntagricoTestCase

from juntagrico_webdav.models import WebdavServer
from juntagrico_webdav.tests.fake_webdav import BASE_URL, FakeWebdav

PASSWORD = 'sup3r-s3cret-pw'

DEFAULT_FILES = {
    'docs/b.pdf': (b'%PDF-1.4 b', 'application/pdf'),
    'docs/a.txt': (b'hello a', 'text/plain'),
    'docs/page.html': (b'<script>alert(1)</script>', 'text/html'),
    'docs/Sub Folder/inner file.txt': (b'inner', 'text/plain'),
    'docs/Sub Folder/Deeper/deep.txt': (b'deep', 'text/plain'),
    'docs/empty': None,
    'secret.txt': (b'outside of configured folder', 'text/plain'),
}


class JuntagricoWebdavTestCase(JuntagricoTestCase):
    files = DEFAULT_FILES

    @classmethod
    def setUpTestData(cls):
        # load from fixtures
        cls.load_members()
        cls.default_member = cls.member2
        cls.set_up_server()

    @classmethod
    def set_up_server(cls):
        common = dict(
            url=BASE_URL,
            path='docs',
            username='user',
            password=PASSWORD,
            sortby=WebdavServer.SortOrder.BY_NAME_ASC,
            show_subfolders=True,
        )
        cls.user_server = WebdavServer.objects.create(
            name='server1', menu_title='server1', type=WebdavServer.USER_SERVER, **common)
        cls.admin_server = WebdavServer.objects.create(
            name='server2', menu_title='server2', type=WebdavServer.ADMIN_SERVER, **common)

    def setUp(self):
        super().setUp()
        cache.clear()
        self.addCleanup(cache.clear)
        self.webdav = FakeWebdav(self.files)
        patcher = patch.object(requests.Session, 'request', autospec=True, side_effect=self.webdav.handle)
        self.mock_request = patcher.start()
        self.addCleanup(patcher.stop)

    def set_error(self, exception=None, status=None):
        """make every request to the webdav server fail"""
        if exception is not None:
            self.mock_request.side_effect = exception
        else:
            def respond(session, method, url, **kwargs):
                return self.webdav._response(status, b'error body')
            self.mock_request.side_effect = respond
