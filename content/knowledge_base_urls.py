"""Public wiki and documentation routes without a trailing slash.

The package ``community_base.knowledge_base`` ships these routes with a
trailing slash (``/docs/<path>/``). The rest of this site is canonical
without one, so the site mounts the package views on its own slashless
patterns; ``RemoveTrailingSlashMiddleware`` 301s the slash form to them.
The namespace and route names match the package's ``urls.py``.
"""

from community_base.knowledge_base import views
from django.urls import path

app_name = 'knowledge_base'

urlpatterns = [
    path('wiki', views.wiki_home, name='wiki_home'),
    # ``str`` rather than ``slug``: the donor slug alphabets carry dots.
    path('wiki/<str:slug>', views.wiki_page, name='wiki_page'),
    path('docs', views.docs_home, name='docs_home'),
    path('docs/<path:page_path>', views.docs_page, name='docs_page'),
]


def page_url(page):
    """The page's public path without the package's trailing slash."""
    return page.get_absolute_url().rstrip('/')
