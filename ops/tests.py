from decimal import Decimal
from io import BytesIO
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection, transaction, DatabaseError
from django.test import TestCase, Client, override_settings
from django.utils import timezone
from openpyxl import load_workbook
from PIL import Image
from .models import *
from .services import balance

PASSWORD='Practical-demo-Only-9247!'
class Flows(TestCase):
    @classmethod
    def setUpTestData(cls):
        for i,role in enumerate([Role.OWNER,Role.ACCOUNTANT,Role.EMPLOYEE,Role.EMPLOYEE],1):
            u=User.objects.create_user(username=f'+20110000000{i}',first_name=f'Account {i}',role=role,password=PASSWORD)
            setattr(cls, ['owner','accountant','employee','other'][i-1],u)
        cls.job=Job.objects.create(name='مشروع اختبار',client='عميل تجريبي')
        cls.job.members.set([cls.employee,cls.other])
        cls.hidden=Job.objects.create(name='غير معيّن',client='شركة')
        cls.date=str(timezone.localdate())
    def as_user(self,u):
        self.client.force_login(u)
        return self.client
    def payload(self,**kw):
        return dict(dict(kind='job',job=self.job.pk,category='print',supplier='مطبعة تجريبية',amount='1000.00',spent_on=self.date,method='cash',source='personal',document='tax',doc_detail='INV-123',intent='submit'),**kw)
    def expense(self,**kw):
        out=self.as_user(self.employee).post('/expenses/new/',self.payload(**kw))
        self.assertEqual(out.status_code,302,out.content[:500])
        return Expense.objects.latest('id')
    def act(self,u,e,verb,**kw):
        e.refresh_from_db()
        return self.as_user(u).post(f'/expenses/{e.pk}/action/',dict(action=verb,revision=e.revision,**kw))
    def test_login_via_local_number_password_hash_audited(self):
        resp=self.client.post('/login/',{'username':'01100000003','password':PASSWORD},follow=True)
        self.assertContains(resp,'لوحة المتابعة')
        self.assertNotEqual(self.employee.password,PASSWORD)
        self.assertTrue(Audit.objects.filter(action='auth.login',actor=self.employee).exists())
    def test_csrf_required(self):
        c=Client(enforce_csrf_checks=True)
        self.assertEqual(c.post('/login/',{'username':self.employee.username,'password':PASSWORD}).status_code,403)
    def test_limit_and_paid_separate(self):
        e=self.expense()
        self.assertEqual(self.act(self.accountant,e,'review').status_code,302)
        e.refresh_from_db()
        self.assertEqual(e.state,State.APPROVED);self.assertTrue(e.due);self.assertIsNone(e.paid_on)
        self.assertEqual(self.act(self.accountant,e,'paid',date=self.date).status_code,302)
        e.refresh_from_db()
        self.assertFalse(e.due);self.assertIsNotNone(e.paid_on)
    def test_high_amount_requires_both_and_other_session_reads(self):
        e=self.expense(amount='1000.01')
        self.assertEqual(self.act(self.owner,e,'approve').status_code,403)
        self.assertEqual(self.act(self.owner,e,'review').status_code,403)
        self.assertEqual(self.act(self.accountant,e,'review').status_code,302)
        e.refresh_from_db()
        self.assertEqual(e.state,State.ESCALATED)
        self.assertFalse(Expense.objects.filter(job=self.job,state=State.APPROVED).exists())
        self.assertEqual(self.act(self.accountant,e,'approve').status_code,403)
        self.assertEqual(self.act(self.owner,e,'approve').status_code,302)
        new=Client();new.force_login(self.employee)
        self.assertContains(new.get(f'/expenses/{e.pk}/'),'معتمد')
    def test_scope_private_expense_image_jobs_and_reports(self):
        b=BytesIO();Image.new('RGB',(9,11)).save(b,'PNG')
        e=self.expense(picture=SimpleUploadedFile('test.png',b.getvalue(),'image/png'))
        self.act(self.accountant,e,'review')
        new=self.as_user(self.other)
        self.assertEqual(new.get(f'/expenses/{e.pk}/').status_code,404)
        self.assertEqual(new.get(f'/expenses/{e.pk}/receipt/').status_code,404)
        self.assertEqual(new.get('/reports/').status_code,403)
        self.assertNotContains(new.get(f'/jobs/{self.job.pk}/'),'مطبعة تجريبية')
        self.assertEqual(new.get(f'/jobs/{self.hidden.pk}/').status_code,404)
        receipt=self.as_user(self.accountant).get(f'/expenses/{e.pk}/receipt/')
        self.assertEqual(receipt.status_code,200)
        self.assertEqual(receipt['Content-Type'],'image/jpeg')
        self.assertIn('no-store',receipt['Cache-Control'])
        self.assertTrue(b''.join(receipt.streaming_content).startswith(b'\xff\xd8'))
    def test_validation_unassigned_closed_and_missing_doc(self):
        for data in [dict(job=self.hidden.pk),dict(doc_detail=''),dict(amount='0'),dict(amount='2.555')]:
            r=self.as_user(self.employee).post('/expenses/new/',self.payload(**data))
            self.assertEqual(r.status_code,200)
        self.assertEqual(Expense.objects.count(),0)
        self.job.is_open=False;self.job.save()
        self.assertEqual(self.as_user(self.employee).post('/expenses/new/',self.payload()).status_code,200)
        self.assertEqual(Expense.objects.count(),0)
    def test_edit_and_stale_verification(self):
        e=self.expense(intent='draft')
        self.assertEqual(e.state,State.DRAFT)
        self.assertEqual(self.as_user(self.employee).post(f'/expenses/{e.pk}/edit/',self.payload(revision=e.revision,amount='125')).status_code,302)
        stale=self.as_user(self.employee).post(f'/expenses/{e.pk}/edit/',self.payload(revision=e.revision,amount='500'))
        self.assertContains(stale,'السجل اتحدّث')
        self.act(self.accountant,e,'review')
        self.assertEqual(self.as_user(self.employee).get(f'/expenses/{e.pk}/edit/').status_code,404)
        self.assertTrue(Audit.objects.filter(action='expense.updated').exists())
    def test_advance_transfer_negative_and_cancel(self):
        resp=self.as_user(self.employee).post('/advances/new/',{'amount':'200','reason':'مصاريف المشروع'})
        self.assertEqual(resp.status_code,302)
        a=AdvanceRequest.objects.latest('id')
        self.assertEqual(self.as_user(self.accountant).post(f'/advances/requests/{a.pk}/',{'action':'approve'}).status_code,403)
        for action in ('approve','transfer'):
            self.assertEqual(self.as_user(self.owner).post(f'/advances/requests/{a.pk}/',{'action':action,'date':self.date}).status_code,302)
        account=Advance.objects.get(employee=self.employee)
        self.assertEqual(balance(account)['balance'],Decimal('200'))
        a2=AdvanceRequest.objects.create(employee=self.employee,amount=50,state='approved')
        self.as_user(self.owner).post(f'/advances/requests/{a2.pk}/',{'action':'transfer','date':self.date})
        self.assertEqual(Advance.objects.count(),1)
        e=self.expense(source='advance',amount='300')
        self.assertEqual(balance(account)['balance'],Decimal('250'))
        self.act(self.accountant,e,'review')
        self.assertEqual(balance(account)['balance'],Decimal('-50'))
        self.act(self.employee,e,'cancel_request',note='مكرر')
        self.act(self.accountant,e,'cancel_accept',note='تم التحقق')
        self.assertEqual(balance(account)['balance'],Decimal('250'))
    def test_exports_keep_cell_data_not_formula(self):
        e=self.expense(supplier='=1+2');self.act(self.accountant,e,'review')
        client=self.as_user(self.owner)
        x=client.get('/reports/?format=xlsx&kind=approved')
        self.assertEqual(x.status_code,200)
        sheet=load_workbook(BytesIO(x.content)).active
        self.assertEqual(sheet['F2'].value,'=1+2');self.assertEqual(sheet['F2'].data_type,'s')
        p=client.get('/reports/?format=pdf&kind=approved')
        self.assertTrue(p.content.startswith(b'%PDF'))
    def test_owner_view_as_permissions_and_temp_reset(self):
        self.assertEqual(self.as_user(self.accountant).post(f'/people/{self.employee.pk}/view/').status_code,403)
        self.assertContains(self.as_user(self.owner).post(f'/people/{self.employee.pk}/view/'),'عرض رقابي فقط')
        self.assertTrue(Audit.objects.filter(actor=self.owner,action='employee.view_as',target=str(self.employee.pk)).exists())
        self.as_user(self.owner).post(f'/people/{self.employee.pk}/reset/',{'password':'Strong-temporary-pass-2026!'})
        self.employee.refresh_from_db();self.assertTrue(self.employee.must_change_password)
        self.assertRedirects(self.as_user(self.employee).get('/'),'/password/')
    def test_postgres_audit_blocked(self):
        if connection.vendor!='postgresql':self.skipTest('Requires PostgreSQL.')
        a=Audit.objects.create(actor=self.owner,action='test',target='test')
        with self.assertRaises(DatabaseError):
            with transaction.atomic():Audit.objects.filter(pk=a.pk).update(action='updated')
        with self.assertRaises(DatabaseError):
            with transaction.atomic():Audit.objects.filter(pk=a.pk).delete()
        a.refresh_from_db();self.assertEqual(a.action,'test')
    def test_pages_and_manifest(self):
        for u,paths in [(self.employee,['/','/expenses/','/advances/','/jobs/','/password/']),
                        (self.owner,['/people/','/reports/','/audit/','/jobs/new/']),
                        (self.accountant,['/people/','/permissions/new/'])]:
            for path in paths:
                self.assertEqual(self.as_user(u).get(path).status_code,200,path)
        m=self.client.get('/manifest.webmanifest').json()
        self.assertEqual(m['display'],'standalone');self.assertEqual(len(m['icons']),2)
        self.assertIn(b'never cache',self.client.get('/service-worker.js').content)

    def test_paid_report_uses_payment_not_incurred_date(self):
        from datetime import timedelta
        yesterday=str(timezone.localdate()-timedelta(days=1))
        paid=self.expense(spent_on=yesterday,supplier='تجربة مؤجل',amount='750')
        self.act(self.accountant,paid,'review')
        self.act(self.accountant,paid,'paid',date=self.date)
        waiting=self.expense(supplier='تجربة لسه ما اتدفعش',amount='100')
        self.act(self.accountant,waiting,'review')
        d=dict(start=self.date,end=self.date)
        c=self.as_user(self.owner)
        self.assertContains(c.get('/reports/',dict(d,kind='expenses')),'تجربة لسه ما اتدفعش')
        self.assertNotContains(c.get('/reports/',dict(d,kind='expenses')),'تجربة مؤجل')
        selected=c.get('/reports/',dict(d,kind='paid'))
        self.assertContains(selected,'تجربة مؤجل')
        self.assertNotContains(selected,'تجربة لسه ما اتدفعش')
        self.assertContains(selected,'حسب تاريخ الدفع الفعلي')
        self.assertEqual(selected.context['summary'][3][1],Decimal('750'))
        daily=c.get('/reports/',dict(d,kind='daily',basis='paid'))
        self.assertEqual(daily.context['rows'][0][0],self.date)
        x=c.get('/reports/',dict(d,kind='paid',format='xlsx'))
        book=load_workbook(BytesIO(x.content))
        self.assertEqual(book.active['F2'].value,'تجربة مؤجل')
        self.assertEqual(book['الملخص']['B1'].value,'حسب تاريخ الدفع الفعلي')
        self.assertEqual(book.active.max_row,2)
        pdf=c.get('/reports/',dict(d,kind='paid',format='pdf'))
        self.assertTrue(pdf.content.startswith(b'%PDF'))
    def test_report_has_status_kind_and_category_filters(self):
        self.expense(amount='101',supplier='شركة عامة',kind='general')
        self.expense(amount='201',supplier='شركة عمل')
        c=self.as_user(self.accountant)
        result=c.get('/reports/',{'scope':'general','status':'submitted','category':'print'})
        self.assertContains(result,'شركة عامة')
        self.assertNotContains(result,'شركة عمل')
        result=c.get('/reports/',{'kind':'category','scope':'job'})
        self.assertEqual(result.context['rows'][0][0],'طباعة')
        self.assertEqual(result.context['rows'][0][2],Decimal('201'))

    def test_original_logo_and_no_demo_login(self):
        p=self.client.get('/login/')
        self.assertContains(p,'brand-original.png')
        self.assertNotContains(p,'demoLogin')
