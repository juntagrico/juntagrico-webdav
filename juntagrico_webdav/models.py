from urllib.parse import urlsplit

from django.core.exceptions import ValidationError
from django.core.validators import URLValidator
from django.db import models
from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver
from django.utils.translation import gettext_lazy as _


def validate_server_url(value):
    URLValidator(schemes=['http', 'https'])(value)
    parts = urlsplit(value)
    if parts.username or parts.password:
        raise ValidationError(_('Zugangsdaten gehören in die Felder Benutzername und Passwort, nicht in die URL.'))
    if parts.query or parts.fragment:
        raise ValidationError(_('Die URL darf keine Parameter (?) oder Anker (#) enthalten.'))


def validate_folder_path(value):
    from juntagrico_webdav.client import InvalidPath, clean_subpath
    if '?' in value or '#' in value:
        raise ValidationError(_('Der Pfad darf keine Parameter (?) oder Anker (#) enthalten.'))
    try:
        clean_subpath(value.strip().strip('/'))
    except InvalidPath:
        raise ValidationError(_('Der Pfad darf keine Segmente "." oder "..", keine doppelten "/" '
                                'und keine Steuerzeichen enthalten.')) from None


class WebdavServer(models.Model):
    '''
    Webdav Server configuration
    '''

    class SortOrder:
        BY_NAME_ASC = 1
        BY_NAME_DESC = 2
        BY_DATE_ASC = 3
        BY_DATE_DESC = 4
        choices = [
            (BY_NAME_ASC, _('Dateiname aufsteigend')),
            (BY_NAME_DESC, _('Dateiname absteigend')),
            (BY_DATE_ASC, _('Änderungsdatum aufsteigend')),
            (BY_DATE_DESC, _('Änderungsdatum absteigend'))
        ]

    USER_SERVER = 1
    ADMIN_SERVER = 2
    type_choices = [
        (USER_SERVER, _('User')),
        (ADMIN_SERVER, _('Admin'))
    ]

    name = models.CharField(_('Name'), max_length=100, default='')
    url = models.CharField(_('Server URL'), max_length=100, default='', validators=[validate_server_url],
                           help_text=_('z.B. https://cloud.example.org/remote.php/dav/files/benutzer'))
    path = models.CharField(_('Ordner Pfad'), max_length=100, default='', blank=True,
                            validators=[validate_folder_path],
                            help_text=_('Ordner relativ zur Server URL. Nur Inhalte darin werden angezeigt.'))
    username = models.CharField(_('Benutzername'), max_length=100, default='', blank=True)
    password = models.CharField(_('Passwort'), max_length=100, default='', blank=True)
    menu_title = models.CharField(_('Menu Titel'), max_length=100, default='')
    sortby = models.PositiveIntegerField(_('Sortieren nach'),
                                         choices=SortOrder.choices)
    active = models.BooleanField(_('aktiv'), default=True)
    type = models.PositiveIntegerField(_('Typ'), choices=type_choices)
    show_subfolders = models.BooleanField(
        _('Unterordner anzeigen'), default=False,
        help_text=_('Unterordner anzeigen und darin navigieren lassen. '
                    'Sonst werden nur die Dateien im Ordner selbst angezeigt.'))

    def __str__(self):
        return self.name

    def clean(self):
        super().clean()
        self.url = self.url.strip()
        self.path = self.path.strip().strip('/')

    @property
    def sorted_by_name(self):
        return self.sortby in [self.SortOrder.BY_NAME_DESC, self.SortOrder.BY_NAME_ASC]

    @property
    def sorted_desc(self):
        return self.sortby in [self.SortOrder.BY_NAME_DESC, self.SortOrder.BY_DATE_DESC]


@receiver(post_save, sender=WebdavServer)
@receiver(post_delete, sender=WebdavServer)
def invalidate_listing_cache(sender, instance, **kwargs):
    from juntagrico_webdav.client import invalidate_cache
    invalidate_cache(instance.pk)
