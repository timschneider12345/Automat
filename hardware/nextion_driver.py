import threading
import time

try:
    import serial
except Exception:
    serial = None

from config import NEXTION_ENABLED, NEXTION_PORT, NEXTION_BAUDRATE


class NextionDriver:
    def __init__(self, on_locker_selected):
        self.on_locker_selected = on_locker_selected
        self.serial = None
        self.running = False

    def start(self):
        if not NEXTION_ENABLED:
            print("[NEXTION] Deaktiviert")
            return

        if serial is None:
            print("[NEXTION] pyserial nicht verfügbar")
            return

        try:
            self.serial = serial.Serial(NEXTION_PORT, NEXTION_BAUDRATE, timeout=0.5)
            self.running = True
            threading.Thread(target=self._read_loop, daemon=True).start()
            print(f"[NEXTION] Verbunden auf {NEXTION_PORT}")
        except Exception as e:
            print(f"[NEXTION] Konnte nicht verbinden: {e}")

    def _read_loop(self):
        buffer = b""
        while self.running:
            try:
                data = self.serial.read(64)
                if not data:
                    continue

                buffer += data

                # akzeptiert sowohl Text mit \n als auch Nextion-typisch 0xFF 0xFF 0xFF
                if b"\n" in buffer or b"\xff\xff\xff" in buffer:
                    cleaned = buffer.replace(b"\xff", b"").strip()
                    buffer = b""

                    try:
                        text = cleaned.decode("utf-8", errors="ignore").strip()
                    except Exception:
                        text = ""

                    if text:
                        self._handle_message(text)

            except Exception as e:
                print(f"[NEXTION] Lesefehler: {e}")
                time.sleep(1)

    def _handle_message(self, text: str):
        print(f"[NEXTION] Empfangen: {text}")

        # Erlaubt Formate:
        # 1
        # FACH:1
        # locker=1
        number = None

        if text.isdigit():
            number = int(text)
        elif ":" in text:
            key, val = text.split(":", 1)
            if key.strip().lower() in ["fach", "locker", "slot"] and val.strip().isdigit():
                number = int(val.strip())
        elif "=" in text:
            key, val = text.split("=", 1)
            if key.strip().lower() in ["fach", "locker", "slot"] and val.strip().isdigit():
                number = int(val.strip())

        if number is not None:
            self.on_locker_selected(number)
        else:
            print(f"[NEXTION] Unbekannte Nachricht: {text}")

    def send_text(self, component: str, text: str):
        if not self.serial:
            print(f"[NEXTION MOCK] {component} = {text}")
            return

        safe = text.replace('"', "'")
        cmd = f'{component}.txt="{safe}"'
        self._send_command(cmd)

    def change_page(self, page: str):
        self._send_command(f"page {page}")

    def _send_command(self, cmd: str):
        try:
            if self.serial:
                self.serial.write(cmd.encode("utf-8") + b"\xff\xff\xff")
            else:
                print(f"[NEXTION MOCK] {cmd}")
        except Exception as e:
            print(f"[NEXTION] Sendefehler: {e}")
