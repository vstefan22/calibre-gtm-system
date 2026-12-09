import re

from django.conf import settings
from django.http import HttpResponseNotFound
from django.http.request import split_domain_port


CALLBACK_PATH = re.compile(r"/twilio/(?:voice/|(?:progress|recording)/[0-9a-f-]{36}/)")


class PublicVoiceRoutes:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if settings.DIALER_PUBLIC_HOST and split_domain_port(request.get_host())[0] == settings.DIALER_PUBLIC_HOST:
            if request.method != "POST" or not CALLBACK_PATH.fullmatch(request.path_info):
                return HttpResponseNotFound()
        return self.get_response(request)
