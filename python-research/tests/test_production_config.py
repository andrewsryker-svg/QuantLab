"""Fail-closed hosted configuration and offline preflight regression tests."""
from contextlib import ExitStack, contextmanager
from importlib.util import find_spec
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

from intelligence import pilot
from intelligence.production_config import REQUIRED, validate
from intelligence.postgres import PostgresError

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import deployment_preflight as preflight


def configuration():
    return {**preflight.FIXED, "QUANTLAB_POSTGRES_DSN": "host=db.example user=web dbname=archive password=synthetic",
            "QUANTLAB_PUBLIC_ORIGIN": "https://app.example", "QUANTLAB_AUTH0_CLIENT_ID": "public-client",
            "QUANTLAB_OIDC_ISSUER": "https://identity.example/",
            "QUANTLAB_OIDC_JWKS_URL": "https://identity.example/.well-known/jwks.json",
            "QUANTLAB_OIDC_AUDIENCE": "urn:quantlab:test", "QUANTLAB_API_ROLES": '{"subject":"viewer"}'}


@unittest.skipUnless(find_spec("psycopg"), "optional PostgreSQL driver unavailable")
class HostedConfigurationTests(unittest.TestCase):
    def test_valid_config_requires_no_network(self):
        with patch.object(pilot, "Archive") as archive, patch("jwt.PyJWKClient.fetch_data") as fetch:
            self.assertEqual(validate(configuration())[-1].subjects, {"subject": "viewer"})
            archive.assert_not_called()
            fetch.assert_not_called()

    def test_each_required_setting_fails_closed(self):
        for key in REQUIRED:
            with self.subTest(key=key), patch.dict(os.environ, configuration(), clear=True):
                del os.environ[key]
                with self.assertRaisesRegex(ValueError, key):
                    pilot.create_app()

    def test_invalid_configuration_is_sanitized(self):
        cases = {"QUANTLAB_POSTGRES_DSN": ["bad secret-marker=oops", "host=db.example user=web dbname=archive sslmode=require", "host=ep-test-pooler.example user=web dbname=archive"],
                 "QUANTLAB_OIDC_ISSUER": ["http://identity.example/", "https://identity.example", "https://identity.example:443/"],
                 "QUANTLAB_OIDC_JWKS_URL": ["https://other.example/.well-known/jwks.json", "https://identity.example/keys"],
                 "QUANTLAB_OIDC_AUDIENCE": ["public-client", "https://identity.example/", "https://secret-marker@api.example"],
                 "QUANTLAB_API_ROLES": ["secret-marker", '{"subject":"owner"}'],
                 "QUANTLAB_PUBLIC_ORIGIN": ["https://app.example/", "http://app.example"],
                 "QUANTLAB_HOSTED_LIMITS": ["false"], "QUANTLAB_REQUIRE_VERIFIED_DB_TLS": ["false"],
                 "PGSSLMODE": ["require"], "PGSSLROOTCERT": ["relative-ca.pem"], "QUANTLAB_ARCHIVE_BACKEND": ["sqlite"]}
        for key, values in cases.items():
            for value in values:
                with self.subTest(key=key), self.assertRaises(ValueError) as error:
                    validate({**configuration(), key: value})
                self.assertNotIn("secret-marker", str(error.exception))

    def test_verified_dsn_sets_explicit_libpq_options(self):
        from intelligence.production_config import verified_dsn
        from psycopg.conninfo import conninfo_to_dict
        env = configuration()
        options = conninfo_to_dict(verified_dsn(env["QUANTLAB_POSTGRES_DSN"], env))
        self.assertEqual(options["sslmode"], "verify-full")
        self.assertEqual(options["gssencmode"], "disable")
        self.assertEqual(options["sslrootcert"], env["PGSSLROOTCERT"])

    def test_connection_capacity_and_recovery(self):
        @contextmanager
        def factory():
            yield object()

        connect = pilot.bounded_archive_factory(factory)
        with ExitStack() as stack:
            for _ in range(4):
                stack.enter_context(connect())
            with self.assertRaises(PostgresError), connect():
                self.fail("Exceeded the connection capacity")
        with connect():
            pass
        with self.assertRaises(RuntimeError), connect():
            raise RuntimeError("fixture")
        with ExitStack() as stack:
            for _ in range(4):
                stack.enter_context(connect())


class PreflightTests(unittest.TestCase):
    def test_blueprint_rejects_paid_or_extra_resources(self):
        import copy
        service = {"name": "quantlab-pilot", "type": "web", "runtime": "docker", "region": "ohio",
                   "plan": "free", "numInstances": 1, "autoDeployTrigger": "off", "healthCheckPath": "/api/v1/health",
                   "envVars": [{"key": k, "value": preflight.FIXED[k]} if k in preflight.FIXED else {"key": k, "sync": False} for k in REQUIRED]}
        valid = {"services": [service]}
        self.assertEqual(preflight.check_blueprint(valid), [])
        for key, value in (("plan", "starter"), ("disk", {}), ("numInstances", 2), ("envVars", [])):
            invalid = copy.deepcopy(valid)
            invalid["services"][0][key] = value
            self.assertTrue(preflight.check_blueprint(invalid))
        self.assertTrue(preflight.check_blueprint({**valid, "databases": [{}]}))

    @unittest.skipUnless(find_spec("yaml"), "install requirements-deployment.txt for full preflight validation")
    def test_repository_preflight(self):
        self.assertEqual(preflight.check_files(ROOT), [])
        self.assertEqual(preflight.check_git(ROOT)[0], [])
