WEINXPRESS DISPLAY V0.1
=======================

Ziel:
Auf dem ONX3248G035 erscheinen zwei Touch-Buttons:

- Fach 1
- Fach 2

Beim Tippen:
- ändert sich die Statuszeile
- über USB-Serial wird FACH:1 oder FACH:2 ausgegeben

VORAUSSETZUNGEN
---------------

Arduino IDE 2

Board:
ESP32S3 Dev Module

Port:
/dev/ttyUSB0

Empfohlene Einstellungen:
- Flash Size: 16MB
- PSRAM: OPI PSRAM
- USB CDC On Boot: Disabled
- Upload Mode: UART0 / Hardware CDC
- Upload Speed: 460800
- Partition Scheme: 16M Flash

Bibliotheken:
- Arduino_GFX Library
- Adafruit CST8XX Library
- Adafruit PCF8574
- Adafruit BusIO
- LVGL 8.3.11

WICHTIG:
LVGL 9.x ist für dieses Projekt nicht geeignet.
Installiert sein muss LVGL 8.3.11.

PROJEKT ÖFFNEN
---------------

In Arduino IDE 2:

File / Datei -> Open / Öffnen

Diese Datei öffnen:

WeinXpress_Display_V0_1.ino

Die Dateien müssen gemeinsam in diesem Ordner liegen:

WeinXpress_Display_V0_1/
  WeinXpress_Display_V0_1.ino
  BoardConfig.h
  build_opt.h

KOMPILIEREN
------------

1. Erst Verify / Überprüfen anklicken.
2. Wenn die Kompilierung erfolgreich ist, Upload anklicken.

Wenn der Upload nicht verbindet:

1. BOOT gedrückt halten.
2. RESET kurz drücken und wieder loslassen.
3. BOOT nach etwa 2 bis 3 Sekunden loslassen.
4. Upload erneut starten.

TEST
----

Nach dem Start sollten zwei Buttons angezeigt werden.

Serial Monitor:
- Baudrate 115200
- Klick Fach 1 -> FACH:1
- Klick Fach 2 -> FACH:2

Hinweis:
Diese V0.1 testet nur Display, Touch und USB-Serial.
Die direkte UART-Kommunikation zum Raspberry kommt im nächsten Schritt.
