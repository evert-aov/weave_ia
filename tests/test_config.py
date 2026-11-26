"""Pruebas de configuración aisladas del entorno local."""

import unittest

from app.config import Settings


class SettingsTests(unittest.TestCase):
    """Verifica la frontera de configuración sin leer el .env local."""

    def test_requires_internal_service_token(self):
        """No permite iniciar una frontera interna sin un secreto dedicado."""
        with self.assertRaisesRegex(ValueError, "AI_SERVICE_TOKEN"):
            Settings(_env_file=None).service_token

    def test_uses_explicit_internal_service_token(self):
        """Mantiene el token separado de las credenciales de Google."""
        settings = Settings(_env_file=None, ai_service_token="bridge-secret")
        self.assertEqual(settings.service_token, "bridge-secret")

    def test_mongodb_uri_uses_weave_database_and_redacts_credentials(self):
        settings = Settings(_env_file=None, mongodb_uri="mongodb://test-user:PRIVATE_PASSWORD@localhost:27017/weave_db")
        self.assertTrue(settings.mongodb_uri.get_secret_value().endswith("/weave_db"))
        self.assertNotIn("PRIVATE_PASSWORD", repr(settings))
