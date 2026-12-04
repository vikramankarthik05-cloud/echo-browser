import os

import django
from django.core.management import call_command


def main():
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "erp_project.settings")
    django.setup()
    call_command("migrate", interactive=False)


if __name__ == "__main__":
    main()
