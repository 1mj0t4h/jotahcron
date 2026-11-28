import asyncio
import hashlib
import importlib
import io
import json
import logging
import os
import re
import struct
import time
import unicodedata
import zipfile
from datetime import date, datetime
from pathlib import Path

import numpy as np
import pytest

from jotahcron import knowledge
from jotahcron.config import ROOT, Config, load_config
from jotahcron.knowledge import KnowledgeBase, Unreadable, chunk_text, extract, read_document
from jotahcron.llm import LLMUnavailable


def has(module: str) -> bool:
    try:
        importlib.import_module(module)
    except ImportError:
        return False
    return True


needs_pypdf = pytest.mark.skipif(not has("pypdf"), reason="falta pypdf")
needs_openpyxl = pytest.mark.skipif(not has("openpyxl"), reason="falta openpyxl")
needs_xlrd = pytest.mark.skipif(not has("xlrd"), reason="falta xlrd")
needs_olefile = pytest.mark.skipif(not has("olefile"), reason="falta olefile")


def fold(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", text.lower()) if not unicodedata.combining(c))


class FakeEmbed:

    def __init__(self, dims: int = 4096, delay: float = 0.0):
        self.dims = dims
        self.delay = delay
        self.calls: list[list[str]] = []
        self.error: Exception | None = None

    def vector(self, text: str) -> list[float]:
        v = np.zeros(self.dims)
        for word in re.findall(r"[a-z0-9]+", fold(text)):
            if len(word) > 2:
                v[int(hashlib.sha1(word.encode()).hexdigest(), 16) % self.dims] += 1
        if not v.any():
            v[0] = 1.0
        return v.tolist()

    def chunks(self) -> list[str]:
        return [t for call in self.calls for t in call if t.startswith("«")]

    async def __call__(self, texts: list[str]) -> list[list[float]]:
        self.calls.append(list(texts))
        if self.delay and any(t.startswith("«") for t in texts):
            await asyncio.sleep(self.delay)
        if self.error is not None:
            raise self.error
        return [self.vector(t) for t in texts]


@pytest.fixture
def cfg(tmp_path):
    cfg = load_config(tmp_path / "no-config.json", persist=False)
    cfg.patch({"knowledge": {"wait_s": 5.0, "index_pause_s": 0.0}})
    return cfg


@pytest.fixture(autouse=True)
def settled_files(monkeypatch):
    monkeypatch.setattr(knowledge, "FRESH_S", 0.0)


@pytest.fixture
def kb_dir(tmp_path):
    folder = tmp_path / "kb"
    folder.mkdir()
    return folder


def write(folder: Path, rel: str, text: str) -> Path:
    path = folder / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def text_of(blocks: list[str]) -> str:
    return "\n".join(blocks)


def make_pdf(pages: list[list[str]]) -> bytes:
    def literal(line: str) -> bytes:
        out = bytearray(b"(")
        for byte in line.encode("cp1252"):
            out += b"\\%03o" % byte if byte > 126 or byte in b"()\\" else bytes([byte])
        return bytes(out + b")")

    objects = [b"<< /Type /Catalog /Pages 2 0 R >>", b""]
    kids = []
    font = 3 + 2 * len(pages)
    for i, lines in enumerate(pages):
        page, content = 3 + 2 * i, 4 + 2 * i
        kids.append(b"%d 0 R" % page)
        stream = b"BT /F1 12 Tf 14 TL 72 720 Td " + b"".join(literal(line) + b" Tj T* " for line in lines) + b"ET"
        objects.append(b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 %d 0 R >> >> "
                       b"/Contents %d 0 R >>" % (font, content))
        objects.append(b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream")
    objects[1] = b"<< /Type /Pages /Kids [" + b" ".join(kids) + b"] /Count %d >>" % len(pages)
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>")
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, obj in enumerate(objects, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % number + obj + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    out += b"".join(b"%010d 00000 n \n" % offset for offset in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, xref)
    return bytes(out)


W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


def make_docx(body: str) -> bytes:
    document = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                f'<w:document xmlns:w="{W_NS}"><w:body>{body}<w:sectPr/></w:body></w:document>')
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml",
                         '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/'
                         'package/2006/content-types"><Override PartName="/word/document.xml" ContentType="application/'
                         'vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>')
        archive.writestr("word/document.xml", document)
    return buffer.getvalue()


def make_ole(streams: dict[str, bytes]) -> bytes:
    free, end, fat_sector, none = 0xFFFFFFFF, 0xFFFFFFFE, 0xFFFFFFFD, 0xFFFFFFFF
    names = sorted(streams, key=lambda n: (len(n), n.upper()))
    datas = [streams[n].ljust(max(4096, -(-len(streams[n]) // 512) * 512), b"\0") for n in names]
    fat, starts = [fat_sector, end], []
    for data in datas:
        starts.append(len(fat))
        count = len(data) // 512
        fat += [starts[-1] + i + 1 for i in range(count - 1)] + [end]
    assert len(fat) <= 128 and len(names) <= 3
    fat += [free] * (128 - len(fat))

    def entry(name: str, kind: int, start: int, size: int, *, right: int = none, child: int = none) -> bytes:
        raw = name.encode("utf-16-le") + b"\0\0" if name else b""
        return (raw.ljust(64, b"\0") + struct.pack("<HBB", len(raw), kind, 1 if kind else 0)
                + struct.pack("<III", none, right, child) + b"\0" * 36 + struct.pack("<IQ", start, size))

    entries = [entry("Root Entry", 5, end, 0, child=1)]
    for i, (name, data) in enumerate(zip(names, datas)):
        entries.append(entry(name, 2, starts[i], len(data), right=i + 2 if i + 1 < len(names) else none))
    entries += [entry("", 0, 0, 0)] * (4 - len(entries))
    header = (knowledge._OLE + b"\0" * 16 + struct.pack("<HHHHH", 0x3E, 3, 0xFFFE, 9, 6) + b"\0" * 6
              + struct.pack("<9I", 0, 1, 1, 0, 4096, end, 0, end, 0) + struct.pack("<I", 0) + struct.pack("<I", free) * 108)
    assert len(header) == 512
    return header + struct.pack("<128I", *fat) + b"".join(entries) + b"".join(datas)


def make_doc(pieces: list[tuple[str, bool]], main_chars: int, *, flags: int = 0x0200, ident: int = 0xA5EC) -> bytes:
    fib = bytearray(1024)
    struct.pack_into("<HH", fib, 0, ident, 0x00C1)
    struct.pack_into("<H", fib, 0x0A, flags)
    struct.pack_into("<H", fib, 0x20, 14)
    struct.pack_into("<H", fib, 0x3E, 22)
    struct.pack_into("<I", fib, 0x4C, main_chars)
    struct.pack_into("<H", fib, 0x98, 0x5D)
    text, cps, pcds = bytearray(), [0], []
    for content, compressed in pieces:
        offset = len(fib) + len(text)
        if compressed:
            text += content.encode("cp1252")
            pcds.append(struct.pack("<HIH", 0, (offset * 2) | 0x40000000, 0))
        else:
            text += content.encode("utf-16-le")
            pcds.append(struct.pack("<HIH", 0, offset, 0))
        cps.append(cps[-1] + len(content))
    plc = struct.pack(f"<{len(cps)}I", *cps) + b"".join(pcds)
    clx = b"\x01" + struct.pack("<h", 2) + b"\x00\x00" + b"\x02" + struct.pack("<I", len(plc)) + plc
    struct.pack_into("<II", fib, 0x1A2, 0, len(clx))
    return make_ole({"WordDocument": bytes(fib + text), "1Table": clx})


def biff(record: int, data: bytes = b"") -> bytes:
    return struct.pack("<HH", record, len(data)) + data


def make_xls(sheet: str, cells: list[tuple[int, int, object, int]], *, raw: bool = False) -> bytes:
    strings = list(dict.fromkeys(v for _, _, v, _ in cells if isinstance(v, str)))

    def bof(kind: int) -> bytes:
        return biff(0x0809, struct.pack("<HHHHII", 0x0600, kind, 0x0DBB, 0x07CC, 0, 6))

    def xf(number_format: int) -> bytes:
        return biff(0x00E0, struct.pack("<HHHBBBBIiH", 0, number_format, 0x0001, 0x20, 0, 0, 0, 0, 0, 0))

    sst = struct.pack("<II", len(strings), len(strings)) + b"".join(
        struct.pack("<HB", len(s), 1) + s.encode("utf-16-le") for s in strings)

    def globals_(sheet_at: int) -> bytes:
        name = struct.pack("<BB", len(sheet), 1) + sheet.encode("utf-16-le")
        return (bof(0x0005) + biff(0x0042, struct.pack("<H", 1200)) + biff(0x0022, struct.pack("<H", 0))
                + xf(0) + xf(14) + biff(0x0085, struct.pack("<IBB", sheet_at, 0, 0) + name)
                + biff(0x00FC, sst) + biff(0x000A))

    rows = max(r for r, _, _, _ in cells) + 1
    cols = max(c for _, c, _, _ in cells) + 1
    body = bof(0x0010) + biff(0x0200, struct.pack("<IIHHH", 0, rows, 0, cols, 0))
    for row, col, value, style in cells:
        if isinstance(value, str):
            body += biff(0x00FD, struct.pack("<HHHI", row, col, style, strings.index(value)))
        else:
            body += biff(0x0203, struct.pack("<HHHd", row, col, style, float(value)))
    body += biff(0x000A)
    stream = globals_(len(globals_(0))) + body
    return stream if raw else make_ole({"Workbook": stream})


def excel_serial(day: date) -> int:
    return (day - date(1899, 12, 30)).days


def test_text_files_in_every_encoding_notepad_saves(tmp_path):
    samples = {
        "utf8.txt": "Año nuevo: café".encode("utf-8"),
        "bom.txt": "\ufeffAño nuevo: café".encode("utf-8"),
        "ansi.txt": "Año nuevo: café".encode("cp1252"),
        "unicode.txt": "Año nuevo: café".encode("utf-16"),
        "nobom.txt": "Año nuevo: café".encode("utf-16-le"),
        "notas.md": "# Año nuevo\n\n- café\n".encode("utf-8"),
    }
    for name, data in samples.items():
        (tmp_path / name).write_bytes(data)
        assert "Año nuevo" in text_of(read_document(tmp_path / name)), name
    with pytest.raises(Unreadable, match="texto"):
        extract("raro.txt", b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00")


def test_csv_with_spanish_excel_semicolons_pairs_cells_with_the_header():
    data = "Producto;Precio;Notas\r\nCafé;2,5;\"tostado\r\nnatural\"\r\nTé;1,8;\r\n".encode("cp1252")
    lines = extract("precios.csv", data)
    assert lines == ["Producto: Café | Precio: 2,5 | Notas: tostado natural", "Producto: Té | Precio: 1,8"]
    assert extract("lista.csv", b"Ana,Madrid\nLuis,Sevilla\n") == ["Ana | Madrid", "Luis | Sevilla"]


@needs_pypdf
def test_pdf_pages_with_spanish_text():
    data = make_pdf([["Contraseña del wifi: GatoAzul2024", "El router está en el salón"], ["Página dos: la llave"]])
    text = text_of(extract("casa.pdf", data))
    assert "Contraseña del wifi: GatoAzul2024" in text
    assert "El router está en el salón" in text
    assert "Página dos: la llave" in text


@needs_pypdf
def test_pdf_without_text_or_with_a_password_is_unreadable():
    import pypdf

    def written(writer) -> bytes:
        buffer = io.BytesIO()
        writer.write(buffer)
        return buffer.getvalue()

    blank = pypdf.PdfWriter()
    blank.add_blank_page(width=200, height=200)
    with pytest.raises(Unreadable, match="escaneo"):
        extract("escaneo.pdf", written(blank))
    locked = pypdf.PdfWriter(clone_from=pypdf.PdfReader(io.BytesIO(make_pdf([["secreto"]]))))
    locked.encrypt(user_password="clave", owner_password="clave", algorithm="RC4-128")
    with pytest.raises(Unreadable, match="contraseña"):
        extract("cerrado.pdf", written(locked))
    open_ = pypdf.PdfWriter(clone_from=pypdf.PdfReader(io.BytesIO(make_pdf([["texto abierto"]]))))
    open_.encrypt(user_password="", owner_password="propietario", algorithm="RC4-128")
    assert "texto abierto" in text_of(extract("abierto.pdf", written(open_)))
    with pytest.raises(Unreadable, match="PDF"):
        extract("roto.pdf", b"%PDF-1.4 esto no es un pdf")


def test_docx_paragraphs_runs_and_tables():
    body = (
        '<w:p><w:pPr><w:tabs><w:tab w:val="left" w:pos="720"/></w:tabs></w:pPr>'
        '<w:r><w:t>Contrato</w:t></w:r><w:r><w:tab/><w:t xml:space="preserve">de alquiler</w:t></w:r></w:p>'
        '<w:p><w:r><w:t>La renta es de 650 euros</w:t></w:r><w:del><w:r><w:delText> y 700 antes</w:delText></w:r>'
        '</w:del><w:hyperlink><w:r><w:t xml:space="preserve"> según el anexo</w:t></w:r></w:hyperlink>'
        '<w:r><w:br/><w:t>se paga el día 5.</w:t></w:r></w:p>'
        '<w:sdt><w:sdtContent><w:p><w:r><w:t>Firmado en Madrid.</w:t></w:r></w:p></w:sdtContent></w:sdt>'
        '<w:tbl><w:tr><w:tc><w:p><w:r><w:t>Concepto</w:t></w:r></w:p></w:tc><w:tc><w:p><w:r><w:t>Importe</w:t>'
        '</w:r></w:p></w:tc></w:tr><w:tr><w:tc><w:p><w:r><w:t>Fianza</w:t></w:r></w:p></w:tc><w:tc><w:p><w:r>'
        '<w:t>1300</w:t></w:r></w:p></w:tc></w:tr></w:tbl>'
    )
    blocks = extract("contrato.docx", make_docx(body))
    assert blocks[0] == "Contrato\tde alquiler"
    assert blocks[1] == "La renta es de 650 euros según el anexo\nse paga el día 5."
    assert "Firmado en Madrid." in blocks
    assert "Concepto: Fianza | Importe: 1300" in blocks
    with pytest.raises(Unreadable, match="Word"):
        extract("roto.docx", b"PK\x03\x04 esto no es un zip")


@needs_olefile
def test_word_97_text_through_the_piece_table():
    first = ("Contrato de alquiler\r"
             "La renta es de 650 € al mes y se paga antes del día 5.\r"
             'Más información en la \x13 HYPERLINK "http://ejemplo" \x14página web\x15.\r'
             "Concepto\x07Importe\x07\x07Fianza\x07Dos meses\x07\x07")
    second = "Teléfono del dueño → 600 123 456.\r"
    footnote = "Nota al pie secreta\r"
    data = make_doc([(first, True), (second, False), (footnote, True)], len(first) + len(second))
    text = text_of(extract("contrato.doc", data))
    assert "La renta es de 650 € al mes y se paga antes del día 5." in text
    assert "Más información en la página web." in text
    assert "HYPERLINK" not in text
    assert "Concepto | Importe\nFianza | Dos meses" in text
    assert "Teléfono del dueño → 600 123 456." in text
    assert "secreta" not in text
    assert not re.search(r"[\x00-\x08\x0b-\x1f]", text)


@needs_olefile
def test_word_97_that_cannot_be_read_asks_for_a_docx():
    with pytest.raises(Unreadable, match="contraseña.*docx"):
        extract("cerrado.doc", make_doc([("secreto\r", True)], 8, flags=0x0200 | 0x0100))
    with pytest.raises(Unreadable, match="docx"):
        extract("carta.doc", b"{\\rtf1\\ansi Hola}")
    with pytest.raises(Unreadable, match="docx"):
        extract("otro.doc", make_ole({"Contents": b"no es Word"}))
    with pytest.raises(Unreadable, match="Word 95.*docx"):
        extract("viejo.doc", make_doc([("de 1995\r", True)], 8, ident=0xA5DC))


def test_office_files_saved_with_a_password_say_so():
    locked = make_ole({"EncryptionInfo": b"\x04\x00\x04\x00", "EncryptedPackage": b"\x00" * 64})
    for name in ("informe.docx", "cuentas.xlsx"):
        with pytest.raises(Unreadable, match="contraseña"):
            extract(name, locked)


@needs_openpyxl
def test_xlsx_sheets_rows_and_cell_types(tmp_path):
    import openpyxl
    import openpyxl.chart

    book = openpyxl.Workbook()
    prices = book.active
    prices.title = "Precios"
    prices.append(["Producto", "Precio", "Descuento", "Desde", "Vegano"])
    prices.append(["Café", 2.5, 0.1, datetime(2026, 11, 25), True])
    prices["C2"].number_format = "0%"
    prices.append([])
    prices.append(["Tostada", 2, None, datetime(2026, 12, 1, 8, 30), False])
    prices.append(["Doble", "=B2*2"])
    notes = book.create_sheet("Notas")
    notes.append(["Abrimos a las 8"])
    notes.append(["Cerramos los lunes"])
    chart = openpyxl.chart.BarChart()
    chart.add_data(openpyxl.chart.Reference(prices, min_col=2, min_row=1, max_row=4))
    book.create_chartsheet("Gráfico").add_chart(chart)
    path = tmp_path / "precios.xlsx"
    book.save(path)
    assert read_document(path) == [
        "Precios: Producto: Café | Precio: 2.5 | Descuento: 10% | Desde: 2026-11-25 | Vegano: sí",
        "Precios: Producto: Tostada | Precio: 2 | Desde: 2026-12-01 08:30 | Vegano: no",
        "Precios: Producto: Doble",
        "Notas: Abrimos a las 8",
        "Notas: Cerramos los lunes",
    ]
    os.replace(path, tmp_path / "moved.xlsx")


@needs_xlrd
def test_xls_biff8_with_a_date_cell():
    data = make_xls("Año 2026", [
        (0, 0, "Producto", 0), (0, 1, "Precio", 0), (0, 2, "Caduca", 0),
        (1, 0, "Café", 0), (1, 1, 2.5, 0), (1, 2, excel_serial(date(2026, 11, 25)), 1),
        (2, 0, "Té verde", 0), (2, 1, 1.8, 0),
    ])
    expected = ["Año 2026: Producto: Café | Precio: 2.5 | Caduca: 2026-11-25", "Año 2026: Producto: Té verde | Precio: 1.8"]
    assert extract("precios.xls", data) == expected
    raw = make_xls("Año 2026", [(0, 0, "Producto", 0), (0, 1, "Precio", 0), (1, 0, "Café", 0), (1, 1, 2.5, 0)], raw=True)
    assert extract("viejo.xls", raw) == ["Año 2026: Producto: Café | Precio: 2.5"]
    with pytest.raises(Unreadable, match="xlsx"):
        extract("roto.xls", knowledge._OLE + b"\0" * 600)
    with pytest.raises(Unreadable, match="xlsx"):
        extract("tabla.xls", b"<html><table><tr><td>una web guardada como .xls</td></tr></table></html>")


@needs_openpyxl
def test_contents_decide_before_the_extension(tmp_path):
    import openpyxl

    book = openpyxl.Workbook()
    book.active.append(["solo una celda"])
    buffer = io.BytesIO()
    book.save(buffer)
    assert extract("viejo.xls", buffer.getvalue()) == ["Sheet: solo una celda"]
    assert extract("carta.doc", make_docx("<w:p><w:r><w:t>Hola</w:t></w:r></w:p>")) == ["Hola"]


def test_chunks_merge_paragraphs_within_the_size():
    assert chunk_text([]) == []
    assert chunk_text(["", "  \t ", "\x00"]) == []
    assert chunk_text(["Uno.\n\nDos\ttres  cuatro", "Cinco."]) == ["Uno.\nDos tres cuatro\nCinco."]


def test_long_prose_is_cut_at_sentences_with_a_little_overlap():
    sentences = [f"La frase número {i} cuenta algo distinto del resto." for i in range(80)]
    chunks = chunk_text([" ".join(sentences)])
    assert len(chunks) > 3
    assert all(len(c) <= knowledge.CHUNK_CHARS for c in chunks)
    sentence = r"La frase número \d+ [^.]*\."
    for before, after in zip(chunks, chunks[1:]):
        assert re.findall(sentence, before)[-1] in after and re.findall(sentence, after)[0] in before
        assert len(os.path.commonprefix([after, before[-len(after):]])) <= knowledge.OVERLAP_CHARS
    joined = " ".join(chunks)
    assert all(s in joined for s in sentences)


def test_lines_stay_whole_and_giant_words_are_cut():
    rows = [f"Hoja1: Producto: artículo {i} | Precio: {i}.50" for i in range(200)]
    chunks = chunk_text(rows)
    assert all(len(c) <= knowledge.CHUNK_CHARS for c in chunks)
    assert {line for c in chunks for line in c.split("\n")} == set(rows)
    url = "https://ejemplo.org/" + "x" * 2000
    pieces = chunk_text([f"Mira {url} ahora"])
    assert all(len(c) <= knowledge.CHUNK_CHARS for c in pieces)
    assert "".join(pieces).replace(" ", "").replace("\n", "").count("x") >= 2000


def test_table_lines_pair_cells_only_under_a_real_header():
    lines = knowledge._table_lines([["Producto", "Precio", ""], ["", "", ""], ["Café", "2.5", ""], ["Té", ""]], "H")
    assert lines == ["H: Producto: Café | Precio: 2.5", "H: Producto: Té"]
    assert knowledge._table_lines([["Nombre", "Ciudad"], ["Ana", "Madrid"]]) == ["Nombre | Ciudad", "Ana | Madrid"]
    assert knowledge._table_lines([["2026", "Total"], ["1", "2"]]) == ["2026 | Total", "1 | 2"]


def test_has_documents_ignores_instructions_caches_and_hidden_files(cfg, tmp_path, kb_dir):
    assert KnowledgeBase(cfg, folder=tmp_path / "no-existe").has_documents() is False
    assert KnowledgeBase(cfg, folder=kb_dir).has_documents() is False
    write(kb_dir, "README.md", "# Instrucciones")
    write(kb_dir, ".cache/knowledge.json", "{}")
    write(kb_dir, ".oculto.txt", "secreto")
    write(kb_dir, "~$carta.docx", "bloqueo de Word")
    write(kb_dir, "people/mario/memories.md", "- recuerdos de antes")
    write(kb_dir, "foto.jpg", "no es texto")
    write(kb_dir, "sub/.git/notas.txt", "nada")
    kb = KnowledgeBase(cfg, folder=kb_dir)
    assert kb.has_documents() is False
    assert kb.status()["documents"] == 0
    write(kb_dir, "sub/README.md", "un documento más")
    assert KnowledgeBase(cfg, folder=kb_dir).has_documents() is True


def test_a_document_added_later_is_noticed_without_waiting(cfg, kb_dir, monkeypatch):
    monkeypatch.setattr(knowledge, "SCAN_TTL_S", 3600.0)
    past = time.time() - 600
    os.utime(kb_dir, (past, past))
    kb = KnowledgeBase(cfg, folder=kb_dir, embed=FakeEmbed())
    assert kb.has_documents() is False
    write(kb_dir, "notas.txt", "alpha")
    assert kb.has_documents() is True


async def test_documents_without_text_cost_nothing_until_they_get_some(cfg, kb_dir, monkeypatch):
    monkeypatch.setattr(knowledge, "SCAN_TTL_S", 0.0)
    embed = FakeEmbed()
    empty = write(kb_dir, "vacío.txt", "   \n\n")
    kb = KnowledgeBase(cfg, folder=kb_dir, embed=embed)
    assert kb.has_documents() is True
    await kb.refresh()
    assert kb.has_documents() is False
    assert await kb.search("alpha") == [] and embed.calls == []
    empty.write_text("alpha beta", encoding="utf-8")
    os.utime(empty, ns=(time.time_ns(), time.time_ns() + 10_000_000))
    assert kb.has_documents() is True
    assert await kb.search("alpha beta") == ["«vacío»: alpha beta"]


async def test_an_empty_knowledge_base_never_embeds_or_writes(cfg, kb_dir):
    write(kb_dir, "README.md", "# Instrucciones")
    embed = FakeEmbed()
    kb = KnowledgeBase(cfg, folder=kb_dir, embed=embed)
    assert await kb.search("¿qué hay en mis documentos?") == []
    assert (await kb.refresh())["documents"] == 0
    assert embed.calls == []
    assert sorted(p.name for p in kb_dir.iterdir()) == ["README.md"]


def test_configured_folder(tmp_path):
    def folder(**sections):
        return KnowledgeBase(Config({}, sections)).folder

    assert folder() == ROOT / "kb"
    assert folder(knowledge={"dir": "docs-kb"}) == ROOT / "docs-kb"
    assert folder(knowledge={"dir": str(tmp_path)}) == tmp_path
    assert folder(memory={"kb_dir": str(tmp_path / "temp-kb")}) == tmp_path / "temp-kb"
    assert KnowledgeBase(Config({}, {}), folder=tmp_path / "x").folder == tmp_path / "x"


async def test_search_ranks_formats_and_respects_k_min_score_and_window(cfg, kb_dir):
    write(kb_dir, "a.txt", "alpha alpha beta")
    write(kb_dir, "b.txt", "alpha gamma delta")
    write(kb_dir, "c.txt", "omega")
    write(kb_dir, "sub/d.md", "zeta")
    kb = KnowledgeBase(cfg, folder=kb_dir, embed=FakeEmbed())
    cfg.patch({"knowledge": {"window": 1.0}})
    assert await kb.search("alpha") == ["«a»: alpha alpha beta", "«b»: alpha gamma delta"]
    assert await kb.search("alpha", k=1) == ["«a»: alpha alpha beta"]
    assert await kb.search("zeta") == ["«sub/d»: zeta"]
    assert await kb.search("nada parecido") == []
    cfg.patch({"knowledge": {"window": 0.1}})
    assert await kb.search("alpha") == ["«a»: alpha alpha beta"]
    cfg.patch({"knowledge": {"window": 1.0, "min_score": 0.7}})
    assert await kb.search("alpha") == ["«a»: alpha alpha beta"]
    cfg.patch({"knowledge": {"top_k": 0}})
    assert await kb.search("alpha") == []
    assert kb.last_search["hits"] == 1 and kb.last_search["best"] == pytest.approx(0.894, abs=0.01)


async def test_long_snippets_are_trimmed(cfg, kb_dir, monkeypatch):
    monkeypatch.setattr(knowledge, "SNIPPET_CHARS", 30)
    write(kb_dir, "largo.txt", "alpha " + "palabra " * 40)
    kb = KnowledgeBase(cfg, folder=kb_dir, embed=FakeEmbed())
    [hit] = await kb.search("alpha palabra")
    assert hit.startswith("«largo»: alpha palabra") and hit.endswith("…") and len(hit) <= 30 + len("«largo»: …")


async def test_a_passage_repeated_in_a_document_is_said_once(cfg, kb_dir):
    passage = ("alpha beta gamma " * 38).strip()
    write(kb_dir, "uno.txt", f"{passage}\n{passage}")
    write(kb_dir, "copia/uno.txt", passage)
    kb = KnowledgeBase(cfg, folder=kb_dir, embed=FakeEmbed())
    cfg.patch({"knowledge": {"window": 1.0}})
    await kb.refresh()
    assert kb.status()["chunks"] == 3
    hits = await kb.search("alpha beta gamma")
    assert hits == [f"«uno»: {passage}", f"«copia/uno»: {passage}"]


async def test_the_cache_embeds_only_new_or_changed_documents(cfg, kb_dir):
    write(kb_dir, "a.txt", "alpha beta")
    b = write(kb_dir, "b.txt", "gamma delta")
    first = FakeEmbed()
    await KnowledgeBase(cfg, folder=kb_dir, embed=first).refresh()
    assert sorted(first.chunks()) == ["«a»: alpha beta", "«b»: gamma delta"]
    cache = json.loads((kb_dir / ".cache" / "knowledge.json").read_text(encoding="utf-8"))
    assert set(cache["files"]) == {"a.txt", "b.txt"} and cache["model"] == "embeddinggemma"

    again = FakeEmbed()
    kb = KnowledgeBase(cfg, folder=kb_dir, embed=again)
    assert await kb.search("gamma delta") == ["«b»: gamma delta"]
    assert again.chunks() == []

    b.write_text("gamma epsilon", encoding="utf-8")
    os.utime(b, ns=(time.time_ns(), time.time_ns() + 10_000_000))
    assert await kb.search("gamma epsilon") == ["«b»: gamma epsilon"]
    assert again.chunks() == ["«b»: gamma epsilon"]

    (kb_dir / "a.txt").unlink()
    await kb.refresh()
    assert await kb.search("alpha beta") == []
    cache = json.loads((kb_dir / ".cache" / "knowledge.json").read_text(encoding="utf-8"))
    assert set(cache["files"]) == {"b.txt"}

    (kb_dir / "b.txt").unlink()
    await kb.refresh()
    assert not (kb_dir / ".cache" / "knowledge.json").exists()


async def test_another_embedding_model_embeds_everything_again(cfg, kb_dir):
    write(kb_dir, "a.txt", "alpha beta")
    await KnowledgeBase(cfg, folder=kb_dir, embed=FakeEmbed()).refresh()
    cfg.patch({"llm": {"embed_model": "otro-modelo"}})
    embed = FakeEmbed()
    kb = KnowledgeBase(cfg, folder=kb_dir, embed=embed)
    assert await kb.search("alpha beta") == ["«a»: alpha beta"]
    assert embed.chunks() == ["«a»: alpha beta"]
    assert json.loads((kb_dir / ".cache" / "knowledge.json").read_text(encoding="utf-8"))["model"] == "otro-modelo"


async def test_a_damaged_cache_is_rebuilt(cfg, kb_dir):
    write(kb_dir, "a.txt", "alpha beta")
    write(kb_dir, ".cache/knowledge.json", "{ esto no es json")
    embed = FakeEmbed()
    kb = KnowledgeBase(cfg, folder=kb_dir, embed=embed)
    assert await kb.search("alpha beta") == ["«a»: alpha beta"]
    assert json.loads((kb_dir / ".cache" / "knowledge.json").read_text(encoding="utf-8"))["files"]["a.txt"]


async def test_an_unreadable_document_is_skipped_with_a_log_line(cfg, kb_dir, caplog):
    (kb_dir / "roto.docx").write_bytes(b"PK\x03\x04 esto no es un zip")
    (kb_dir / "carta.doc").write_bytes(b"{\\rtf1\\ansi Hola}")
    write(kb_dir, "bueno.txt", "alpha beta")
    kb = KnowledgeBase(cfg, folder=kb_dir, embed=FakeEmbed())
    with caplog.at_level(logging.WARNING, logger="jotahcron.knowledge"):
        status = await kb.refresh()
        await kb.refresh()
    lines = [r.getMessage() for r in caplog.records if r.name == "jotahcron.knowledge"]
    assert len(lines) == 2
    assert any("roto.docx" in line for line in lines)
    assert any("carta.doc" in line and ".docx" in line for line in lines)
    assert status["skipped"] == ["carta.doc", "roto.docx"] and status["indexed"] == 1
    assert await kb.search("alpha beta") == ["«bueno»: alpha beta"]


async def test_a_file_still_being_copied_is_retried_silently(cfg, kb_dir, caplog, monkeypatch):
    monkeypatch.setattr(knowledge, "FRESH_S", 600.0)
    (kb_dir / "copiando.docx").write_bytes(b"PK\x03\x04 a medias")
    kb = KnowledgeBase(cfg, folder=kb_dir, embed=FakeEmbed())
    with caplog.at_level(logging.WARNING, logger="jotahcron.knowledge"):
        status = await kb.refresh()
    assert not [r for r in caplog.records if r.name == "jotahcron.knowledge"]
    assert status["skipped"] == [] and kb.has_documents() is True


async def test_a_missing_parser_is_logged_once(cfg, kb_dir, monkeypatch, caplog):
    real = importlib.import_module

    def without_olefile(name, *args, **kwargs):
        if name == "olefile":
            raise ImportError("No module named 'olefile'")
        return real(name, *args, **kwargs)

    monkeypatch.setattr(importlib, "import_module", without_olefile)
    (kb_dir / "uno.doc").write_bytes(knowledge._OLE + b"\0" * 2000)
    (kb_dir / "dos.doc").write_bytes(knowledge._OLE + b"\0" * 2000)
    write(kb_dir, "notas.txt", "alpha beta")
    kb = KnowledgeBase(cfg, folder=kb_dir, embed=FakeEmbed())
    with caplog.at_level(logging.WARNING, logger="jotahcron.knowledge"):
        status = await kb.refresh()
    lines = [r.getMessage() for r in caplog.records if r.name == "jotahcron.knowledge"]
    assert len(lines) == 1 and "olefile" in lines[0]
    assert status["skipped"] == ["dos.doc", "uno.doc"]
    assert await kb.search("alpha beta") == ["«notas»: alpha beta"]


async def test_ollama_down_is_logged_once_and_nothing_is_read_twice(cfg, kb_dir, monkeypatch, caplog):
    monkeypatch.setattr(knowledge, "RETRY_S", 0.0)
    reads = []
    real = knowledge.read_document
    monkeypatch.setattr(knowledge, "read_document", lambda path: reads.append(path.name) or real(path))
    write(kb_dir, "a.txt", "alpha beta")
    embed = FakeEmbed()
    embed.error = LLMUnavailable("No pude conectar con Ollama en http://127.0.0.1:11434")
    kb = KnowledgeBase(cfg, folder=kb_dir, embed=embed)
    with caplog.at_level(logging.INFO, logger="jotahcron.knowledge"):
        assert await kb.search("alpha beta") == []
        assert await kb.search("alpha beta") == []
        ours = [r for r in caplog.records if r.name == "jotahcron.knowledge"]
        warned = [r.getMessage() for r in ours if r.levelno == logging.WARNING]
        assert len(warned) == 1 and "Ollama" in warned[0]
        assert kb.status()["error"].startswith("No pude conectar")
        embed.error = None
        assert await kb.search("alpha beta") == ["«a»: alpha beta"]
    assert reads == ["a.txt"]
    assert any("otra vez" in r.getMessage() for r in caplog.records
               if r.name == "jotahcron.knowledge" and r.levelno == logging.INFO)
    assert kb.status()["error"] is None


async def test_reading_runs_in_a_worker_thread(cfg, kb_dir, monkeypatch):
    real = knowledge.read_document

    def slow(path):
        time.sleep(0.4)
        return real(path)

    monkeypatch.setattr(knowledge, "read_document", slow)
    write(kb_dir, "a.txt", "alpha beta")
    kb = KnowledgeBase(cfg, folder=kb_dir, embed=FakeEmbed())
    ticks = 0

    async def ticker():
        nonlocal ticks
        while True:
            ticks += 1
            await asyncio.sleep(0.01)

    task = asyncio.create_task(ticker())
    await kb.refresh()
    task.cancel()
    assert ticks >= 15


async def test_a_slow_build_does_not_hold_the_answer(cfg, kb_dir):
    cfg.patch({"knowledge": {"wait_s": 0.05}})
    write(kb_dir, "a.txt", "alpha beta")
    embed = FakeEmbed(delay=0.5)
    kb = KnowledgeBase(cfg, folder=kb_dir, embed=embed)
    started = time.monotonic()
    assert await kb.search("alpha beta") == []
    assert time.monotonic() - started < 0.4
    assert kb.status()["indexing"] is True
    await kb.refresh()
    assert await kb.search("alpha beta") == ["«a»: alpha beta"]


async def test_concurrent_searches_share_one_build(cfg, kb_dir):
    for i in range(5):
        write(kb_dir, f"doc{i}.txt", f"alpha documento{i}")
    embed = FakeEmbed(delay=0.02)
    kb = KnowledgeBase(cfg, folder=kb_dir, embed=embed)
    first, second = await asyncio.gather(kb.search("alpha documento3"), kb.search("alpha documento3"))
    assert first == second and first[0] == "«doc3»: alpha documento3"
    assert sorted(embed.chunks()) == sorted(set(embed.chunks())) and len(embed.chunks()) == 5


async def test_indexing_waits_while_a_reply_is_being_generated(cfg, kb_dir):
    cfg.patch({"knowledge": {"wait_s": 0.0, "index_pause_s": 0.6}})
    write(kb_dir, "a.txt", "alpha beta")
    embed = FakeEmbed()
    kb = KnowledgeBase(cfg, folder=kb_dir, embed=embed)
    assert await kb.search("alpha beta") == []
    await asyncio.sleep(0.25)
    assert embed.chunks() == []
    await kb.refresh()
    assert embed.chunks() == ["«a»: alpha beta"]


async def test_a_removed_document_is_not_quoted_even_during_a_long_build(cfg, kb_dir):
    write(kb_dir, "a.txt", "alpha beta")
    embed = FakeEmbed()
    kb = KnowledgeBase(cfg, folder=kb_dir, embed=embed)
    await kb.refresh()
    cfg.patch({"knowledge": {"wait_s": 0.0}})
    embed.delay = 30
    write(kb_dir, "largo.txt", "omega " * 50)
    assert await kb.search("alpha beta") == ["«a»: alpha beta"]
    assert kb.status()["indexing"] is True
    (kb_dir / "a.txt").unlink()
    assert await kb.search("alpha beta") == []
    await kb.aclose()


async def test_aclose_stops_a_build_in_progress(cfg, kb_dir):
    cfg.patch({"knowledge": {"wait_s": 0.0}})
    write(kb_dir, "a.txt", "alpha beta")
    kb = KnowledgeBase(cfg, folder=kb_dir, embed=FakeEmbed(delay=30))
    await kb.search("alpha")
    assert kb.status()["indexing"] is True
    started = time.monotonic()
    await kb.aclose()
    assert time.monotonic() - started < 2 and kb.status()["indexing"] is False


async def test_only_the_cache_is_written_inside_kb(cfg, kb_dir):
    write(kb_dir, "README.md", "# Instrucciones")
    write(kb_dir, "notas/a.txt", "alpha beta")
    before = {p: p.stat().st_mtime_ns for p in kb_dir.rglob("*") if p.is_file()}
    await KnowledgeBase(cfg, folder=kb_dir, embed=FakeEmbed()).refresh()
    after = {p: p.stat().st_mtime_ns for p in kb_dir.rglob("*") if p.is_file()}
    assert {p: m for p, m in after.items() if p in before} == before
    assert set(after) - set(before) == {kb_dir / ".cache" / "knowledge.json"}


def _embeddinggemma() -> bool:
    import httpx

    base = load_config(persist=False).get("llm.base_url")
    try:
        names = {m["name"] for m in httpx.get(f"{base}/api/tags", timeout=2.0).json()["models"]}
    except (httpx.HTTPError, ValueError, KeyError):
        return False
    return bool(names & {"embeddinggemma", "embeddinggemma:latest"})


@pytest.mark.ollama
@pytest.mark.slow
async def test_live_embeddinggemma_finds_the_right_document(tmp_path):
    if not _embeddinggemma():
        pytest.skip("Ollama no responde o falta embeddinggemma")
    from jotahcron.llm import OllamaClient

    cfg = load_config(tmp_path / "no-config.json", persist=False)
    cfg.patch({"llm": {"embed_model": "embeddinggemma"}})
    folder = tmp_path / "kb"
    write(folder, "casa.txt", "Notas de la casa. La contraseña del wifi de invitados es GatoAzul2024 y la red se "
                              "llama Casa_Invitados. El router está en el salón, detrás de la tele.")
    write(folder, "recetas/pan.md", "# Pan casero\n\n500 g de harina, 320 ml de agua tibia, 10 g de sal y 7 g de "
                                    "levadura. Hornear a 220 °C durante 35 minutos.")
    write(folder, "precios.csv", "Producto;Precio\nCafé;2,5\nTé verde;1,8\nCroissant;1,6\n")
    llm = OllamaClient(cfg)
    try:
        kb = KnowledgeBase(cfg, folder=folder, embed=llm.embed)
        await kb.refresh()
        hits = await kb.search("¿cuál es la clave del wifi?")
        assert hits and hits[0].startswith("«casa»:")
        hits = await kb.search("¿a qué temperatura horneo el pan?")
        assert hits and hits[0].startswith("«recetas/pan»:")
        hits = await kb.search("¿cuánto cuesta el café?")
        assert hits and hits[0].startswith("«precios»:")
        for chitchat in ("hola, ¿cómo estás?", "cuéntame un chiste", "gracias, eso es todo"):
            assert await kb.search(chitchat) == [], chitchat
        assert kb.last_search["ms"] < 2000
    finally:
        await llm.aclose()
