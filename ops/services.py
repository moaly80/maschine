from decimal import Decimal
from django.db.models import Sum
from django.core.exceptions import PermissionDenied, ValidationError
from .models import *

THRESHOLD=Decimal('1000.00')
ZERO=Decimal('0.00')
def audit(actor,action,target,**details):
    Audit.objects.create(actor=actor,action=action,target=str(target),details=details)
def total(items,column='amount'):
    return items.aggregate(amount=Sum(column))['amount'] or ZERO
def balance(a):
    funds=total(a.transfers.all())
    spent=total(a.expenses.filter(state=State.APPROVED))
    latest=a.transfers.order_by('-transferred_on','-id').first()
    return {'advance':a,'funds':funds,'spent':spent,'balance':funds-spent,'latest':latest}
def staff(user):
    return user.role in (Role.OWNER,Role.ACCOUNTANT)
def snapshot(e):
    return {k:str(getattr(e,k)) for k in ('kind','job_id','category','supplier','amount','spent_on','method','source','document','doc_detail','notes','receipt','advance_id','state','revision','paid_on','cancel_state')}
def transition(user,e,action,note='',payment=None):
    if e.cancel_state=='pending' and action not in ('cancel_accept','cancel_decline'):
        raise ValidationError('البت في الإلغاء أولًا.')
    if action=='review':
        if not staff(user) or e.state!=State.SUBMITTED or user.pk==e.employee_id: raise PermissionDenied
        if e.amount>THRESHOLD and user.role!=Role.ACCOUNTANT: raise PermissionDenied
        e.state=State.APPROVED if e.amount<=THRESHOLD else State.ESCALATED
    elif action=='approve':
        if user.role!=Role.OWNER or e.state!=State.ESCALATED: raise PermissionDenied
        e.state=State.APPROVED
    elif action=='reject':
        if not ((staff(user) and e.state==State.SUBMITTED) or (user.role==Role.OWNER and e.state==State.ESCALATED)): raise PermissionDenied
        if not note: raise ValidationError('اكتب سبب الرفض.')
        e.state=State.REJECTED
    elif action=='cancel_request':
        if user.pk!=e.employee_id or e.state not in (State.DRAFT,State.SUBMITTED,State.ESCALATED,State.APPROVED): raise PermissionDenied
        if not note: raise ValidationError('اكتب سبب طلب الإلغاء.')
        e.cancel_state='pending';e.cancel_reason=note
    elif action in ('cancel_accept','cancel_decline'):
        if not staff(user) or e.cancel_state!='pending': raise PermissionDenied
        if not note: raise ValidationError('اكتب سبب القرار. لو تم الدفع سجّل تسوية المبلغ في السبب أولًا.')
        if action=='cancel_accept':
            if e.advance_id and e.advance.closed_at and e.state==State.APPROVED:
                raise ValidationError('لا يمكن تعديل رصيد عهدة مقفولة من خلال الإلغاء.')
            if e.paid_on:
                e.paid_before_cancel=e.paid_on
                e.paid_on=None
            e.state=State.CANCELLED;e.cancel_state='accepted'
        else:
            e.cancel_state='declined'
    elif action=='paid':
        if not staff(user) or e.state!=State.APPROVED or e.paid_on: raise PermissionDenied
        if not payment or payment<e.spent_on: raise ValidationError('تاريخ الدفع لا يسبق تاريخ المصروف.')
        e.paid_on=payment
    else: raise PermissionDenied
    e.revision+=1
    e.save()
    audit(user,'expense.'+action,e.pk,state=e.state,amount=str(e.amount),advance=e.advance_id,note=note,paid_on=str(e.paid_on),prior_paid_on=str(e.paid_before_cancel))
