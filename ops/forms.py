import re, io, uuid
from decimal import Decimal
from django import forms
from django.core.files.base import ContentFile
from django.contrib.auth.password_validation import validate_password
from django.utils import timezone
from PIL import Image, ImageOps, UnidentifiedImageError
from .models import Expense, Job, AdvanceRequest, User, Role, Doc, PermissionRequest

def mobile(value):
    value=re.sub(r'[\s()-]+','',value)
    value=value.translate(str.maketrans('٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹','01234567890123456789'))
    if value.startswith('0020'): value='+'+value[2:]
    if re.fullmatch(r'01[0125][0-9]{8}',value): value='+20'+value[1:]
    if not re.fullmatch(r'\+[1-9][0-9]{7,14}',value):
        raise forms.ValidationError('اكتب رقم موبايل صحيح مع كود الدولة.')
    return value

class LoginForm(forms.Form):
    username=forms.CharField(label='رقم الموبايل',max_length=32,widget=forms.TextInput(attrs={'autocomplete':'username','inputmode':'tel','dir':'ltr'}))
    password=forms.CharField(label='كلمة المرور',max_length=256,widget=forms.PasswordInput(attrs={'autocomplete':'current-password'}))
    def clean_username(self): return mobile(self.cleaned_data['username'])

class ExpenseForm(forms.ModelForm):
    revision=forms.IntegerField(required=False,widget=forms.HiddenInput)
    picture=forms.FileField(label='صورة إيصال جديدة (اختيارية)',required=False,widget=forms.ClearableFileInput(attrs={'accept':'image/jpeg,image/png,image/webp'}))
    class Meta:
        model=Expense
        fields=['kind','job','category','supplier','amount','spent_on','method','source','document','doc_detail','notes']
        widgets={'spent_on':forms.DateInput(format='%Y-%m-%d',attrs={'type':'date'}),'notes':forms.Textarea(attrs={'rows':3})}
    def __init__(self,*args,employee,**kwargs):
        super().__init__(*args,**kwargs)
        jobs=employee.jobs.filter(is_open=True)
        old=self.instance.job_id
        self.fields['job'].queryset=jobs if not old else Job.objects.filter(pk__in=[old,*jobs.values_list('pk',flat=True)])
        self.fields['revision'].initial=self.instance.revision
    def clean_amount(self):
        n=self.cleaned_data['amount']
        if n<=0: raise forms.ValidationError('المبلغ لازم يكون أكبر من صفر.')
        return n
    def clean_spent_on(self):
        d=self.cleaned_data['spent_on']
        if d>timezone.localdate(): raise forms.ValidationError('التاريخ لا يمكن أن يكون في المستقبل.')
        return d
    def clean_picture(self):
        f=self.cleaned_data.get('picture')
        if not f: return None
        if f.size>5*1024*1024: raise forms.ValidationError('الحد الأقصى ٥ ميجابايت.')
        try:
            with Image.open(f) as img:
                if img.format not in ('JPEG','PNG','WEBP') or getattr(img,'is_animated',False) or img.width*img.height>16_000_000:
                    raise ValueError()
                img=ImageOps.exif_transpose(img)
                img.thumbnail((2100,2100))
                b=io.BytesIO()
                img.convert('RGB').save(b,format='JPEG',quality=87)
                return ContentFile(b.getvalue(),name=uuid.uuid4().hex+'.jpg')
        except (OSError,UnidentifiedImageError,ValueError,Image.DecompressionBombError):
            raise forms.ValidationError('ارفع صورة JPEG أو PNG أو WebP سليمة.')
    def clean(self):
        c=super().clean()
        if c.get('kind')=='job' and not c.get('job'): self.add_error('job','اختار عمل مرتبط بالمصروف.')
        if c.get('kind')=='general': c['job']=None
        return c

class JobForm(forms.ModelForm):
    class Meta:
        model=Job
        fields=['name','client','is_open','members']
    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        self.fields['members'].queryset=User.objects.filter(is_active=True,role__in=[Role.EMPLOYEE,Role.ACCOUNTANT]).order_by('first_name')

class AccountForm(forms.Form):
    name=forms.CharField(label='اسم الموظف',max_length=150)
    phone=forms.CharField(label='الموبايل',max_length=32)
    role=forms.ChoiceField(label='الدور',choices=[(Role.EMPLOYEE,'موظف'),(Role.ACCOUNTANT,'محاسب')])
    password=forms.CharField(label='كلمة مرور مؤقتة',max_length=256,widget=forms.PasswordInput(attrs={'autocomplete':'new-password'}))
    def clean_phone(self):
        p=mobile(self.cleaned_data['phone'])
        if User.objects.filter(username=p).exists(): raise forms.ValidationError('هذا الرقم مستخدم.')
        return p
    def clean(self):
        c=super().clean()
        if c.get('password'):
            try: validate_password(c['password'],User(username=c.get('phone',''),first_name=c.get('name','')))
            except forms.ValidationError as e: self.add_error('password',e)
        return c

class TempPassword(forms.Form):
    password=forms.CharField(label='كلمة مرور مؤقتة',max_length=256,widget=forms.PasswordInput(attrs={'autocomplete':'new-password'}))
    def __init__(self,*args,subject,**kwargs):
        self.subject=subject
        super().__init__(*args,**kwargs)
    def clean_password(self):
        p=self.cleaned_data['password']
        validate_password(p,self.subject)
        return p

class AdvanceForm(forms.ModelForm):
    reason=forms.CharField(label='سبب طلب العهدة',max_length=250,widget=forms.TextInput(attrs={'placeholder':'مثال: مصروفات تجهيز شغلانة'}))
    class Meta:
        model=AdvanceRequest
        fields=['amount','reason']
    def clean_amount(self):
        n=self.cleaned_data['amount']
        if n<=0: raise forms.ValidationError('المبلغ لازم يكون أكبر من صفر.')
        return n

class PermissionForm(forms.ModelForm):
    class Meta:
        model=PermissionRequest
        fields=['subject','new_role','reason']
        labels={'subject':'المستخدم','new_role':'الدور المطلوب','reason':'سبب الطلب'}
    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        self.fields['subject'].queryset=User.objects.filter(is_active=True).exclude(role=Role.OWNER)
    def clean(self):
        c=super().clean()
        if c.get('subject') and c['subject'].role==c.get('new_role'):
            self.add_error('new_role','المستخدم له نفس الدور بالفعل.')
        return c

class DateForm(forms.Form):
    date=forms.DateField(label='تاريخ العملية',initial=timezone.localdate,widget=forms.DateInput(format='%Y-%m-%d',attrs={'type':'date'}))
    def clean_date(self):
        d=self.cleaned_data['date']
        if d>timezone.localdate(): raise forms.ValidationError('التاريخ لا يمكن أن يكون في المستقبل.')
        return d
