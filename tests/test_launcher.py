"""Verifica los puertos y la recarga del punto de entrada local/Docker."""

import unittest
from unittest.mock import patch

from app.__main__ import main


class LauncherTests(unittest.TestCase):
    def test_defaults_to_weave_ai_port(self):
        with patch.dict("os.environ", {}, clear=True), patch("sys.argv", ["app"]), patch("app.__main__.uvicorn.run") as run:
            main()
        run.assert_called_once_with("app.main:create_app", factory=True, host="127.0.0.1", port=5002, reload=False)

    def test_docker_reload_and_explicit_port_override(self):
        with patch.dict("os.environ", {"UVICORN_PORT": "5090"}, clear=True), patch("sys.argv", ["app", "--host", "0.0.0.0", "--port", "5002", "--reload"]), patch("app.__main__.uvicorn.run") as run:
            main()
        run.assert_called_once_with("app.main:create_app", factory=True, host="0.0.0.0", port=5002, reload=True)

    def test_environment_overrides_default_port(self):
        with patch.dict("os.environ", {"UVICORN_PORT": "5090"}, clear=True), patch("sys.argv", ["app"]), patch("app.__main__.uvicorn.run") as run:
            main()
        self.assertEqual(run.call_args.kwargs["port"], 5090)

    def test_invalid_port_is_rejected_before_starting(self):
        with patch.dict("os.environ", {}, clear=True), patch("sys.argv", ["app", "--port", "70000"]), patch("app.__main__.uvicorn.run") as run:
            with self.assertRaises(SystemExit):
                main()
        run.assert_not_called()
