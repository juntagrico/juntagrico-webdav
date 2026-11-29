from django.contrib.admin.views.decorators import staff_member_required
from django.contrib.auth.decorators import login_required
from django.http import Http404, StreamingHttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST
from django.utils.http import content_disposition_header
from django.utils.translation import gettext as _

from juntagrico_webdav.client import (
    InvalidPath,
    WebdavClient,
    WebdavError,
    WebdavNotFound,
    clean_subpath,
    invalidate_cache,
)
from juntagrico_webdav.models import WebdavServer

# content types that browsers may display inline. Everything else is offered as download,
# so that e.g. html or svg files from the webdav server can not run scripts on this site.
INLINE_CONTENT_TYPES = {
    'application/pdf',
    'image/png',
    'image/jpeg',
    'image/gif',
    'image/webp',
    'text/plain',
}


def _get_server(request, id):
    """
    returns the server or None, if the user may not access it.
    """
    server = get_object_or_404(WebdavServer, pk=id, active=True)
    if server.type == WebdavServer.ADMIN_SERVER and not request.user.is_staff:
        return None
    return server


def _get_segments(server, path, max_depth):
    """
    validate the requested path. `max_depth` is the number of segments allowed without subfolders.
    """
    try:
        segments = clean_subpath(path)
    except InvalidPath:
        raise Http404('Invalid path') from None
    if len(segments) > max_depth and not server.show_subfolders:
        raise Http404('Subfolders disabled')
    return segments


def _render_list(request, server, segments, entries=(), error_message=None, status=200):
    return render(request, 'wd/list.html', {
        'webdav_server': server,
        'files': entries,
        'breadcrumbs': [
            {'name': name, 'path': '/'.join(segments[:i + 1])}
            for i, name in enumerate(segments)
        ],
        'current_path': '/'.join(segments),
        'parent_path': '/'.join(segments[:-1]) if segments else None,
        'error_message': error_message,
        'menu': {'wd': 'active'},
    }, status=status)


@login_required
def list(request, id, subpath=''):
    server = _get_server(request, id)
    if server is None:
        return redirect('home')
    segments = _get_segments(server, subpath, max_depth=0)
    try:
        entries = WebdavClient(server).list(segments)
    except WebdavNotFound:
        if segments:
            raise Http404('Folder not found') from None
        return _render_list(request, server, segments,
                            error_message=_('Der konfigurierte Ordner wurde nicht gefunden.'))
    except WebdavError as e:
        return _render_list(request, server, segments, error_message=e.message)
    return _render_list(request, server, segments, entries)


@login_required
def get_item(request, id, file):
    server = _get_server(request, id)
    if server is None:
        return redirect('home')
    segments = _get_segments(server, file, max_depth=1)
    client = WebdavClient(server)
    try:
        file_response = client.download(segments)
    except WebdavNotFound:
        raise Http404('File not found') from None
    except WebdavError as e:
        return _render_list(request, server, segments[:-1], error_message=e.message, status=502)

    content_type = file_response.headers.get('Content-Type') or 'application/octet-stream'
    response = StreamingHttpResponse(client.iter_content(file_response), content_type=content_type)
    # requests decompresses gzip etc. while streaming, then the length of the server does not match
    content_encoding = file_response.headers.get('Content-Encoding', 'identity').strip().lower()
    if 'Content-Length' in file_response.headers and content_encoding == 'identity':
        response['Content-Length'] = file_response.headers['Content-Length']
    mime_type = content_type.split(';')[0].strip().lower()
    response['Content-Disposition'] = content_disposition_header(
        mime_type not in INLINE_CONTENT_TYPES, segments[-1]
    )
    response['X-Content-Type-Options'] = 'nosniff'
    return response


@require_POST
@staff_member_required
def refresh(request, id):
    """reload the file lists of a server, then show the folder the user came from"""
    server = get_object_or_404(WebdavServer, pk=id, active=True)
    invalidate_cache(server.pk)
    try:
        segments = clean_subpath(request.POST.get('path', ''))
    except InvalidPath:
        segments = ()
    if segments and server.show_subfolders:
        return redirect('webdav:list', server.id, '/'.join(segments))
    return redirect('webdav:list', server.id)
