from unittest.mock import patch

import requests
from django.core.cache import cache
from django.test import override_settings
from django.urls import reverse

from juntagrico_webdav.client import list_cache_key

from . import PASSWORD, JuntagricoWebdavTestCase
from .test_views import file_url, list_url


@override_settings(CACHES={'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'}})
class CacheTests(JuntagricoWebdavTestCase):
    def propfinds(self):
        return [c for c in self.webdav.calls if c['method'] == 'PROPFIND']

    def names(self, response):
        return [e.name for e in response.context['files']]

    def test_cache_hit(self):
        first = self.assertGet(list_url(self.user_server))
        second = self.assertGet(list_url(self.user_server))
        self.assertEqual(len(self.propfinds()), 1)
        self.assertEqual(self.names(first), self.names(second))
        # cached per server and path
        self.assertGet(list_url(self.user_server, 'Sub Folder'))
        self.assertGet(list_url(self.user_server, 'Sub Folder'))
        self.assertGet(list_url(self.admin_server), member=self.admin)
        self.assertEqual(len(self.propfinds()), 3)

    def test_permissions_checked_on_cache_hit(self):
        self.assertGet(list_url(self.admin_server), member=self.admin)
        self.assertGet(list_url(self.admin_server), 302)

    def test_downloads_not_cached(self):
        self.assertGet(file_url(self.user_server, 'a.txt'))
        self.assertGet(file_url(self.user_server, 'a.txt'))
        self.assertEqual(len([c for c in self.webdav.calls if c['method'] == 'GET']), 2)

    def test_key_contains_no_credentials_or_path(self):
        key = list_cache_key(self.user_server.pk, ('Sub Folder', 'secret name'))
        self.assertNotIn(PASSWORD, key)
        self.assertNotIn('user', key.split(':', 2)[2])
        self.assertNotIn('secret', key)
        self.assertNotIn(' ', key)

    def test_expiry(self):
        with self.settings(JUNTAGRICO_WEBDAV_CACHE_TIMEOUT=60), \
                patch.object(cache, 'set', wraps=cache.set) as cache_set:
            self.assertGet(list_url(self.user_server))
        timeouts = [c.args[2] for c in cache_set.call_args_list if ':list:' in c.args[0]]
        self.assertEqual(timeouts, [60])
        # simulate expiry
        cache.delete(list_cache_key(self.user_server.pk, ()))
        self.assertGet(list_url(self.user_server))
        self.assertEqual(len(self.propfinds()), 2)

    def test_disabled(self):
        with self.settings(JUNTAGRICO_WEBDAV_CACHE_TIMEOUT=0):
            self.assertGet(list_url(self.user_server))
            self.assertGet(list_url(self.user_server))
        self.assertEqual(len(self.propfinds()), 2)

    def test_invalidate_on_save(self):
        self.assertGet(list_url(self.user_server))
        self.assertGet(list_url(self.user_server, 'Sub Folder'))
        self.webdav.items['docs/new.txt'] = b'new'
        response = self.assertGet(list_url(self.user_server))
        self.assertNotIn('new.txt', self.names(response))
        self.user_server.save()
        response = self.assertGet(list_url(self.user_server))
        self.assertIn('new.txt', self.names(response))
        self.assertGet(list_url(self.user_server, 'Sub Folder'))
        self.assertEqual(len(self.propfinds()), 4)
        # other servers are not affected
        self.assertGet(list_url(self.admin_server), member=self.admin)
        self.assertGet(list_url(self.admin_server), member=self.admin)
        self.assertEqual(len(self.propfinds()), 5)

    def test_invalidate_on_delete(self):
        self.assertGet(list_url(self.user_server))
        pk = self.user_server.pk
        old_key = list_cache_key(pk, ())
        self.user_server.delete()
        self.assertNotEqual(list_cache_key(pk, ()), old_key)

    def test_admin_action(self):
        self.assertGet(list_url(self.user_server))
        self.assertPost(reverse('admin:juntagrico_webdav_webdavserver_changelist'), {
            'action': 'reload_listing', '_selected_action': [self.user_server.pk],
        }, 302, member=self.admin)
        self.assertGet(list_url(self.user_server))
        self.assertEqual(len(self.propfinds()), 2)

    def test_refresh_button(self):
        self.assertGet(list_url(self.user_server, 'Sub Folder'), member=self.admin)
        response = self.assertPost(reverse('webdav:refresh', args=[self.user_server.pk]),
                                   {'path': 'Sub Folder'}, 302, member=self.admin)
        self.assertEqual(response.url, list_url(self.user_server, 'Sub Folder'))
        self.assertGet(list_url(self.user_server, 'Sub Folder'), member=self.admin)
        self.assertEqual(len(self.propfinds()), 2)

    def test_refresh_button_visibility_and_permission(self):
        response = self.assertGet(list_url(self.user_server), member=self.admin)
        self.assertContains(response, reverse('webdav:refresh', args=[self.user_server.pk]))
        response = self.assertGet(list_url(self.user_server))
        self.assertNotContains(response, reverse('webdav:refresh', args=[self.user_server.pk]))
        # members can not refresh, GET is not allowed
        self.assertPost(reverse('webdav:refresh', args=[self.user_server.pk]), {}, 302)
        self.assertGet(reverse('webdav:refresh', args=[self.user_server.pk]), 405, member=self.admin)

    def test_refresh_invalid_path(self):
        response = self.assertPost(reverse('webdav:refresh', args=[self.user_server.pk]),
                                   {'path': '../secret'}, 302, member=self.admin)
        self.assertEqual(response.url, list_url(self.user_server))

    def test_errors_not_cached(self):
        self.mock_request.side_effect = requests.ConnectionError('down')
        with self.assertLogs('juntagrico_webdav', level='WARNING'):
            self.assertGet(list_url(self.user_server))
        self.mock_request.side_effect = self.webdav.handle
        response = self.assertGet(list_url(self.user_server))
        self.assertIn('a.txt', self.names(response))

    def test_not_found_not_cached(self):
        self.assertGet(list_url(self.user_server, 'later'), 404)
        self.webdav.items['docs/later'] = None
        self.assertGet(list_url(self.user_server, 'later'))
