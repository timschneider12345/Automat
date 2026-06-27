# WeinXpress Raspberry V1.1.4 Konfiguration

RASPBERRY_MODE = True

# Testrelais direkt am Raspberry
RELAY_GPIO_MAP = {
    1: 17,
    2: 27,
}

# Relais-Impulsdauer
RELAY_PULSE_SECONDS = 10

# WICHTIG:
# Dein Relais schaltet erst nach 10 Sekunden, wenn diese Einstellung falsch ist.
# Viele 5V-Relaiskarten arbeiten active-low:
#   GPIO LOW  = Relais EIN
#   GPIO HIGH = Relais AUS
RELAY_ACTIVE_LOW = True

# Nextion Display seriell
NEXTION_ENABLED = True
NEXTION_PORT = "/dev/serial0"
NEXTION_BAUDRATE = 9600

# Lokaler Webserver
WEB_HOST = "0.0.0.0"
WEB_PORT = 5000
