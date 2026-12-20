from django.urls import path

from . import views

urlpatterns = [
    path("health/", views.health, name="health"),
    path("geocode/", views.geocode_suggest, name="geocode"),
    path("plan-route/", views.plan_route, name="plan_route"),
]
