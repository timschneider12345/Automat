"""Compact sales-only A4 PDF, using standard PDF fonts and no dependencies."""
import textwrap


def render(report):
    sales = sorted((x for x in report['rows'] if x.get('paid') or x['status'] in ('Testverkauf abgeschlossen', 'Verkauf abgeschlossen')), key=lambda x: x['created'])
    burgundy = '0.408 0.157 0.243'
    ink = '0.19 0.14 0.16'
    white = '1 1 1'
    muted = '0.4 0.4 0.4'
    pages = []
    commands = []
    y = 0

    def euro(n):
        return f'{n/100:,.2f}'.replace(',', 'X').replace('.', ',').replace('X', '.') + ' €'

    def date(s):
        return s[:10][8:10] + '.' + s[5:7] + '.' + s[:4]

    def rect(x, yy, w, h, color):
        commands.append(f'{color} rg {x} {yy} {w} {h} re f'.encode())

    def txt(x, yy, value, size=11, bold=False, color=ink, right=False):
        value = str(value).replace('\n', ' ').replace('\r', ' ')
        if right:
            # Helvetica (regular and bold): digits and euro 556, punctuation/space 278 units.
            width = sum(278 if ch in ' ,. ' else 556 if ch.isdigit() or ch == '€' else 750 for ch in value)
            x -= width * size / 1000
        value = value.encode('cp1252', 'replace').replace(b'\\', b'\\\\').replace(b'(', b'\\(').replace(b')', b'\\)')
        commands.append(f'{color} rg BT /F{2 if bold else 1} {size} Tf {x:.2f} {yy} Td '.encode() + b'(' + value + b') Tj ET')

    def finish():
        rect(35, 62, 525, 1, '0.84 0.8 0.8')
        txt(35, 42, 'WeinXpress · Automatisch erstellte Verkaufsabrechnung', 9, color=muted)
        pages.append(commands[:])
        commands.clear()

    def header():
        nonlocal y
        rect(0, 752, 595, 90, burgundy)
        txt(35, 799, 'WeinXpress', 29, True, white)
        txt(36, 775, 'VINOTHEK · 24/7', 12, color=white)
        txt(35, 702, 'TESTABRECHNUNG' if report['test'] else 'Verkaufsabrechnung', 24, True)
        txt(35, 678, 'Abrechnungszeitraum: ' + date(report['start']) + ' - ' + date(report['end']), 12, color=muted)
        rect(35, 617, 525, 30, burgundy)
        txt(45, 627, 'Verkaufsdatum', 12, True, white)
        txt(190, 627, 'Produktname', 12, True, white)
        txt(463, 627, 'Verkaufspreis', 12, True, white)
        y = 617

    def room(height):
        if y - height < 83:
            finish()
            header()

    header()
    for i, sale in enumerate(sales):
        # Conservative line length leaves sufficient room even for wide glyphs.
        lines = textwrap.wrap(' '.join(str(sale['name']).split()), width=24, break_long_words=True, break_on_hyphens=False) or ['']
        height = max(30, 12 + 14 * len(lines))
        room(height)
        if i % 2 == 0:
            rect(35, y-height, 525, height, '0.96 0.94 0.93')
        txt(45, y-19, date(sale['created']), 12)
        for k, line in enumerate(lines):
            txt(190, y-19-k*14, line, 12)
        txt(550, y-19, euro(sale['cents']), 12, right=True)
        y -= height
    room(72)
    y -= 15
    rect(35, y-38, 525, 38, burgundy)
    txt(45, y-25, 'Gesamtumsatz', 14, True, white)
    txt(550, y-25, euro(sum(s['cents'] for s in sales)), 15, True, white, right=True)
    txt(35, y-62, 'Anzahl der Verkäufe: ' + str(len(sales)), 11, color=muted)
    finish()

    objs = [b'', b'', b'<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>', b'<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>']
    page_ids = []
    for i, page in enumerate(pages, 1):
        commands.clear()
        txt(468, 42, f'Seite {i} von {len(pages)}', 9, color=muted)
        stream = b'\n'.join(page + commands)
        si = len(objs) + 1
        objs.append(b'<< /Length ' + str(len(stream)).encode() + b' >>\nstream\n' + stream + b'\nendstream')
        pi = len(objs) + 1
        page_ids.append(pi)
        objs.append(f'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> /Contents {si} 0 R >>'.encode())
    objs[0] = b'<< /Type /Catalog /Pages 2 0 R >>'
    objs[1] = ('<< /Type /Pages /Count ' + str(len(page_ids)) + ' /Kids [' + ' '.join(str(p) + ' 0 R' for p in page_ids) + '] >>').encode()
    out = bytearray(b'%PDF-1.4\n')
    offsets = [0]
    for i, obj in enumerate(objs, 1):
        offsets.append(len(out))
        out.extend(str(i).encode() + b' 0 obj\n' + obj + b'\nendobj\n')
    pos = len(out)
    out.extend(b'xref\n0 ' + str(len(offsets)).encode() + b'\n0000000000 65535 f \n' + b''.join(f'{o:010d} 00000 n \n'.encode() for o in offsets[1:]) + f'trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{pos}\n%%EOF\n'.encode())
    return bytes(out)
