import getpass
from django.core.management.base import BaseCommand, CommandError
from django.core.exceptions import ValidationError
from django.contrib.auth.password_validation import validate_password
from django.db import transaction
from ops.models import User, Role
from ops.forms import mobile
from ops.services import audit

class Command(BaseCommand):
    help='Create the initial owner interactively. Never pass a password on the command line.'
    def handle(self,*args,**opts):
        try: phone=mobile(input('Owner mobile (+country code): ').strip())
        except ValidationError as e:raise CommandError(str(e))
        name=input('Owner name: ').strip()
        if not name or len(name)>150:raise CommandError('Enter a valid owner name.')
        if User.objects.filter(username=phone).exists():raise CommandError('Mobile already exists.')
        first=getpass.getpass('New owner password: ')
        if first!=getpass.getpass('Confirm password: '):raise CommandError('Passwords do not match.')
        u=User(username=phone,first_name=name,role=Role.OWNER)
        try: validate_password(first,u)
        except ValidationError as e:raise CommandError(str(e))
        u.set_password(first)
        with transaction.atomic():
            u.save()
            audit(u,'employee.owner_initialized',u.pk)
        self.stdout.write(self.style.SUCCESS('Owner account created.'))
