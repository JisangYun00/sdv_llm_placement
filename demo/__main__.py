"""Jetson-hosted demo; never writes research logs or controls vehicle hardware."""

from __future__ import annotations

import argparse
import json
import secrets
import shutil
import signal
import subprocess
import time
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Lock, Thread
from typing import Any

from jsonschema import ValidationError

from core.command import validate
from core.metrics import parse_tegra
from core.plan import ARCHITECTURE_USES
from dataset import validate_dataset as ref
from demo.gpio import LOCAL_LED, RGB_LED, activity_led
from service.backends import Models, check_cloud
from service.errors import CallError
from service.manager import handle, new_route
from service.quota import Quota

PRESETS = ("AI01", "AI13", "AI14", "AI21", "AI23", "AI31", "AI33", "AI68")
CASES = {s["id"]: s for s in ref.scenarios if s["id"] in PRESETS}
PAGE = Path(__file__).with_name("page.html")


def error_kind(error):
    return getattr(error, "kind", type(error).__name__)


class Demo:
    def __init__(self, config, models, mock, cloud=False, led=None):
        self.config, self.models, self.mock, self.led = config, models, mock, led
        modes = ("local", "cloud", "selective") if cloud or mock else ("local",)
        self.architectures = [a for a in modes if a in ARCHITECTURE_USES]
        self.lock, self.job = Lock(), Lock()
        self.scenario = CASES["AI01"]
        self.number = 0
        self.current: dict[str, Any] = {}
        self.recent: list[dict] = []
        self.samples: list[dict] = []
        self.state = self.scenario["initial_state"]

    def snapshot(self):
        with self.lock:
            return {
                "mock": self.mock,
                "architectures": self.architectures,
                "vehicle": self.state,
                "presets": {case: CASES[case]["request"] for case in PRESETS},
                "current": self.current,
                "recent": self.recent,
                "samples": self.samples,
            }

    def publish(self, **fields):
        with self.lock:
            self.current = {**self.current, **fields}

    def add_sample(self, values):
        with self.lock:
            self.samples = [*self.samples[-59:], values]

    def call(self, provider, scenario, stage, deadline_ns, evidence=None):
        started = time.monotonic_ns()
        steps = self.current["steps"]
        step: dict[str, Any] = {"provider": provider, "stage": stage}
        self.publish(steps=[*steps, {**step, "active": True}])
        print(f"#{self.number:02d} {provider.upper()} start", flush=True)
        led = self.led if not self.mock else None
        try:
            if led:
                led(provider)
            result = self.models.call(provider, scenario, stage, deadline_ns, evidence)
            step["outcome"] = (
                result.get("response_type", "returned") if isinstance(result, dict) else "returned"
            )
            return result
        except (CallError, OSError, RuntimeError, ValueError, TypeError, KeyError) as error:
            step["error"] = error_kind(error)
            raise
        finally:
            try:
                if led:
                    led(None)
            finally:
                step["ms"] = round((time.monotonic_ns() - started) / 1e6)
                self.publish(steps=[*steps, step])
                print(
                    f"#{self.number:02d} {provider.upper()} {step['ms']}ms "
                    f"{json.dumps(step.get('error') or step.get('outcome'))}",
                    flush=True,
                )

    def request(self, body):
        if not isinstance(body, dict):
            return 400, {"error": "invalid_request"}
        architecture, case, text = (body.get(k) for k in ("architecture", "case", "text"))
        if (
            architecture not in self.architectures
            or (case is None) == (text is None)
            or (case is not None and (not isinstance(case, str) or case not in CASES))
            or (
                text is not None
                and (self.mock or not isinstance(text, str) or not 1 <= len(text.strip()) <= 240)
            )
        ):
            return 400, {"error": "invalid_request"}
        if not self.job.acquire(blocking=False):
            return 409, {"error": "busy"}
        try:
            with self.lock:
                if case is not None:
                    self.scenario = CASES[case]
                    self.state = self.scenario["initial_state"]
                scenario = {
                    **self.scenario,
                    "initial_state": self.state,
                    "request": text.strip() if isinstance(text, str) else self.scenario["request"],
                }
                self.number += 1
                self.current = {
                    "number": self.number,
                    "architecture": architecture,
                    "text": scenario["request"],
                    "case": case,
                    "steps": [],
                    "busy": True,
                    "time": time.strftime("%H:%M:%S"),
                }
            print(
                f"#{self.number:02d} REQUEST {architecture} {json.dumps(scenario['request'], ensure_ascii=False)}",
                flush=True,
            )
            started = time.monotonic_ns()
            deadline = started + self.config["demo_timeout_ms"] * 1_000_000
            route = new_route()
            final: dict[str, Any] = {}
            try:
                response = handle(self, scenario, architecture, deadline, self.config, route)
                candidate = validate(scenario, response)
                if time.monotonic_ns() > deadline:
                    raise CallError("late_reply")
                with self.lock:
                    self.state = candidate
                final.update(
                    result=response["response_type"],
                    changes={
                        k: v for k, v in candidate.items() if v != scenario["initial_state"][k]
                    },
                    query=response["query_values"],
                    note=response["clarification_topic"] or response["reason_code"],
                )
            except (
                CallError,
                OSError,
                RuntimeError,
                ValueError,
                TypeError,
                KeyError,
                ValidationError,
            ) as error:
                final["error"] = error_kind(error)
            self.publish(
                **final, **route, busy=False, ms=round((time.monotonic_ns() - started) / 1e6)
            )
            with self.lock:
                item = self.current
                self.recent = [item, *self.recent[:5]]
            print(f"#{self.number:02d} RESULT {json.dumps(final, ensure_ascii=False)}", flush=True)
            return 200, item
        finally:
            self.job.release()


class Handler(BaseHTTPRequestHandler):
    server: Server
    timeout = 5

    def log_message(self, *_args):
        pass

    def send(self, status, data, content_type="application/json; charset=utf-8"):
        if isinstance(data, dict):
            data = json.dumps(data, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()
        self.wfile.write(data)

    def authorized(self):
        supplied = self.headers.get("Authorization", "").encode()
        if secrets.compare_digest(supplied, self.server.authorization):
            return True
        self.send(403, {"error": "token_required"})
        return False

    def do_GET(self):
        if self.path == "/":
            self.send(200, self.server.page, "text/html; charset=utf-8")
        elif self.path == "/api/state":
            if self.authorized():
                self.send(200, self.server.demo.snapshot())
        else:
            self.send(404, {"error": "not_found"})

    def do_POST(self):
        if self.path != "/api/request":
            self.send(404, {"error": "not_found"})
            return
        if not self.authorized():
            return
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if (
                not 1 <= size <= 2048
                or self.headers.get_content_type() != "application/json"
                or self.headers.get("Transfer-Encoding")
            ):
                raise ValueError("body")
            body = json.loads(self.rfile.read(size).decode("utf-8"))
            # Reject escaped, unpaired surrogates before any prompt or terminal output.
            json.dumps(body, ensure_ascii=False).encode()
        except (ValueError, OSError, RecursionError):
            self.send(400, {"error": "invalid_json"})
            return
        self.send(*self.server.demo.request(body))


class Server(ThreadingHTTPServer):
    daemon_threads = False

    def __init__(self, address, demo, token):
        self.demo, self.page = demo, PAGE.read_bytes()
        self.authorization = f"Bearer {token}".encode()
        super().__init__(address, Handler)


@contextmanager
def telemetry(demo):
    tegrastats = None if demo.mock else shutil.which("tegrastats")
    if not tegrastats:
        yield
        return
    with subprocess.Popen(
        [tegrastats, "--interval", "1000"],
        stdout=subprocess.PIPE,
        text=True,
        stderr=subprocess.DEVNULL,
    ) as process:
        stream = process.stdout
        if stream is None:
            raise RuntimeError("tegrastats pipe unavailable")

        def collect():
            for line in stream:
                demo.add_sample(parse_tegra(line))

        thread = Thread(target=collect, daemon=True)
        thread.start()
        try:
            yield
        finally:
            process.terminate()
            thread.join(timeout=2)
            if thread.is_alive():
                process.kill()
                thread.join()


def interrupt(_signum, _frame):
    raise KeyboardInterrupt


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--mock", action="store_true")
    mode.add_argument("--live", action="store_true")
    parser.add_argument("--enable-cloud", action="store_true")
    lights = parser.add_mutually_exclusive_group()
    lights.add_argument(
        "--gpio-led",
        dest="led_pins",
        action="store_const",
        const=LOCAL_LED,
        help="single LED on P3737 BOARD pin 11",
    )
    lights.add_argument(
        "--gpio-rgb",
        dest="led_pins",
        action="store_const",
        const=RGB_LED,
        help="current-limited RGB on P3737 BOARD pins 31 and 33",
    )
    parser.add_argument("--bind", default="127.0.0.1", help="loopback or trusted Ethernet IPv4")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--config", type=Path, default=Path("configs/demo.json"))
    args = parser.parse_args(argv)
    if args.mock and (args.led_pins or args.enable_cloud):
        parser.error("GPIO and real Cloud are available only in --live")
    if args.bind in ("0.0.0.0", "", "::"):
        parser.error("bind to one trusted address, not all interfaces")
    config = json.loads(args.config.read_text(encoding="utf-8"))
    out = Path("results/demo")
    out.mkdir(parents=True, exist_ok=True)
    token = secrets.token_urlsafe(24)
    quota = Quota(config["cloud_limits"], out / "cloud_ledger.jsonl")
    models = Models(config, quota, out / f"calls-{time.time_ns()}.jsonl", mock=args.mock)
    # Cloud-disabled Selective is not a fair demo of the actual routing policy.
    if args.enable_cloud:
        check_cloud(config)
    signal.signal(signal.SIGTERM, interrupt)
    try:
        if args.live:
            print(f"Warming up {config['local_model']} before opening the demo…", flush=True)
            try:
                models.call("local", CASES["AI01"], "direct", time.monotonic_ns() + 120_000_000_000)
            except (CallError, OSError) as error:
                parser.exit(1, f"Local warm-up failed: {error_kind(error)}\n")
        with activity_led(args.led_pins) as led:
            demo = Demo(config, models, args.mock, args.enable_cloud, led)
            with telemetry(demo), Server((args.bind, args.port), demo, token) as server:
                print(
                    f"{'MOCK' if args.mock else 'LIVE'} · http://{args.bind}:{server.server_port}/#{token}",
                    flush=True,
                )
                server.serve_forever()
    except KeyboardInterrupt:
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
