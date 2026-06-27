WeinXpress Raspberry V1.1.4

Zweck:
Diese Version ist die komplette Raspberry-Version zum Installieren und Testen.

Enthalten:
- Admin-Weboberfläche
- Login / Rollenprüfung
- Modulverwaltung
- Fächerverwaltung
- Verkaufshistorie
- Benachrichtigungen / SMTP UI
- Nextion-Seriellkommunikation vorbereitet
- GPIO-Ansteuerung für 2 Testrelais
- 10 Sekunden Relaisimpuls
- Fach 1 -> GPIO 17
- Fach 2 -> GPIO 27

Start:
1. ZIP auf Raspberry entpacken
2. Im Projektordner:
   chmod +x scripts/*.sh
   ./scripts/install_pi.sh
   ./scripts/start_pi.sh

Browser:
http://<IP-DES-RASPBERRY>:5000

Login:
admin / admin123
benutzer / test123

Nextion:
- Standard-Port: /dev/serial0
- Baudrate: 9600
- Das Display kann senden:
  1
  FACH:1
  locker=1

Der Raspberry antwortet an Nextion-Komponente:
status.txt="..."

Relais:
- Fach 1 -> GPIO 17
- Fach 2 -> GPIO 27
- Impulsdauer 10 Sekunden
- Änderung in config.py

Service installieren:
./scripts/install_service.sh

Danach startet WeinXpress automatisch beim Booten.
