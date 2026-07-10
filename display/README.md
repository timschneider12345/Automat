# WeinXpress Display V0.1

Firmware für das ONX3248G035 mit ESP32-S3.

## Funktionsumfang

- Zwei Touch-Buttons:
  - Fach 1
  - Fach 2
- Statusanzeige
- USB-Serial-Ausgabe:
  - `FACH:1`
  - `FACH:2`

## Voraussetzungen

- Arduino IDE 2
- Board: `ESP32S3 Dev Module`
- Port: `/dev/ttyUSB0`
- Flash Size: `16MB`
- PSRAM: `OPI PSRAM`
- LVGL: `8.3.11`

## Bibliotheken

- Arduino_GFX Library
- Adafruit CST8XX Library
- Adafruit PCF8574
- Adafruit BusIO
- LVGL 8.3.11

## Projekt öffnen

In Arduino IDE 2:

`display/WeinXpress_Display_V0_1.ino`

## Test

Serial Monitor auf `115200 Baud` stellen.

Beim Tippen erscheint:

- `FACH:1`
- `FACH:2`
