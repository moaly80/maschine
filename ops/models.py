from django.db import models
from django.db.models import Q
from django.contrib.auth.models import AbstractUser
from django.utils import timezone

class Role(models.TextChoices):
    OWNER = 'owner','المالك'
    ACCOUNTANT = 'accountant','المحاسب'
    EMPLOYEE = 'employee','الموظف'

class User(AbstractUser):
    role = models.CharField(max_length=12, choices=Role.choices, default=Role.EMPLOYEE)
    must_change_password = models.BooleanField(default=False)
    def __str__(self):
        return self.get_full_name() or self.username

class Audit(models.Model):
    at = models.DateTimeField(auto_now_add=True, db_index=True)
    actor = models.ForeignKey(User, on_delete=models.PROTECT, null=True)
    action = models.CharField(max_length=50, db_index=True)
    target = models.CharField(max_length=100)
    details = models.JSONField(default=dict)
    class Meta:
        ordering = ['-id']

class LoginWindow(models.Model):
    key = models.CharField(max_length=80, primary_key=True)
    since = models.DateTimeField(default=timezone.now)
    failures = models.PositiveIntegerField(default=0)

class Job(models.Model):
    name = models.CharField('اسم العمل', max_length=150)
    client = models.CharField('العميل / الشركة', max_length=150)
    is_open = models.BooleanField('مفتوح', default=True)
    members = models.ManyToManyField(User, related_name='jobs', blank=True, verbose_name='الموظفون المعينون')
    @property
    def code(self):
        return f'MP-{self.pk:03}'
    def __str__(self):
        return f'{self.code} · {self.name}'

class Advance(models.Model):
    employee = models.ForeignKey(User, on_delete=models.PROTECT, related_name='advances')
    opened_at = models.DateTimeField(auto_now_add=True)
    closed_at = models.DateTimeField(null=True, blank=True)
    class Meta:
        constraints = [models.UniqueConstraint(fields=['employee'], condition=Q(closed_at__isnull=True), name='only_one_open_advance')]

class State(models.TextChoices):
    DRAFT='draft','مسودة'
    SUBMITTED='submitted','بانتظار المحاسب'
    ESCALATED='escalated','بانتظار المالك'
    APPROVED='approved','معتمد'
    REJECTED='rejected','مرفوض'
    CANCELLED='cancelled','ملغى'

class Category(models.TextChoices):
    PRINT='print','طباعة'
    MATERIAL='material','خامات'
    LABOR='labor','عمالة'
    TRANSPORT='transport','نقل'
    INSTALL='install','تركيب'
    MEALS='meals','وجبات'
    STAY='stay','إقامة'
    OFFICE='office','مستلزمات مكتبية'
    PURCHASE='purchase','مشتريات'
    OTHER='other','أخرى'

class Method(models.TextChoices):
    CASH='cash','نقدًا'
    CARD='card','بطاقة الشركة'
    BANK='bank','تحويل بنكي'
    WALLET='wallet','محفظة إلكترونية'
    OTHER='other','أخرى'

class Source(models.TextChoices):
    TREASURY='treasury','خزينة الشركة'
    BANK='bank','حساب الشركة البنكي'
    OWNER='owner','من مال المالك'
    PERSONAL='personal','من مال الموظف'
    ADVANCE='advance','من عُهدة الموظف'

class Doc(models.TextChoices):
    TAX='tax','فاتورة ضريبية'
    RECEIPT='receipt','إيصال عادي'
    NONE='none','بدون مستند'

class Expense(models.Model):
    employee=models.ForeignKey(User,on_delete=models.PROTECT,related_name='expenses')
    kind=models.CharField('نوع المصروف',max_length=7,choices=[('job','مصروف عمل'),('general','مصروف عام')])
    job=models.ForeignKey(Job,null=True,blank=True,on_delete=models.PROTECT,verbose_name='العمل')
    category=models.CharField('الفئة',max_length=12,choices=Category.choices)
    supplier=models.CharField('المورد / المحل',max_length=160)
    amount=models.DecimalField('المبلغ بالجنيه',max_digits=12,decimal_places=2)
    spent_on=models.DateField('تاريخ المصروف',default=timezone.localdate)
    method=models.CharField('طريقة الدفع',max_length=10,choices=Method.choices)
    source=models.CharField('مصدر الدفع',max_length=10,choices=Source.choices)
    document=models.CharField('نوع المستند',max_length=10,choices=Doc.choices)
    doc_detail=models.CharField('رقم الفاتورة / تفاصيل الإيصال / سبب عدم وجود مستند',max_length=250)
    receipt=models.FileField('صورة الإيصال (اختيارية)',upload_to='receipts/%Y/%m/',blank=True)
    notes=models.TextField('ملاحظات',blank=True,max_length=2000)
    advance=models.ForeignKey(Advance,null=True,blank=True,on_delete=models.PROTECT,related_name='expenses')
    state=models.CharField(max_length=10,choices=State.choices,default=State.DRAFT,db_index=True)
    paid_on=models.DateField(null=True,blank=True)
    paid_before_cancel=models.DateField(null=True,blank=True)
    cancel_state=models.CharField(max_length=10,choices=[('',''),('pending','طلب إلغاء'),('declined','الإلغاء مرفوض'),('accepted','الإلغاء مقبول')],blank=True,default='')
    cancel_reason=models.CharField(max_length=250,blank=True)
    revision=models.PositiveIntegerField(default=1)
    created_at=models.DateTimeField(auto_now_add=True)
    class Meta:
        ordering=['-spent_on','-id']
        indexes=[models.Index(fields=['employee','state']),models.Index(fields=['job','state'])]
        constraints=[models.CheckConstraint(condition=Q(amount__gt=0),name='expense_positive'), models.CheckConstraint(condition=Q(kind='job',job__isnull=False)|Q(kind='general',job__isnull=True),name='expense_kind_job_match')]
    @property
    def due(self):
        return self.state == State.APPROVED and self.source == Source.PERSONAL and not self.paid_on

class AdvanceRequest(models.Model):
    employee=models.ForeignKey(User,on_delete=models.PROTECT,related_name='advance_requests')
    amount=models.DecimalField('المبلغ بالجنيه',max_digits=12,decimal_places=2)
    reason=models.CharField('السبب',max_length=250,blank=True)
    state=models.CharField(max_length=12,default='pending',choices=[('pending','بانتظار المالك'),('approved','موافق عليه، لم يُحوّل'),('rejected','مرفوض'),('transferred','تم التحويل')])
    requested_at=models.DateTimeField(auto_now_add=True)
    class Meta:
        constraints=[models.CheckConstraint(condition=Q(amount__gt=0),name='advance_request_positive')]

class Transfer(models.Model):
    advance=models.ForeignKey(Advance,on_delete=models.PROTECT,related_name='transfers')
    request=models.OneToOneField(AdvanceRequest,on_delete=models.PROTECT,null=True,blank=True)
    amount=models.DecimalField(max_digits=12,decimal_places=2)
    transferred_on=models.DateField()
    class Meta:
        constraints=[models.CheckConstraint(condition=Q(amount__gt=0),name='transfer_positive')]

class PermissionRequest(models.Model):
    requester=models.ForeignKey(User,on_delete=models.PROTECT,related_name='permission_requests')
    subject=models.ForeignKey(User,on_delete=models.PROTECT,related_name='permission_subjects')
    new_role=models.CharField(max_length=12,choices=[(Role.ACCOUNTANT,'محاسب'),(Role.EMPLOYEE,'موظف')])
    reason=models.CharField(max_length=250)
    state=models.CharField(max_length=10,default='pending',choices=[('pending','بانتظار المالك'),('approved','مقبول'),('rejected','مرفوض')])
    created_at=models.DateTimeField(auto_now_add=True)
