WeinXpress V2 – interner Testbetrieb (keine echten Zahlungen, keine Altersprüfung).
12 Fächer, HTML-Kundenoberfläche, Produktverwaltung, SQLite und echte GPIO-Relais.
Fach 01: BCM17; Fach 02: BCM27. Die weiteren 10 Relais sind vorbereitet, standardmäßig deaktiviert. Türüberwachung standardmäßig aus. Relaisimpuls 10 Sekunden, Active Low als Voreinstellung.
Vor Installation bisherigen Dienst stoppen und Daten/Projektordner sichern. Schlossversorgung trennen und Ruhepegel prüfen, bevor Relais aktiviert werden. Keine zwei GPIO-Programme gleichzeitig. GPIO nur über geeignete 3,3-V-kompatible Treiber; keine Fremdspannung an GPIO, keine Spule direkt anschließen.
Installation als normaler Raspberry-Benutzer:
  bash scripts/install_pi.sh
  bash scripts/install_service.sh
Display: http://localhost:8080/display
Admin: http://localhost:8080/admin (Benutzer admin, Passwort: cat .admin-password)
Kiosk: chromium --kiosk http://localhost:8080/display
Die neue Datenbank weinxpress.sqlite3 ist getrennt von Altbeständen und wird nicht migriert. Datenbank und Passwort niemals auf GitHub hochladen. Server nur localhost; kein öffentlicher Betrieb, keine Netzwerkfreigabe. Testzahlungen öffnen echte Relais. Nur interne Tests mit unbeladenen Fächern. Die Türüberwachung prüft Öffnen/Schließen während des 15-Sekunden-Vorgangs, nicht kontinuierlich. Bei aktivierter Überwachung müssen alle aktivierten Fächer korrekt verdrahtet sein; SPI/UART-Pinkonflikte vor Aktivierung prüfen.
Updates: Dienst stoppen, git pull --ff-only, Dienst erneut starten. Daten und Einstellungen vorher sichern. Systemdienst nur einmal neu installieren oder wenn er geändert wurde.
