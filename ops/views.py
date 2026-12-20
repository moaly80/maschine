import hashlib, json
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import authenticate, login, logout, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import PasswordChangeForm
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db import transaction, IntegrityError
from django.db.models import Q
from django.http import FileResponse, HttpResponse, JsonResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST, require_http_methods
from . import forms as f
from .models import *
from .services import *

def formpage(r,title,form,url=None,button='حفظ',**context):
    return render(r,'ops/form.html',dict(title=title,form=form,action=url,button=button,**context))

def signin(r):
    if r.user.is_authenticated: return redirect('home')
    form=f.LoginForm(r.POST if r.method=='POST' else None)
    if r.method=='POST' and form.is_valid():
        phone=form.cleaned_data['username']
        key=hashlib.sha256(phone.encode()).hexdigest()
        with transaction.atomic():
            w,_=LoginWindow.objects.select_for_update().get_or_create(key=key)
            now=timezone.now()
            if (now-w.since)>timedelta(minutes=15):
                w.since=now;w.failures=0
            if w.failures>=8:
                form.add_error(None,'تعذّر الدخول. جرّب بعد ١٥ دقيقة.')
            else:
                user=authenticate(r,username=phone,password=form.cleaned_data['password'])
                if user:
                    w.delete()
                    login(r,user)
                    audit(user,'auth.login',user.pk)
                    return redirect('home')
                w.failures+=1;w.save()
                audit(None,'auth.failed','login',identifier_digest=key)
                form.add_error(None,'رقم الموبايل أو كلمة المرور غير صحيحة.')
    return formpage(r,'تسجيل الدخول',form,button='دخول',intro='بوابة الموظفين والإدارة · Maschine Production')

@login_required
@require_POST
def signout(r):
    audit(r.user,'auth.logout',r.user.pk)
    logout(r)
    return redirect('login')

@login_required
def password(r):
    form=PasswordChangeForm(r.user,r.POST if r.method=='POST' else None)
    if r.method=='POST' and form.is_valid():
        with transaction.atomic():
            user=form.save(commit=False)
            user.must_change_password=False
            user.save(update_fields=['password','must_change_password'])
            audit(user,'auth.password_change',user.pk)
        update_session_auth_hash(r,user)
        messages.success(r,'تم تحديث كلمة المرور.')
        return redirect('home')
    return formpage(r,'تغيير كلمة المرور',form,intro='استعمل كلمة مرور خاصة بك لا تقل عن ١٢ حرفًا.')

def money(n):
    return f'{n:,.2f} ج.م'

def card(label,value):
    return (label,value)

def dashboard_data(user,own=False):
    all_access=staff(user) and not own
    e=Expense.objects.all() if all_access else Expense.objects.filter(employee=user)
    a=Advance.objects.filter(closed_at__isnull=True)
    j=Job.objects.filter(is_open=True)
    if not all_access:
        a=a.filter(employee=user);j=j.filter(members=user)
    approvals=e.filter(state=State.APPROVED)
    paid=approvals.filter(paid_on__isnull=False)
    today=timezone.localdate()
    month=approvals.filter(spent_on__year=today.year,spent_on__month=today.month)
    return [
      card('إجمالي المصروفات المسجلة',money(total(e.exclude(state__in=[State.DRAFT,State.CANCELLED,State.REJECTED])))),
      card('بانتظار الاعتماد',e.filter(state__in=[State.SUBMITTED,State.ESCALATED]).count()),
      card('المصروفات المعتمدة',money(total(approvals))),
      card('معتمد هذا الشهر',money(total(month))),
      card('المدفوع المسجّل',money(total(paid))),
      card('مستحق للموظفين' if all_access else 'مستحق لك',money(total(approvals.filter(source=Source.PERSONAL,paid_on__isnull=True)))),
      card('إجمالي العهد المحوّلة' if all_access else 'رصيد العهدة',money(total(Transfer.objects.all()) if all_access else sum((balance(x)['balance'] for x in a),ZERO))),
      card('العُهد المفتوحة',a.count()),
      card('الشغلانات المفتوحة',j.count()),
    ]

@login_required
def home(r):
    latest=visible_expenses(r.user)[:8]
    return render(r,'ops/home.html',dict(title='لوحة المتابعة',metrics=dashboard_data(r.user),latest=latest))

def visible_expenses(u):
    query=Expense.objects.select_related('employee','job','advance')
    if staff(u): return query.filter(~Q(state=State.DRAFT)|Q(employee=u)|Q(cancel_state='pending'))
    return query.filter(employee=u)

@login_required
def expenses(r):
    q=visible_expenses(r.user)
    state=r.GET.get('state','')
    if state in State.values:q=q.filter(state=state)
    if r.GET.get('cancel')=='1':q=q.filter(cancel_state='pending')
    return render(r,'ops/expenses.html',dict(title='المصروفات',items=Paginator(q,40).get_page(r.GET.get('page')),states=State.choices))

@login_required
@require_http_methods(['GET','POST'])
def expense_edit(r,pk=None):
    if r.user.role==Role.OWNER:raise PermissionDenied
    def run():
        if pk is None:
            e=Expense(employee=r.user)
        else:
            query=Expense.objects.select_for_update() if r.method=='POST' else Expense.objects
            e=get_object_or_404(query,pk=pk,employee=r.user,state__in=[State.DRAFT,State.SUBMITTED])
            if e.cancel_state=='pending': raise PermissionDenied
        before=snapshot(e) if e.pk else {}
        form=f.ExpenseForm(r.POST if r.method=='POST' else None,r.FILES if r.method=='POST' else None,instance=e,employee=r.user)
        if r.method=='POST' and form.is_valid():
            if e.pk and form.cleaned_data['revision']!=e.revision:
                form.add_error(None,'السجل اتحدّث. افتح الصفحة من جديد قبل الحفظ.')
                return formpage(r,'تعديل مصروف',form,expense_form=True,submitted=e.state==State.SUBMITTED)
            submit=r.POST.get('intent')=='submit' or e.state==State.SUBMITTED
            e=form.save(commit=False)
            if submit and e.kind=='job':
                j=Job.objects.select_for_update().get(pk=e.job_id)
                if not j.is_open or not j.members.filter(pk=r.user.pk).exists():
                    form.add_error('job','العمل ليس مفتوحًا أو لم يعد معينًا لك.')
            e.advance=None
            if submit and e.source==Source.ADVANCE:
                e.advance=Advance.objects.select_for_update().filter(employee=r.user,closed_at__isnull=True).first()
                if not e.advance: form.add_error('source','لا توجد عهدة مفتوحة لتسجيل الخصم عليها.')
            if not form.errors:
                if form.cleaned_data.get('picture'):e.receipt=form.cleaned_data['picture']
                e.state=State.SUBMITTED if submit else State.DRAFT
                if pk:e.revision+=1
                e.save()
                audit(r.user,'expense.updated' if pk else 'expense.created',e.pk,before=before,after=snapshot(e))
                messages.success(r,'اتحفظ المصروف.')
                return redirect('expense_detail',pk=e.pk)
        return formpage(r,'تعديل مصروف' if pk else 'مصروف جديد',form,expense_form=True,submitted=e.state==State.SUBMITTED)
    if r.method=='POST':
        with transaction.atomic(): return run()
    return run()

@login_required
def expense_detail(r,pk):
    e=get_object_or_404(visible_expenses(r.user),pk=pk)
    actions=[]
    if e.cancel_state=='pending':
        if staff(r.user):actions.extend([('cancel_accept','قبول الإلغاء'),('cancel_decline','رفض الإلغاء')])
    else:
        if staff(r.user) and e.state==State.SUBMITTED:
            if e.employee_id!=r.user.pk and (e.amount<=THRESHOLD or r.user.role==Role.ACCOUNTANT):
                actions.append(('review','اعتماد المصروف' if e.amount<=THRESHOLD else 'مراجعة وإرسال للمالك'))
            actions.append(('reject','رفض المصروف'))
        if r.user.role==Role.OWNER and e.state==State.ESCALATED:
            actions.extend([('approve','اعتماد نهائي'),('reject','رفض المصروف')])
        if e.employee_id==r.user.pk and e.state in (State.DRAFT,State.SUBMITTED,State.ESCALATED,State.APPROVED):
            actions.append(('cancel_request','طلب إلغاء'))
        if staff(r.user) and e.state==State.APPROVED and not e.paid_on:actions.append(('paid','تسجيل الدفع الفعلي'))
    return render(r,'ops/expense.html',dict(title=f'مصروف #{e.id}',e=e,actions=actions,date=timezone.localdate(),can_edit=e.employee_id==r.user.pk and e.state in (State.DRAFT,State.SUBMITTED) and e.cancel_state!='pending'))

@login_required
@require_POST
@transaction.atomic
def expense_action(r,pk):
    q=Expense.objects.select_for_update()
    if not staff(r.user): q=q.filter(employee=r.user)
    e=get_object_or_404(q,pk=pk)
    if e.advance_id:
        e.advance=Advance.objects.select_for_update().get(pk=e.advance_id)
    if str(e.revision)!=r.POST.get('revision'):
        messages.error(r,'البيانات اتحدّثت. راجع آخر حالة قبل القرار.')
        return redirect('expense_detail',pk=pk)
    action=r.POST.get('action','')
    note=r.POST.get('note','').strip()[:250]
    payment=None
    if action=='paid':
        form=f.DateForm(r.POST)
        if not form.is_valid():
            messages.error(r,'اختار تاريخ دفع صحيح لا يتجاوز اليوم.')
            return redirect('expense_detail',pk=pk)
        payment=form.cleaned_data['date']
    if action=='cancel_accept' and e.paid_on and r.POST.get('reconciled')!='1':
        messages.error(r,'أكّد تسوية الدفع قبل الإلغاء.')
        return redirect('expense_detail',pk=pk)
    try:transition(r.user,e,action,note,payment)
    except ValidationError as err: messages.error(r,err.messages[0])
    else:messages.success(r,'تم تسجيل القرار.')
    return redirect('expense_detail',pk=pk)

@login_required
def receipt(r,pk):
    e=get_object_or_404(visible_expenses(r.user),pk=pk)
    if not e.receipt:raise Http404
    try:
        return FileResponse(e.receipt.open('rb'),content_type='image/jpeg',as_attachment=True,filename=f'receipt-{e.pk}.jpg')
    except FileNotFoundError:raise Http404

@login_required
def jobs(r):
    qs=Job.objects.all() if staff(r.user) else r.user.jobs.all()
    rows=[]
    for j in qs.order_by('-id'):
        approved=Expense.objects.filter(job=j,state=State.APPROVED)
        if not staff(r.user):approved=approved.filter(~Q(source=Source.PERSONAL)|Q(employee=r.user))
        subtotal=total(approved)
        rows.append((j,subtotal))
    return render(r,'ops/jobs.html',dict(title='الأعمال',rows=rows,manage=staff(r.user)))

@login_required
def job_detail(r,pk):
    j=get_object_or_404(Job.objects if staff(r.user) else r.user.jobs,pk=pk)
    qs=Expense.objects.filter(job=j,state=State.APPROVED)
    if not staff(r.user):qs=qs.filter(~Q(source=Source.PERSONAL)|Q(employee=r.user))
    return render(r,'ops/job.html',dict(title=str(j),j=j,items=qs,manage=staff(r.user)))

@login_required
@require_http_methods(['GET','POST'])
def job_edit(r,pk=None):
    if not staff(r.user):raise PermissionDenied
    with transaction.atomic():
        j=get_object_or_404(Job.objects.select_for_update(),pk=pk) if pk else None
        old={} if not j else dict(name=j.name,client=j.client,is_open=j.is_open,members=list(j.members.values_list('pk',flat=True)))
        form=f.JobForm(r.POST if r.method=='POST' else None,instance=j)
        if r.method=='POST' and form.is_valid():
            obj=form.save()
            audit(r.user,'job.updated' if pk else 'job.created',obj.pk,before=old,after=dict(name=obj.name,client=obj.client,is_open=obj.is_open,members=list(obj.members.values_list('pk',flat=True))))
            return redirect('jobs')
    return formpage(r,'تعديل العمل' if pk else 'عمل جديد',form)

@login_required
def advances(r):
    a=Advance.objects.select_related('employee').order_by('-id')
    req=AdvanceRequest.objects.select_related('employee').order_by('-id')
    if not staff(r.user):a=a.filter(employee=r.user);req=req.filter(employee=r.user)
    return render(r,'ops/advances.html',dict(title='العُهد',rows=[balance(x) for x in a],requests=req,owner=r.user.role==Role.OWNER,manage=staff(r.user),date=timezone.localdate()))

@login_required
@require_http_methods(['GET','POST'])
def advance_new(r):
    if r.user.role==Role.OWNER:raise PermissionDenied
    form=f.AdvanceForm(r.POST if r.method=='POST' else None)
    if r.method=='POST' and form.is_valid():
        with transaction.atomic():
            req=form.save(commit=False)
            req.employee=r.user
            req.save()
            audit(r.user,'advance.request',req.pk,amount=str(req.amount))
        return redirect('advances')
    return formpage(r,'طلب عهدة',form,button='إرسال للمالك')

@login_required
@require_POST
@transaction.atomic
def advance_action(r,pk):
    if r.user.role!=Role.OWNER:raise PermissionDenied
    req=get_object_or_404(AdvanceRequest.objects.select_for_update(),pk=pk)
    verb=r.POST.get('action')
    if req.state=='pending' and verb in ('approve','reject'):
        req.state={'approve':'approved','reject':'rejected'}[verb]
    elif req.state=='approved' and verb=='transfer':
        form=f.DateForm(r.POST)
        if not form.is_valid() or form.cleaned_data['date']<timezone.localtime(req.requested_at).date():
            messages.error(r,'اختار تاريخ تحويل من يوم الطلب لحد النهارده.')
            return redirect('advances')
        User.objects.select_for_update().get(pk=req.employee_id)
        a,_=Advance.objects.select_for_update().get_or_create(employee=req.employee,closed_at__isnull=True)
        Transfer.objects.create(advance=a,request=req,amount=req.amount,transferred_on=form.cleaned_data['date'])
        req.state='transferred'
        audit(r.user,'advance.transfer',a.pk,employee=req.employee_id,request=req.pk,amount=str(req.amount),date=str(form.cleaned_data['date']))
    else:raise PermissionDenied
    req.save(update_fields=['state'])
    audit(r.user,'advance.'+verb,req.pk,employee=req.employee_id,amount=str(req.amount),state=req.state)
    return redirect('advances')

@login_required
@require_POST
@transaction.atomic
def advance_close(r,pk):
    if not staff(r.user):raise PermissionDenied
    a=get_object_or_404(Advance.objects.select_for_update(),pk=pk,closed_at__isnull=True)
    pending=a.expenses.filter(Q(state__in=[State.SUBMITTED,State.ESCALATED])|Q(cancel_state='pending')).exists()
    if balance(a)['balance'] or pending:
        messages.error(r,'إغلاق العهدة يتطلب رصيدًا صفريًا وعدم وجود طلبات معلقة.')
    else:
        a.closed_at=timezone.now();a.save(update_fields=['closed_at'])
        audit(r.user,'advance.closed',a.pk,employee=a.employee_id)
    return redirect('advances')

@login_required
def people(r):
    if not staff(r.user):raise PermissionDenied
    people=User.objects.exclude(role=Role.OWNER).order_by('first_name','id')
    rows=[]
    for user in people:
        expenses=Expense.objects.filter(employee=user,state=State.APPROVED)
        active=user.advances.filter(closed_at__isnull=True).first()
        rows.append((user,total(expenses),total(expenses.filter(source=Source.PERSONAL,paid_on__isnull=True)),balance(active)['balance'] if active else ZERO))
    requests=PermissionRequest.objects.select_related('requester','subject').order_by('-id')
    if r.user.role!=Role.OWNER:requests=requests.filter(requester=r.user)
    return render(r,'ops/people.html',dict(title='الموظفون والصلاحيات',rows=rows,requests=requests,owner=r.user.role==Role.OWNER))

@login_required
@require_http_methods(['GET','POST'])
def account_new(r):
    if r.user.role!=Role.OWNER:raise PermissionDenied
    form=f.AccountForm(r.POST if r.method=='POST' else None)
    if r.method=='POST' and form.is_valid():
        c=form.cleaned_data
        try:
            with transaction.atomic():
                u=User.objects.create_user(username=c['phone'],first_name=c['name'],role=c['role'],password=c['password'],must_change_password=True)
                audit(r.user,'employee.created',u.pk,role=u.role)
        except IntegrityError: form.add_error('phone','هذا الرقم مستخدم بالفعل.')
        else:return redirect('people')
    return formpage(r,'إضافة مستخدم',form,intro='سلّم كلمة المرور المؤقتة للموظف بعد التحقق من هويته بقناة آمنة.')

@login_required
@require_http_methods(['GET','POST'])
def account_reset(r,pk):
    if r.user.role!=Role.OWNER:raise PermissionDenied
    subject=get_object_or_404(User.objects.exclude(role=Role.OWNER),pk=pk)
    form=f.TempPassword(r.POST if r.method=='POST' else None,subject=subject)
    if r.method=='POST' and form.is_valid():
        with transaction.atomic():
            subject=User.objects.select_for_update().exclude(role=Role.OWNER).get(pk=pk)
            subject.set_password(form.cleaned_data['password']);subject.must_change_password=True
            subject.save(update_fields=['password','must_change_password'])
            audit(r.user,'employee.password_reset',pk)
        return redirect('people')
    return formpage(r,'إعادة تعيين كلمة مرور',form,intro=f'{subject} · ستنتهي صلاحية جلساته السابقة.')

@login_required
@require_POST
@transaction.atomic
def account_toggle(r,pk):
    if r.user.role!=Role.OWNER:raise PermissionDenied
    subject=get_object_or_404(User.objects.select_for_update().exclude(role=Role.OWNER),pk=pk)
    target=r.POST.get('active')
    if target not in ('0','1'):raise PermissionDenied
    active=target=='1'
    if subject.is_active!=active:
        subject.is_active=active
        fields=['is_active']
        if not active:
            subject.set_unusable_password()
            subject.must_change_password=True
            fields+=['password','must_change_password']
            messages.info(r,'عند إعادة التفعيل، عيّن للموظف كلمة مرور مؤقتة جديدة.')
        subject.save(update_fields=fields)
        audit(r.user,'employee.activation',pk,is_active=active)
    return redirect('people')

@login_required
@require_POST
@transaction.atomic
def employee_view(r,pk):
    if r.user.role!=Role.OWNER:raise PermissionDenied
    subject=get_object_or_404(User.objects.exclude(role=Role.OWNER),pk=pk)
    audit(r.user,'employee.view_as',pk,administrator=r.user.pk,employee=pk,mode='read_only')
    items=Expense.objects.filter(employee=subject).select_related('employee','job')[:60]
    return render(r,'ops/home.html',dict(title=f'عرض الموظف: {subject}',metrics=dashboard_data(subject,own=True),latest=items,read_only=True))

@login_required
@require_http_methods(['GET','POST'])
def permission_new(r):
    if r.user.role!=Role.ACCOUNTANT:raise PermissionDenied
    form=f.PermissionForm(r.POST if r.method=='POST' else None)
    if r.method=='POST' and form.is_valid():
        with transaction.atomic():
            obj=form.save(commit=False);obj.requester=r.user;obj.save()
            audit(r.user,'permission.request',obj.pk,subject=obj.subject_id,new_role=obj.new_role)
        return redirect('people')
    return formpage(r,'طلب تغيير صلاحية',form,button='إرسال للمالك')

@login_required
@require_POST
@transaction.atomic
def permission_action(r,pk):
    if r.user.role!=Role.OWNER:raise PermissionDenied
    obj=get_object_or_404(PermissionRequest.objects.select_for_update(),pk=pk,state='pending')
    subject=User.objects.select_for_update().get(pk=obj.subject_id)
    verb=r.POST.get('action')
    if verb not in ('approve','reject') or subject.role==Role.OWNER:raise PermissionDenied
    previous=subject.role
    if verb=='approve':
        subject.role=obj.new_role
        subject.save(update_fields=['role'])
    obj.state='approved' if verb=='approve' else 'rejected'
    obj.save(update_fields=['state'])
    audit(r.user,'permission.'+verb,pk,subject=subject.pk,before=previous,after=subject.role)
    return redirect('people')

@login_required
@require_POST
@transaction.atomic
def role_set(r,pk):
    if r.user.role!=Role.OWNER:raise PermissionDenied
    u=get_object_or_404(User.objects.select_for_update().exclude(role=Role.OWNER),pk=pk)
    role=r.POST.get('role')
    if role not in (Role.EMPLOYEE,Role.ACCOUNTANT):raise PermissionDenied
    previous=u.role
    if role!=previous:
        u.role=role;u.save(update_fields=['role'])
        audit(r.user,'permission.direct',u.pk,before=previous,after=role)
    return redirect('people')

@login_required
def audit_list(r):
    if r.user.role!=Role.OWNER:raise PermissionDenied
    qs=Audit.objects.select_related('actor')
    return render(r,'ops/audit.html',dict(title='سجل التدقيق',items=Paginator(qs,50).get_page(r.GET.get('page'))))

def manifest(r):
    return JsonResponse({'id':'/','name':'Maschine Production · إدارة المصروفات','short_name':'Maschine','lang':'ar','dir':'rtl','start_url':'/','scope':'/','display':'standalone','background_color':'#0D141C','theme_color':'#0D141C','icons':[{'src':f'/static/ops/icon-{n}.png','sizes':f'{n}x{n}','type':'image/png','purpose':'any'} for n in (192,512)]},content_type='application/manifest+json')

def service_worker(r):
    path=Path(settings.BASE_DIR)/'ops/static/ops/service-worker.js'
    h=HttpResponse(path.read_text(),content_type='application/javascript')
    h['Cache-Control']='no-cache'
    return h
