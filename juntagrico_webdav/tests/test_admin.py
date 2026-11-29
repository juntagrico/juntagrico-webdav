from django.core.exceptions import ValidationError
from django.urls import reverse

from juntagrico_webdav.admin import WebdavServerForm
from juntagrico_webdav.models import WebdavServer

from . import PASSWORD, JuntagricoWebdavTestCase


class AdminTests(JuntagricoWebdavTestCase):
    def form_data(self, **kwargs):
        data = {
            'name': 'server1', 'menu_title': 'server1', 'type': WebdavServer.USER_SERVER, 'active': 'on',
            'url': 'https://dav.example.org/remote.php/dav/files/user', 'path': 'docs', 'username': 'user',
            'password': '', 'sortby': WebdavServer.SortOrder.BY_NAME_ASC, 'show_subfolders': 'on',
        }
        data.update(kwargs)
        return data

    def test_password_not_shown(self):
        url = reverse('admin:juntagrico_webdav_webdavserver_change', args=[self.user_server.id])
        response = self.assertGet(url, member=self.admin)
        self.assertNotContains(response, PASSWORD)
        self.assertContains(response, 'type="password"')
        response = self.assertGet(reverse('admin:juntagrico_webdav_webdavserver_changelist'), member=self.admin)
        self.assertNotContains(response, PASSWORD)

    def test_keep_password_when_empty(self):
        form = WebdavServerForm(self.form_data(), instance=self.user_server)
        self.assertTrue(form.is_valid(), form.errors)
        form.save()
        self.user_server.refresh_from_db()
        self.assertEqual(self.user_server.password, PASSWORD)

    def test_change_password(self):
        form = WebdavServerForm(self.form_data(password='new'), instance=self.user_server)
        self.assertTrue(form.is_valid(), form.errors)
        form.save()
        self.user_server.refresh_from_db()
        self.assertEqual(self.user_server.password, 'new')

    def test_clear_password(self):
        form = WebdavServerForm(self.form_data(clear_password='on'), instance=self.user_server)
        self.assertTrue(form.is_valid(), form.errors)
        form.save()
        self.user_server.refresh_from_db()
        self.assertEqual(self.user_server.password, '')

    def test_create(self):
        form = WebdavServerForm(self.form_data(password='pw', path='/docs/sub/'))
        self.assertTrue(form.is_valid(), form.errors)
        server = form.save()
        self.assertEqual(server.password, 'pw')
        self.assertEqual(server.path, 'docs/sub')

    def test_invalid_input(self):
        for field, value in [
            ('url', 'ftp://example.org'),
            ('url', 'not a url'),
            ('url', 'https://user:pw@example.org/dav'),
            ('url', 'https://example.org/dav?x=1'),
            ('path', '../other'),
            ('path', 'docs/%2e%2e/other'),
            ('path', 'docs/%252e%252e/other'),
            ('path', 'docs//other'),
            ('path', 'docs\\other'),
            ('path', 'docs#x'),
        ]:
            with self.subTest(field=field, value=value):
                form = WebdavServerForm(self.form_data(**{field: value}), instance=self.user_server)
                self.assertFalse(form.is_valid())
                self.assertIn(field, form.errors)

    def test_model_validation(self):
        server = WebdavServer(name='x', menu_title='x', type=1, sortby=1, url='https://user:pw@example.org')
        with self.assertRaises(ValidationError):
            server.full_clean()
