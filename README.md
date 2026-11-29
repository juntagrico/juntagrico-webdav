# juntagrico-webdav

[![juntagrico-ci](https://github.com/juntagrico/juntagrico-webdav/actions/workflows/juntagrico-ci.yml/badge.svg?branch=main&event=push)](https://github.com/juntagrico/juntagrico-webdav/actions/workflows/juntagrico-ci.yml)
[![Maintainability](https://qlty.sh/gh/juntagrico/projects/juntagrico-webdav/maintainability.svg)](https://qlty.sh/gh/juntagrico/projects/juntagrico-webdav)
[![Code Coverage](https://qlty.sh/gh/juntagrico/projects/juntagrico-webdav/coverage.svg)](https://qlty.sh/gh/juntagrico/projects/juntagrico-webdav)
[![image](https://img.shields.io/pypi/v/juntagrico-webdav.svg)](https://pypi.python.org/pypi/juntagrico-webdav)
[![image](https://img.shields.io/pypi/l/juntagrico-webdav.svg)](https://pypi.python.org/pypi/juntagrico-webdav)
[![image](https://img.shields.io/pypi/pyversions/juntagrico-webdav.svg)](https://pypi.python.org/pypi/juntagrico-webdav)
[![image](https://img.shields.io/pypi/status/juntagrico-webdav.svg)](https://pypi.python.org/pypi/juntagrico-webdav)
[![image](https://img.shields.io/pypi/dm/juntagrico-webdav.svg)](https://pypi.python.org/pypi/juntagrico-webdav/)
[![image](https://img.shields.io/github/last-commit/juntagrico/juntagrico-webdav.svg)](https://github.com/juntagrico/juntagrico-webdav)
[![image](https://img.shields.io/github/commit-activity/y/juntagrico/juntagrico-webdav)](https://github.com/juntagrico/juntagrico-webdav)
[![Requirements Status](https://requires.io/github/juntagrico/juntagrico-webdav/requirements.svg?branch=main)](https://requires.io/github/juntagrico/juntagrico-webdav/requirements/?branch=main)

This app allows to include webdav folders into juntagrico in order to share files with your members.

This is an extension for juntagrico. You can find more information about juntagrico here
(https://github.com/juntagrico/juntagrico).

# Installation

Install juntagrico-webdav via `pip`

    $ pip install juntagrico-webdav

or add it in your projects `requirements.txt`

In `settings.py` add `'juntagrico_webdav',` **before** juntagrico.

```python
INSTALLED_APPS = [
    ...
    'juntagrico_webdav',
    'juntagrico',
]
```

In your `urls.py` you also need to extend the pattern:

```python
urlpatterns = [
    ...
    path('', include('juntagrico_webdav.urls')),
]
```

Then run the migrations

    $ python -m manage migrate

# Configuration

WebDAV folders are configured in the Django admin under *Webdav Servers*:

| Field | Description |
|---|---|
| Server URL | Base URL of the WebDAV server, e.g. `https://cloud.example.org/remote.php/dav/files/USERNAME` for Nextcloud. Only `http` and `https` are allowed, and the URL must not contain credentials, query parameters or anchors. Use `https`. |
| Ordner Pfad | Folder relative to the server URL. Members only ever see this folder and its content. `.` and `..` are not allowed. |
| Benutzername / Passwort | Credentials for the WebDAV server. Use a dedicated account (or a Nextcloud app password) with read access only. The password is never shown in the admin: leave the field empty to keep the stored password, or tick *Passwort entfernen* to delete it. |
| Typ | *User*: visible to all members in the user menu. *Admin*: only visible to staff users in the admin menu. |
| aktiv | Inactive folders are hidden from the menus and can not be accessed. |
| Sortieren nach | Sort order of the files. Folders are always listed first. |
| Unterordner anzeigen | Show subfolders and allow navigating into them (with breadcrumb and link to the parent folder). Disabled by default: then only the files directly in the configured folder are shown, as in previous versions. |

## Settings

`JUNTAGRICO_WEBDAV_TIMEOUT` (optional): timeout in seconds for requests to the WebDAV server, as number or as
tuple `(connect timeout, read timeout)`. Default: `(5, 30)`.

```python
JUNTAGRICO_WEBDAV_TIMEOUT = (5, 30)
```

## Caching

Folder listings are cached with Django's cache framework (`django.core.cache`, the `default` cache),
so that not every page view sends a request to the WebDAV server. Downloads are never cached.

`JUNTAGRICO_WEBDAV_CACHE_TIMEOUT` (optional): seconds a folder listing is cached. Default: `300` (5 minutes).
Set it to `0` to disable caching. This timeout is used regardless of the `TIMEOUT` of your cache backend,
so the listing also gets refreshed when the cache is configured with `TIMEOUT: None`.

```python
JUNTAGRICO_WEBDAV_CACHE_TIMEOUT = 300
```

* Only successful listings are cached. Errors (server unreachable, timeout, 401/403, 404, ...) are retried on the next page view.
* The cache key contains the server id and a hash of the folder path, never credentials.
* Saving or deleting a WebDAV server in the admin invalidates all its cached listings.
* To reload listings immediately, e.g. after uploading new files, staff users can click *Liste neu laden* on the file list,
  or use the admin action *Dateiliste neu laden* on the selected servers.

Without a `CACHES` setting, Django uses a per-process in-memory cache. With several worker processes, a shared cache
is recommended, e.g. the database cache:

```python
CACHES = {
    'default': {
        'BACKEND': 'django.core.cache.backends.db.DatabaseCache',
        'LOCATION': 'juntagrico_app_cache_table',
        'TIMEOUT': None,
    }
}
```

then run

    $ python -m manage createcachetable

## Security

* Requested paths are validated: absolute paths, `.` and `..` segments, backslashes and control characters,
  also when url encoded (once or several times), are rejected with 404.
  Entries returned by the server outside of the requested folder are ignored.
* The permissions of the configured folder apply to all of its subfolders and files.
* TLS certificates are always verified.
* Redirects of the WebDAV server are not followed (they are shown as error), so requests can not be
  diverted to other hosts, e.g. services in your internal network.
* Responses of the WebDAV server are parsed with [defusedxml](https://pypi.org/project/defusedxml/):
  documents with a DTD are rejected, so there is no entity expansion ("billion laughs") and no external entities.
* Folder listings larger than `JUNTAGRICO_WEBDAV_MAX_LISTING_SIZE` bytes (default: 10 MB) are rejected.
* Errors of the WebDAV server (unreachable, timeout, 401/403, 404, 5xx, invalid response) are shown to the user
  as short message. Neither the messages nor the logs (logger `juntagrico_webdav.client`) contain the server
  URL or credentials.
* Only PDFs, common images and plain text files are displayed in the browser.
  All other files (e.g. HTML or SVG) are downloaded, so they can not run scripts on your site.

# Development

    $ pip install -r requirements.txt
    $ python -m manage test
    $ ruff check --preview
    $ deptry .

The tests use an in-memory fake WebDAV server (`juntagrico_webdav/tests/fake_webdav.py`) and need no network access.
