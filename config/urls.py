from django.urls import path
from ops import views as v
from ops.reports import reports
urlpatterns=[
    path('',v.home,name='home'),path('login/',v.signin,name='login'),path('logout/',v.signout,name='logout'),path('password/',v.password,name='password'),
    path('expenses/',v.expenses,name='expenses'),path('expenses/new/',v.expense_edit,name='expense_new'),path('expenses/<int:pk>/',v.expense_detail,name='expense_detail'),path('expenses/<int:pk>/edit/',v.expense_edit,name='expense_edit'),path('expenses/<int:pk>/action/',v.expense_action,name='expense_action'),path('expenses/<int:pk>/receipt/',v.receipt,name='receipt'),
    path('jobs/',v.jobs,name='jobs'),path('jobs/new/',v.job_edit,name='job_new'),path('jobs/<int:pk>/',v.job_detail,name='job_detail'),path('jobs/<int:pk>/edit/',v.job_edit,name='job_edit'),
    path('advances/',v.advances,name='advances'),path('advances/new/',v.advance_new,name='advance_new'),path('advances/requests/<int:pk>/',v.advance_action,name='advance_action'),path('advances/<int:pk>/close/',v.advance_close,name='advance_close'),
    path('people/',v.people,name='people'),path('people/new/',v.account_new,name='account_new'),path('people/<int:pk>/reset/',v.account_reset,name='account_reset'),path('people/<int:pk>/activation/',v.account_toggle,name='account_toggle'),path('people/<int:pk>/view/',v.employee_view,name='employee_view'),path('people/<int:pk>/role/',v.role_set,name='role_set'),
    path('permissions/new/',v.permission_new,name='permission_new'),path('permissions/<int:pk>/action/',v.permission_action,name='permission_action'),
    path('reports/',reports,name='reports'),path('audit/',v.audit_list,name='audit'),path('manifest.webmanifest',v.manifest),path('service-worker.js',v.service_worker),
]
