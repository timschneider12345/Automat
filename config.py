# WeinXpress Raspberry V1.1.4 Konfiguration

RASPBERRY_MODE = True

# Testrelais direkt am Raspberry
RELAY_GPIO_MAP = {
    1: 17,
    2: 27,
}

RELAY_PULSE_SECONDS = 10

# Viele Relaiskarten sind "active LOW".
# Wenn deine Relaiskarte bei HIGH schaltet, setze RELAY_ACTIVE_LOW = False
RELAY_ACTIVE_LOW = False

# Nextion Display seriell
NEXTION_ENABLED = True
NEXTION_PORT = "/dev/serial0"
NEXTION_BAUDRATE = 9600

# Lokaler Webserver
WEB_HOST = "0.0.0.0"
WEB_PORT = 5000
