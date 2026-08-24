"""
gamification Django application initialization.
"""

from django.apps import AppConfig


class GamificationConfig(AppConfig):
    """
    Configuration for the gamification Django application.
    """

    name = 'gamification'
    verbose_name = 'Gamification'
    default_auto_field = 'django.db.models.BigAutoField'

    def ready(self):
        """
        Connect signal receivers once Django has finished loading apps.

        Guarded by ``ImportError``: the receivers attach to edx-platform's
        grades signals, the completion library, and openedx_events, none
        of which are installed in this repo's own standalone test
        environment. Inside an actual edx-platform install (via the
        tutor-contrib-gamification plugin) all three are present and this
        connects for real.
        """
        try:
            from gamification.receivers import connect_receivers
            connect_receivers()
        except ImportError:
            pass
