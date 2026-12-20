import getpass
from django.core.management.base import BaseCommand, CommandError
from django.core.exceptions import ValidationError
from django.contrib.auth.password_validation import validate_password
from django.db import transaction
from ops.models import User, Role
from ops.forms import mobile
from ops.services import audit

class Command(BaseCommand):
    help='Reset an owner password with authorized shell access; existing sessions are invalidated.'
    def handle(self,*args,**opts):
        try: phone=mobile(input('Owner mobile: ').strip())
        except ValidationError as e:raise CommandError(str(e))
        with transaction.atomic():
            try: u=User.objects.select_for_update().get(username=phone,role=Role.OWNER,is_active=True)
            except User.DoesNotExist:raise CommandError('Active owner not found.')
            p=getpass.getpass('New owner password: ')
            if p!=getpass.getpass('Confirm password: '):raise CommandError('Passwords do not match.')
            try: validate_password(p,u)
            except ValidationError as e:raise CommandError(str(e))
            u.set_password(p);u.save(update_fields=['password'])
            audit(u,'employee.owner_shell_reset',u.pk)
        self.stdout.write(self.style.SUCCESS('Owner password updated.'))
