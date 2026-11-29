"""
Minimal WebDAV client used by the views.

All requests to the configured server go through :class:`WebdavClient`, which takes care of
* building request URLs that can never leave the configured base folder,
* timeouts and TLS verification,
* translating network and server errors into :class:`WebdavError` without leaking credentials,
* caching folder listings (successful ones only).
"""
import hashlib
import logging
import time
import posixpath
from dataclasses import dataclass
from datetime import datetime
from email.utils import parsedate_to_datetime
from urllib.parse import quote, unquote, urlsplit

import requests
from defusedxml import DefusedXmlException
from defusedxml.ElementTree import ParseError
from defusedxml.ElementTree import fromstring as parse_xml
from django.conf import settings
from django.core.cache import cache
from django.utils.translation import gettext as _

logger = logging.getLogger(__name__)

DEFAULT_TIMEOUT = (5, 30)
DEFAULT_CACHE_TIMEOUT = 300  # seconds
CACHE_PREFIX = 'juntagrico_webdav'
CHUNK_SIZE = 64 * 1024
# maximum size of a PROPFIND response. Protects against memory exhaustion by huge or endless responses
DEFAULT_MAX_LISTING_SIZE = 10 * 1024 * 1024
# maximum number of times a path segment is url-decoded while looking for hidden traversal sequences
MAX_UNQUOTE_ROUNDS = 5

PROPFIND_BODY = (
    '<?xml version="1.0" encoding="utf-8"?>'
    '<d:propfind xmlns:d="DAV:"><d:prop>'
    '<d:resourcetype/><d:getlastmodified/><d:getcontentlength/>'
    '</d:prop></d:propfind>'
)


class InvalidPath(ValueError):
    pass


def cache_timeout():
    """seconds to cache folder listings. 0 or None disables the cache."""
    return getattr(settings, 'JUNTAGRICO_WEBDAV_CACHE_TIMEOUT', DEFAULT_CACHE_TIMEOUT)


def _version_key(server_id):
    return f'{CACHE_PREFIX}:version:{server_id}'


def list_cache_key(server_id, segments):
    """
    cache key of a folder listing. Contains no credentials and no raw path
    (hashed to keep the key short and free of special characters).
    The per server version allows invalidating all folders of a server at once.
    """
    version = cache.get(_version_key(server_id), 0)
    path_hash = hashlib.sha256('/'.join(segments).encode()).hexdigest()
    return f'{CACHE_PREFIX}:list:{server_id}:{version}:{path_hash}'


def invalidate_cache(server_id):
    """invalidate all cached listings of the server"""
    # the version key must outlive the cached listings, so it never expires
    cache.set(_version_key(server_id), time.time_ns(), None)


class WebdavError(Exception):
    """Error with a message that is safe to show to users."""

    def __init__(self, message, status_code=None):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


class WebdavNotFound(WebdavError):
    def __init__(self):
        super().__init__(_('Datei oder Ordner nicht gefunden.'), 404)


def _fully_unquote(segment):
    for _round in range(MAX_UNQUOTE_ROUNDS):
        decoded = unquote(segment)
        if decoded == segment:
            return decoded
        segment = decoded
    raise InvalidPath('too deeply encoded')


def clean_subpath(subpath):
    """
    Validate a path relative to the configured folder and return its segments.

    Rejects anything that could escape the base folder or confuse the server:
    absolute paths, empty, `.` and `..` segments, backslashes and control characters,
    also when they are hidden behind (multiple layers of) url encoding.
    """
    if not subpath:
        return ()
    if subpath.startswith('/'):
        raise InvalidPath('absolute path')
    segments = subpath.split('/')
    for segment in segments:
        decoded = _fully_unquote(segment)
        if decoded in ('', '.', '..'):
            raise InvalidPath('invalid segment')
        if '/' in decoded or '\\' in decoded or any(ord(c) < 32 or ord(c) == 127 for c in decoded):
            raise InvalidPath('invalid character')
    return tuple(segments)


def _parse_date(value):
    if not value:
        return None
    try:
        return parsedate_to_datetime(value.strip())
    except (TypeError, ValueError, IndexError):
        return None


def _parse_int(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


@dataclass
class Entry:
    name: str
    path: str  # path relative to the configured folder, segments separated by '/'
    is_folder: bool
    modified: datetime | None = None
    size: int | None = None


class WebdavClient:
    def __init__(self, server):
        self.server = server
        self.session = requests.Session()
        if server.username or server.password:
            self.session.auth = (server.username, server.password)

    @property
    def timeout(self):
        return getattr(settings, 'JUNTAGRICO_WEBDAV_TIMEOUT', DEFAULT_TIMEOUT)

    def base_url(self):
        base_path = quote(unquote(self.server.path.strip('/')), safe='/')
        url = self.server.url.rstrip('/')
        if base_path:
            url += '/' + base_path
        return url

    def url_for(self, segments, folder=False):
        url = self.base_url()
        if segments:
            url += '/' + '/'.join(quote(segment, safe='') for segment in segments)
        if folder:
            url += '/'
        return url

    @property
    def max_listing_size(self):
        return getattr(settings, 'JUNTAGRICO_WEBDAV_MAX_LISTING_SIZE', DEFAULT_MAX_LISTING_SIZE)

    def _request(self, method, url, **kwargs):
        try:
            # redirects are not followed: they could lead outside of the configured folder or server,
            # e.g. to services in the internal network, whose responses would then be shown to members
            response = self.session.request(
                method, url, timeout=self.timeout, verify=True, allow_redirects=False, **kwargs
            )
        except requests.Timeout as e:
            # never log the exception message or URL: it may contain credentials
            logger.warning('WebDAV server %s: request timed out (%s)', self.server.pk, type(e).__name__)
            raise WebdavError(_('Der WebDAV-Server antwortet nicht (Zeitüberschreitung).')) from None
        except requests.RequestException as e:
            logger.warning('WebDAV server %s: request failed (%s)', self.server.pk, type(e).__name__)
            raise WebdavError(_('Der WebDAV-Server ist nicht erreichbar.')) from None
        if response.status_code == 404:
            response.close()
            raise WebdavNotFound()
        if response.status_code in (401, 403):
            response.close()
            logger.warning('WebDAV server %s: access denied (%s)', self.server.pk, response.status_code)
            raise WebdavError(
                _('Der WebDAV-Server hat den Zugriff verweigert ({}).').format(response.status_code),
                response.status_code,
            )
        if response.status_code not in (200, 207):
            response.close()
            logger.warning('WebDAV server %s: unexpected status %s', self.server.pk, response.status_code)
            raise WebdavError(
                _('WebDAV server hat einen Fehler zurückgegeben: {}').format(response.status_code),
                response.status_code,
            )
        return response

    def list(self, segments=()):
        """
        List the folder at `segments` (relative to the configured folder).
        Raises WebdavNotFound if it does not exist or is not a folder.
        Successful results are cached, errors are not.
        """
        timeout = cache_timeout()
        if not timeout:
            return self._list(segments)
        key = list_cache_key(self.server.pk, segments)
        entries = cache.get(key)
        if entries is None:
            entries = self._list(segments)
            cache.set(key, entries, timeout)
        return entries

    def _list(self, segments):
        url = self.url_for(segments, folder=True)
        response = self._request(
            'PROPFIND', url,
            headers={'Depth': '1', 'Content-Type': 'application/xml; charset=utf-8', 'Accept': '*/*'},
            data=PROPFIND_BODY.encode(),
            stream=True,
        )
        content = self._read_limited(response, self.max_listing_size)
        try:
            # defusedxml: no DTDs, so no entity expansion ("billion laughs") and no external entities
            tree = parse_xml(content, forbid_dtd=True)
        except (ParseError, DefusedXmlException):
            logger.warning('WebDAV server %s: invalid PROPFIND response', self.server.pk)
            raise WebdavError(_('WebDAV server hat eine ungültige Antwort zurückgegeben.')) from None

        folder_path = unquote(urlsplit(url).path).rstrip('/')
        is_folder = False
        entries = []
        for prop in tree.findall('./{DAV:}response'):
            href = prop.findtext('./{DAV:}href')
            if not href:
                continue
            entry_path = posixpath.normpath(unquote(urlsplit(href.strip()).path))
            # only accept direct children of the requested folder
            if entry_path == folder_path or entry_path.rstrip('/') == folder_path:
                is_folder = prop.find('.//{DAV:}resourcetype/{DAV:}collection') is not None
                continue
            parent, name = posixpath.split(entry_path)
            if parent != folder_path or not name:
                continue
            try:
                clean_subpath(name)
            except InvalidPath:
                continue
            entry_is_folder = prop.find('.//{DAV:}resourcetype/{DAV:}collection') is not None
            if entry_is_folder and not self.server.show_subfolders:
                continue
            entries.append(Entry(
                name=name,
                path='/'.join((*segments, name)),
                is_folder=entry_is_folder,
                modified=_parse_date(prop.findtext('.//{DAV:}getlastmodified')),
                size=None if entry_is_folder else _parse_int(prop.findtext('.//{DAV:}getcontentlength')),
            ))
        if not is_folder:
            # the requested path is a file, or the server did not report the folder itself
            raise WebdavNotFound()
        return self.sort(entries)

    def _read_limited(self, response, limit):
        content = bytearray()
        try:
            for chunk in response.iter_content(CHUNK_SIZE):
                content += chunk
                if len(content) > limit:
                    logger.warning('WebDAV server %s: response exceeds %s bytes', self.server.pk, limit)
                    raise WebdavError(_('Die Antwort des WebDAV-Servers ist zu gross.'))
        except requests.RequestException as e:
            logger.warning('WebDAV server %s: reading response failed (%s)', self.server.pk, type(e).__name__)
            raise WebdavError(_('Der WebDAV-Server ist nicht erreichbar.')) from None
        finally:
            response.close()
        return bytes(content)

    def sort(self, entries):
        if self.server.sorted_by_name or any(e.modified is None for e in entries):
            entries.sort(key=lambda e: e.name.lower())
        else:
            entries.sort(key=lambda e: (e.modified, e.name.lower()))
        if self.server.sorted_desc:
            entries.reverse()
        # folders always on top
        entries.sort(key=lambda e: not e.is_folder)
        return entries

    def download(self, segments):
        """
        Start downloading the file at `segments`. Returns the streamed requests response,
        which must be closed by the caller.
        """
        if not segments:
            raise WebdavNotFound()
        response = self._request('GET', self.url_for(segments), stream=True)
        content_type = response.headers.get('Content-Type', '')
        if 'application/xml' in content_type:
            # some servers answer with an xml error document instead of a proper status code
            # (behaviour kept from previous versions)
            response.close()
            raise WebdavNotFound()
        return response

    def iter_content(self, response):
        try:
            yield from response.iter_content(CHUNK_SIZE)
        except requests.RequestException as e:
            logger.warning('WebDAV server %s: download aborted (%s)', self.server.pk, type(e).__name__)
        finally:
            response.close()
