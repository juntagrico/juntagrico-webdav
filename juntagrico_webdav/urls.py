from django.urls import path

from juntagrico_webdav import views

app_name = 'webdav'
urlpatterns = [
    path('wd/list/<int:id>/', views.list, name='list'),
    path('wd/list/<int:id>/<path:subpath>/', views.list, name='list'),
    path('wd/refresh/<int:id>/', views.refresh, name='refresh'),
    path('wd/get/<int:id>/<path:file>/', views.get_item, name='get-file'),
]
