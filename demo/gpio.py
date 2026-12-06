"""Optional provider activity lights on the lab's P3737 GPIO outputs."""

from contextlib import contextmanager, nullcontext
from importlib import import_module

LOCAL_LED = {"local": 11}
RGB_LED = {"local": 31, "cloud": 33}  # Green, blue; red is not driven.


@contextmanager
def board_led(gpio, pins):
    gpio.setmode(gpio.BOARD)
    configured = []

    def show(provider):
        gpio.output(configured, gpio.LOW)
        if provider in pins:
            gpio.output(pins[provider], gpio.HIGH)

    try:
        for pin in pins.values():
            gpio.setup(pin, gpio.OUT, initial=gpio.LOW)
            configured.append(pin)
        yield show
    finally:
        if configured:
            try:
                gpio.output(configured, gpio.LOW)
            finally:
                gpio.cleanup(configured)


def activity_led(pins):
    return board_led(import_module("Jetson.GPIO"), pins) if pins else nullcontext(None)
