import json
import threading
import unittest
from http.client import HTTPConnection
from pathlib import Path
from unittest.mock import MagicMock, call

from demo.__main__ import Demo, Server, main
from demo.gpio import LOCAL_LED, RGB_LED, board_led
from service.backends import oracle
from service.errors import CallError

CONFIG = json.loads((Path(__file__).resolve().parents[1] / "configs/demo.json").read_text())


class DemoTests(unittest.TestCase):
    def test_browser_api_mock_preset_and_auth(self):
        model = MagicMock()
        model.call.side_effect = lambda _p, s, *_args: oracle(s)
        led = MagicMock()
        demo = Demo(CONFIG, model, mock=True, led=led)
        with Server(("127.0.0.1", 0), demo, "test-token") as server:
            thread = threading.Thread(target=server.serve_forever)
            thread.start()
            conn = HTTPConnection("127.0.0.1", server.server_port, timeout=5)

            def request(method, path, data=None, authorized=True):
                headers = {"Content-Type": "application/json"}
                if authorized:
                    headers["Authorization"] = "Bearer test-token"
                conn.request(method, path, body=data, headers=headers)
                response = conn.getresponse()
                return response.status, response.read()

            try:
                self.assertEqual(request("GET", "/")[0], 200)
                self.assertEqual(request("GET", "/api/state", authorized=False)[0], 403)
                body = json.dumps({"architecture": "local", "case": "AI01"})
                self.assertEqual(request("POST", "/api/request", body, authorized=False)[0], 403)
                self.assertEqual(request("POST", "/api/request", '{"text":"\\ud800"}')[0], 400)
                self.assertFalse(model.call.called)
                status, result = request("POST", "/api/request", body)
                self.assertEqual(status, 200)
                self.assertEqual(json.loads(result)["changes"], {"HVAC_POWER": True})
                self.assertTrue(
                    json.loads(request("GET", "/api/state")[1])["vehicle"]["HVAC_POWER"]
                )
                led.assert_not_called()
            finally:
                conn.close()
                server.shutdown()
                thread.join()

    def test_rgb_tracks_local_to_cloud_and_applies_preference(self):
        model, gpio = MagicMock(), MagicMock()
        pins = list(RGB_LED.values())

        def infer(provider, scenario, *_args):
            self.assertEqual(gpio.output.call_args, call(RGB_LED[provider], gpio.HIGH))
            return oracle(scenario)

        model.call.side_effect = infer
        with board_led(gpio, RGB_LED) as light:
            demo = Demo(CONFIG, model, mock=False, cloud=True, led=light)
            status, result = demo.request({"architecture": "selective", "case": "AI21"})
            self.assertEqual(status, 200)
            self.assertEqual(
                gpio.output.call_args_list,
                [
                    call(pins, gpio.LOW),
                    call(31, gpio.HIGH),
                    call(pins, gpio.LOW),
                    call(pins, gpio.LOW),
                    call(33, gpio.HIGH),
                    call(pins, gpio.LOW),
                ],
            )
        self.assertEqual(result["fallback_reason"], "subjective_or_implicit_intent")
        self.assertEqual(result["changes"], {"HVAC_TEMP": 23})
        gpio.cleanup.assert_called_once_with(pins)

    def test_cloud_timeout_turns_light_off_and_keeps_state(self):
        model, light = MagicMock(), MagicMock()
        model.call.side_effect = CallError("transport_or_timeout")
        demo = Demo(CONFIG, model, mock=False, cloud=True, led=light)
        _, result = demo.request({"architecture": "cloud", "case": "AI01"})
        self.assertEqual(result["error"], "transport_or_timeout")
        self.assertFalse(demo.snapshot()["vehicle"]["HVAC_POWER"])
        self.assertEqual(light.call_args_list, [call("cloud"), call(None)])

    def test_live_failure_does_not_apply_candidate_or_leave_led_on(self):
        model, led = MagicMock(), MagicMock()
        invalid = {
            **oracle(Demo(CONFIG, model, mock=False).scenario),
            "commands": [{"function": "HVAC_TEMP", "value": 100}],
        }
        model.call.return_value = invalid
        demo = Demo(CONFIG, model, mock=False, led=led)
        status, result = demo.request({"architecture": "local", "case": "AI01"})
        self.assertEqual(status, 200)
        self.assertIn("error", result)
        self.assertFalse(demo.snapshot()["vehicle"]["HVAC_POWER"])
        self.assertEqual(led.call_args_list, [call("local"), call(None)])
        self.assertEqual(demo.request({"architecture": "cloud", "case": "AI01"})[0], 400)

    def test_board_mode_and_cleanup_on_exception(self):
        gpio = MagicMock()
        with self.assertRaises(KeyboardInterrupt), board_led(gpio, LOCAL_LED) as light:
            light("cloud")
            light("local")
            raise KeyboardInterrupt
        gpio.setmode.assert_called_once_with(gpio.BOARD)
        gpio.setup.assert_called_once_with(11, gpio.OUT, initial=gpio.LOW)
        self.assertEqual(
            gpio.output.call_args_list,
            [
                call([11], gpio.LOW),
                call([11], gpio.LOW),
                call(11, gpio.HIGH),
                call([11], gpio.LOW),
            ],
        )
        gpio.cleanup.assert_called_once_with([11])

    def test_partial_rgb_setup_releases_first_pin(self):
        gpio = MagicMock()
        gpio.setup.side_effect = [None, RuntimeError("pin unavailable")]
        with self.assertRaisesRegex(RuntimeError, "pin unavailable"), board_led(gpio, RGB_LED):
            self.fail("GPIO setup should fail before the demo starts")
        gpio.output.assert_called_once_with([31], gpio.LOW)
        gpio.cleanup.assert_called_once_with([31])

    def test_rgb_requires_live_and_excludes_single_led(self):
        for flags in (["--mock", "--gpio-rgb"], ["--live", "--gpio-rgb", "--gpio-led"]):
            with self.subTest(flags=flags), self.assertRaises(SystemExit) as error:
                main(flags)
            self.assertEqual(error.exception.code, 2)
