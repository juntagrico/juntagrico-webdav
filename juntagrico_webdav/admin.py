from django import forms
from django.contrib import admin, messages
from django.utils.translation import gettext_lazy as _

from juntagrico_webdav.client import invalidate_cache
from juntagrico_webdav.models import WebdavServer


class WebdavServerForm(forms.ModelForm):
    password = forms.CharField(
        label=_('Passwort'),
        required=False,
        strip=False,
        max_length=WebdavServer._meta.get_field('password').max_length,
        widget=forms.PasswordInput(render_value=False, attrs={'autocomplete': 'new-password'}),
    )
    clear_password = forms.BooleanField(label=_('Passwort entfernen'), required=False)

    class Meta:
        model = WebdavServer
        fields = '__all__'

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk and self.instance.password:
            self.fields['password'].help_text = _(
                'Ein Passwort ist gespeichert. Leer lassen, um es beizubehalten.'
            )
        else:
            self.fields['clear_password'].widget = forms.HiddenInput()

    def clean_password(self):
        password = self.cleaned_data.get('password')
        if not password and self.instance.pk:
            # keep stored password, it is never sent to the browser
            return WebdavServer.objects.get(pk=self.instance.pk).password
        return password

    def clean(self):
        cleaned_data = super().clean()
        if cleaned_data.get('clear_password'):
            cleaned_data['password'] = ''
        return cleaned_data


@admin.register(WebdavServer)
class WebdavServerAdmin(admin.ModelAdmin):
    form = WebdavServerForm
    list_display = ('name', 'url', 'path', 'menu_title', 'active', 'type', 'show_subfolders')
    list_filter = ('active', 'type', 'show_subfolders')
    search_fields = ('name', 'url', 'menu_title', 'path')
    fields = ('name', 'menu_title', 'type', 'active', 'url', 'path', 'username', 'password',
              'clear_password', 'sortby', 'show_subfolders')

    actions = ['reload_listing']

    @admin.action(description=_('Dateiliste neu laden'))
    def reload_listing(self, request, queryset):
        for server in queryset:
            invalidate_cache(server.pk)
        self.message_user(request, _('Die Dateilisten werden beim nächsten Aufruf neu geladen.'), messages.SUCCESS)
