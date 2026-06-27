import time
import threading

try:
    import RPi.GPIO as GPIO
    GPIO_AVAILABLE = True
except Exception:
    GPIO_AVAILABLE = False
    GPIO = None

from config import RELAY_GPIO_MAP, RELAY_PULSE_SECONDS, RELAY_ACTIVE_LOW


_initialized = False


def setup_gpio():
    global _initialized
    if _initialized:
        return

    if not GPIO_AVAILABLE:
        print("[GPIO] RPi.GPIO nicht verfügbar - Mock-Modus aktiv")
        _initialized = True
        return

    GPIO.setmode(GPIO.BCM)

    off_state = GPIO.HIGH if RELAY_ACTIVE_LOW else GPIO.LOW

    for pin in RELAY_GPIO_MAP.values():
        GPIO.setup(pin, GPIO.OUT)
        GPIO.output(pin, off_state)

    _initialized = True
    print("[GPIO] Initialisiert")


def _pulse(pin: int):
    setup_gpio()

    on_state = GPIO.LOW if RELAY_ACTIVE_LOW else GPIO.HIGH
    off_state = GPIO.HIGH if RELAY_ACTIVE_LOW else GPIO.LOW

    if not GPIO_AVAILABLE:
        print(f"[GPIO MOCK] Relais GPIO {pin} für {RELAY_PULSE_SECONDS}s geschaltet")
        time.sleep(RELAY_PULSE_SECONDS)
        return

    GPIO.output(pin, on_state)
    time.sleep(RELAY_PULSE_SECONDS)
    GPIO.output(pin, off_state)


def open_locker(locker_number: int):
    pin = RELAY_GPIO_MAP.get(int(locker_number))

    if pin is None:
        print(f"[GPIO] Kein GPIO für Fach {locker_number} konfiguriert")
        return False

    threading.Thread(target=_pulse, args=(pin,), daemon=True).start()
    return True


def cleanup_gpio():
    if GPIO_AVAILABLE:
        GPIO.cleanup()
