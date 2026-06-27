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


def _states():
    """
    RELAY_ACTIVE_LOW = True:
        Relais EIN  = GPIO LOW
        Relais AUS  = GPIO HIGH

    RELAY_ACTIVE_LOW = False:
        Relais EIN  = GPIO HIGH
        Relais AUS  = GPIO LOW
    """
    if RELAY_ACTIVE_LOW:
        return GPIO.LOW, GPIO.HIGH
    return GPIO.HIGH, GPIO.LOW


def setup_gpio():
    global _initialized

    if _initialized:
        return

    if not GPIO_AVAILABLE:
        print("[GPIO] RPi.GPIO nicht verfügbar - Mock-Modus aktiv")
        _initialized = True
        return

    GPIO.setwarnings(False)
    GPIO.setmode(GPIO.BCM)

    on_state, off_state = _states()

    for pin in RELAY_GPIO_MAP.values():
        GPIO.setup(pin, GPIO.OUT)
        GPIO.output(pin, off_state)
        print(f"[GPIO] GPIO {pin} vorbereitet: AUS")

    _initialized = True
    print("[GPIO] Initialisiert")


def _pulse(pin: int):
    setup_gpio()

    if not GPIO_AVAILABLE:
        print(f"[GPIO MOCK] GPIO {pin}: EIN für {RELAY_PULSE_SECONDS}s")
        time.sleep(RELAY_PULSE_SECONDS)
        print(f"[GPIO MOCK] GPIO {pin}: AUS")
        return

    on_state, off_state = _states()

    print(f"[GPIO] GPIO {pin}: RELAIS EIN")
    GPIO.output(pin, on_state)

    time.sleep(RELAY_PULSE_SECONDS)

    print(f"[GPIO] GPIO {pin}: RELAIS AUS")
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
        on_state, off_state = _states()
        for pin in RELAY_GPIO_MAP.values():
            try:
                GPIO.output(pin, off_state)
            except Exception:
                pass
        GPIO.cleanup()
