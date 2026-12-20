from collections import defaultdict
from decimal import Decimal
from io import BytesIO
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from weasyprint import HTML
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django import forms
from django.db.models import Q
from django.http import HttpResponse
from django.shortcuts import render
from django.template.loader import render_to_string
from django.views.decorators.http import require_safe
from .models import *
from .services import staff, total, ZERO

TYPES=[('expenses','كل المصروفات'),('daily','المصروفات اليومية'),('monthly','المصروفات الشهرية'),('employee','المصروفات حسب الموظف'),('job','تكلفة الأعمال المعتمدة'),('supplier','المصروفات حسب المورد'),('general','المصروفات العامة'),('advances','كشف حساب العُهد'),('pending','بانتظار الاعتماد'),('approved','المصروفات المعتمدة'),('paid','المدفوع فعليًا'),('category','المصروفات حسب البند')]
class Filters(forms.Form):
    kind=forms.ChoiceField(label='التقرير',choices=TYPES,required=False)
    basis=forms.ChoiceField(label='نوع التاريخ',choices=[('spent','تاريخ المصروف'),('paid','تاريخ الدفع الفعلي')],required=False)
    status=forms.ChoiceField(label='حالة الاعتماد',choices=[('','الكل'),*[(k,v) for k,v in State.choices if k!=State.DRAFT]],required=False)
    scope=forms.ChoiceField(label='نوع المصروف',choices=[('','الكل'),('job','مصروف شغلانة'),('general','مصروف عام')],required=False)
    start=forms.DateField(label='من تاريخ',required=False,widget=forms.DateInput(attrs={'type':'date'}))
    end=forms.DateField(label='إلى تاريخ',required=False,widget=forms.DateInput(attrs={'type':'date'}))
    employee=forms.ModelChoiceField(label='الموظف',queryset=User.objects.exclude(role=Role.OWNER).order_by('first_name'),required=False)
    job=forms.ModelChoiceField(label='العمل',queryset=Job.objects.order_by('-id'),required=False)
    client=forms.CharField(label='العميل',required=False,max_length=150)
    supplier=forms.CharField(label='المورد',required=False,max_length=160)
    category=forms.ChoiceField(label='الفئة',choices=[('','الكل'),*Category.choices],required=False)
    def clean(self):
        c=super().clean()
        if c.get('start') and c.get('end') and c['start']>c['end']:self.add_error('end','تاريخ النهاية يسبق البداية.')
        return c

def payment_basis(c):
    return c.get('kind')=='paid' or c.get('basis')=='paid'

def expense_query(c):
    kind=c.get('kind') or 'expenses'
    date='paid_on' if payment_basis(c) else 'spent_on'
    q=Expense.objects.select_related('employee','job').exclude(state=State.DRAFT)
    for name,lookup in {'start':date+'__gte','end':date+'__lte','employee':'employee','job':'job',
                        'client':'job__client__icontains','supplier':'supplier__icontains',
                        'category':'category','status':'state','scope':'kind'}.items():
        if c.get(name):q=q.filter(**{lookup:c[name]})
    if kind=='general':q=q.filter(kind='general')
    if kind=='pending':q=q.filter(state__in=[State.SUBMITTED,State.ESCALATED])
    if kind in ('approved','job'):q=q.filter(state=State.APPROVED)
    if kind=='job':q=q.filter(job__isnull=False)
    if payment_basis(c):q=q.filter(state=State.APPROVED,paid_on__isnull=False).order_by('-paid_on','-id')
    return q

def totals_for(c):
    if c.get('kind')=='advances': return None
    q=expense_query(c).exclude(state__in=[State.REJECTED,State.CANCELLED])
    approved=q.filter(state=State.APPROVED)
    return [
        ('المصروفات المسجّلة',total(q)),
        ('بانتظار الاعتماد',total(q.filter(state__in=[State.SUBMITTED,State.ESCALATED]))),
        ('المعتمد',total(approved)),
        ('المدفوع المسجّل',total(approved.filter(paid_on__isnull=False))),
        ('مستحق للموظفين',total(approved.filter(source=Source.PERSONAL,paid_on__isnull=True))),
    ]

def rows_for(c):
    kind=c.get('kind') or 'expenses'
    if kind=='advances':
        accounts=Advance.objects.select_related('employee')
        if c.get('employee'):accounts=accounts.filter(employee=c['employee'])
        header=('الموظف','العهدة','التاريخ','البيان','وارد','منصرف','الرصيد')
        for a in accounts.order_by('employee_id','id').iterator():
            entries=[(t.transferred_on,0,t.pk,'تحويل وارد',t.amount,ZERO) for t in a.transfers.all()]
            entries += [(e.spent_on,1,e.pk,f'مصروف رقم {e.pk}',ZERO,e.amount) for e in a.expenses.filter(state=State.APPROVED)]
            bal=ZERO
            for d,typ,pk,label,dr,cr in sorted(entries):
                bal+=dr-cr
                if (not c.get('start') or d>=c['start']) and (not c.get('end') or d<=c['end']):
                    yield header,(str(a.employee),a.pk,str(d),label,dr,cr,bal)
        return
    q=expense_query(c)
    key_date=lambda e: str(e.paid_on if payment_basis(c) else e.spent_on)
    group={'daily':key_date,'monthly':lambda e:key_date(e)[:7],
           'employee':lambda e:(e.employee_id,str(e.employee)),'job':lambda e:str(e.job),
           'supplier':lambda e:e.supplier.casefold(),'category':lambda e:e.get_category_display()}.get(kind)
    if group:
        agg=defaultdict(lambda:[0,ZERO,ZERO,ZERO,ZERO,ZERO])
        for e in q.iterator():
            if e.state in (State.CANCELLED,State.REJECTED):continue
            item=agg[group(e)]
            item[0]+=1;item[1]+=e.amount
            if e.state in (State.SUBMITTED,State.ESCALATED):item[2]+=e.amount
            if e.state==State.APPROVED:item[3]+=e.amount
            if e.state==State.APPROVED and e.paid_on:item[4]+=e.amount
            if e.due:item[5]+=e.amount
        for k,v in sorted(agg.items()):
            yield ('المجموعة','العدد','إجمالي المسجل','بانتظار الاعتماد','معتمد','مدفوع','مستحق للموظف'),(k[-1] if isinstance(k,tuple) else k,*v)
        return
    header=('رقم','التاريخ','الموظف','العمل','العميل','المورد','الفئة','المبلغ ج.م','الحالة','مصدر الدفع','تاريخ الدفع','مستحق للموظف')
    for e in q.iterator():
        yield header,(e.pk,str(e.spent_on),str(e.employee),e.job.code if e.job else 'عام',e.job.client if e.job else '',e.supplier,e.get_category_display(),e.amount,e.get_state_display(),e.get_source_display(),str(e.paid_on or ''),e.amount if e.due else ZERO)

@login_required
@require_safe
def reports(r):
    if not staff(r.user):raise PermissionDenied
    filters=Filters(r.GET or None)
    c={}
    valid=not r.GET or filters.is_valid()
    if r.GET and valid:c=filters.cleaned_data
    mode=r.GET.get('format')
    head=()
    summary=totals_for(c) if valid else None
    basis_label='حسب تاريخ الدفع الفعلي' if payment_basis(c) else 'حسب تاريخ المصروف'
    if c.get('kind')=='advances':basis_label='بتاريخ حركة العهدة'
    rows=[]
    limit={'xlsx':10000,'pdf':1000}.get(mode,300)
    truncated=False
    for head,row in (rows_for(c) if valid else ()):
        if len(rows)>=limit:truncated=True;break
        rows.append(row)
    if mode in ('xlsx','pdf') and valid:
        if truncated:
            return HttpResponse('التقرير كبير. اختار فترة أصغر وحاول تاني.',status=422)
        if mode=='xlsx':
            b=Workbook();s=b.active;s.title='المصروفات';s.sheet_view.rightToLeft=True;s.freeze_panes='A2'
            if head:s.append(head)
            for row in rows:
                s.append(row)
                for cell in s[s.max_row]:
                    if isinstance(cell.value,str):cell.data_type='s'
                    elif isinstance(cell.value,Decimal):cell.number_format='#,##0.00'
            if head:
                for cell in s[1]:
                    cell.font=Font(bold=True,color='FFFFFF');cell.fill=PatternFill('solid',fgColor='A62C3A');s.column_dimensions[cell.column_letter].width=22
                s.auto_filter.ref=s.dimensions
            if summary is not None:
                meta=b.create_sheet('الملخص')
                meta.sheet_view.rightToLeft=True
                meta.append(('نوع تاريخ التصفية',basis_label))
                meta.append(('من تاريخ',str(c.get('start') or 'الكل')))
                meta.append(('إلى تاريخ',str(c.get('end') or 'الكل')))
                for label,value in summary:
                    meta.append((label,value))
                    meta.cell(meta.max_row,2).number_format='#,##0.00'
                meta.column_dimensions['A'].width=28;meta.column_dimensions['B'].width=30
            out=BytesIO();b.save(out)
            data=out.getvalue()
            contenttype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
        else:
            html=render_to_string('ops/report_print.html',{'heading':dict(TYPES)[c.get('kind') or 'expenses'],'head':head,'rows':rows,'summary':summary,'basis_label':basis_label,'start':c.get('start'),'end':c.get('end')})
            data=HTML(string=html).write_pdf()
            contenttype='application/pdf'
        response=HttpResponse(data,content_type=contenttype)
        response['Content-Disposition']=f'attachment; filename="maschine-report.{mode}"'
        return response
    query=r.GET.copy()
    query.pop('format',None)
    return render(r,'ops/reports.html',dict(title='التقارير',filters=filters,head=head,rows=rows,query=query.urlencode(),truncated=truncated,summary=summary,basis_label=basis_label))
