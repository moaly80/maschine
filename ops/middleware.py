from pathlib import Path
from django.conf import settings
from django.shortcuts import redirect
from django.utils.cache import add_never_cache_headers

def brand(request):
    return {'original_logo':(Path(settings.BASE_DIR)/'ops/static/ops/brand-original.png').is_file()}

class PrivateMiddleware:
    def __init__(self,get_response):
        self.get_response=get_response
    def __call__(self,request):
        if request.user.is_authenticated and request.user.must_change_password and request.path not in ('/password/','/logout/'):
            return redirect('/password/')
        resp=self.get_response(request)
        if request.path not in ('/manifest.webmanifest','/service-worker.js'):
            add_never_cache_headers(resp)
        resp['Permissions-Policy']='camera=(), microphone=(), geolocation=()'
        resp['Content-Security-Policy']="default-src 'self'; base-uri 'none'; frame-ancestors 'none'; object-src 'none'; form-action 'self'; img-src 'self' data:"
        return resp
