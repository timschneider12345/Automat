WeinXpress V2.1 – interner Testbetrieb (keine echten Zahlungen, keine Altersprüfung).
12 Fächer, HTML-Kundenoberfläche, Produktverwaltung, SQLite und echte GPIO-Relais.
Fach 01: BCM17; Fach 02: BCM27. Die weiteren 10 Relais sind vorbereitet, standardmäßig deaktiviert. Türüberwachung standardmäßig aus. Relaisimpuls 10 Sekunden, Active Low als Voreinstellung.
Vor Installation bisherigen Dienst stoppen und Daten/Projektordner sichern. Schlossversorgung trennen und Ruhepegel prüfen, bevor Relais aktiviert werden. Keine zwei GPIO-Programme gleichzeitig. GPIO nur über geeignete 3,3-V-kompatible Treiber; keine Fremdspannung an GPIO, keine Spule direkt anschließen.
Installation als normaler Raspberry-Benutzer:
  bash scripts/install_pi.sh
  bash scripts/install_service.sh
Display: http://localhost:8080/display
Admin: http://automat.local:8080/admin oder http://<Raspberry-IP>:8080/admin; auch http://localhost:8080/admin.
Bestehendes Admin-Passwort wird beim Update aus .admin-password in einen Passwort-Hash in SQLite migriert; die alte Datei wird danach gelöscht. Benutzer: admin. Passwortänderung unter Mein Konto; Benutzerverwaltung für Administratoren. Bei Neuinstallation ohne altes Passwort: vor Dienststart python3 accounts.py (lokal als Dienstbenutzer). Passwort vergessen: sudo systemctl stop weinxpress; im Projektordner python3 accounts.py; sudo systemctl start weinxpress.
Kiosk: chromium --kiosk http://localhost:8080/display
Die neue Datenbank weinxpress.sqlite3 ist getrennt von Altbeständen und wird nicht migriert. Datenbank und Passwort niemals auf GitHub hochladen. Verwaltung standardmäßig auf allen IPv4-Schnittstellen (Port 8080), Kundendisplay/Testzahlungs-API nur über Loopback. HTTP ist unverschlüsselt; ausschließlich in vertrauenswürdigem, abgeschottetem LAN nutzen, keine Portweiterleitung oder Freigabe ins Internet. Für ausschließlich lokalen Betrieb --host 127.0.0.1 setzen. Testzahlungen öffnen echte Relais. Nur interne Tests mit unbeladenen Fächern. Die Türüberwachung prüft Öffnen/Schließen während des 15-Sekunden-Vorgangs, nicht kontinuierlich. Bei aktivierter Überwachung müssen alle aktivierten Fächer korrekt verdrahtet sein; SPI/UART-Pinkonflikte vor Aktivierung prüfen.
Updates: Dienst stoppen, git pull --ff-only, Dienst erneut starten. Daten und Einstellungen vorher sichern. Systemdienst nur einmal neu installieren oder wenn er geändert wurde.
