from django.db import migrations


def give_each_profile_a_household(apps, schema_editor):
    Household = apps.get_model('karma', 'Household')
    Profile = apps.get_model('karma', 'Profile')
    for profile in Profile.objects.filter(household__isnull=True):
        profile.household = Household.objects.create()
        profile.save(update_fields=['household'])


def remove_households(apps, schema_editor):
    apps.get_model('karma', 'Profile').objects.update(household=None)
    apps.get_model('karma', 'Household').objects.all().delete()


class Migration(migrations.Migration):

    dependencies = [
        ('karma', '0004_household'),
    ]

    operations = [
        migrations.RunPython(give_each_profile_a_household, remove_households),
    ]
