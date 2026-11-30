"""Export a saved invoice using an isolated LibreOffice profile and DOCX copy."""
from pathlib import Path
import os
import subprocess
import sys
import tempfile
from xml.dom import minidom
from zipfile import ZipFile

DRAW = "http://schemas.openxmlformats.org/drawingml/2006/main"
WORD = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
SHAPE = "http://schemas.microsoft.com/office/word/2010/wordprocessingShape"
VML = "urn:schemas-microsoft-com:vml"


def transparent_billing_boxes(document):
    for uri, name in [(SHAPE, "wsp"), (VML, "shape")]:
        for shape in document.getElementsByTagNameNS(uri, name):
            paragraphs = shape.getElementsByTagNameNS(WORD, "p")
            labels = ["".join(t.firstChild.data for t in p.getElementsByTagNameNS(WORD, "t")
                              if t.firstChild).strip().casefold() for p in paragraphs]
            if "bill to:" not in labels:
                continue
            if uri == VML:
                shape.setAttribute("filled", "f")
                continue
            for props in shape.getElementsByTagNameNS(SHAPE, "spPr"):
                for fill in list(props.childNodes):
                    if fill.namespaceURI == DRAW and fill.localName == "solidFill":
                        props.replaceChild(document.createElementNS(DRAW, "a:noFill"), fill)


def export(source, destination, converter):
    if source.suffix.lower() != ".docx" or destination.suffix.lower() != ".pdf":
        raise ValueError("Word(.docx) 파일과 PDF 저장 위치를 확인해 주세요.")
    with tempfile.TemporaryDirectory() as scratch:
        root = Path(scratch)
        copy = root / "invoice.docx"
        with ZipFile(source) as before, ZipFile(copy, "w") as after:
            for entry in before.infolist():
                body = before.read(entry)
                if entry.filename == "word/document.xml":
                    doc = minidom.parseString(body)
                    transparent_billing_boxes(doc)
                    body = doc.toxml(encoding="UTF-8")
                after.writestr(entry, body)
        subprocess.run([converter, "-env:UserInstallation=" + (root / "profile").as_uri(),
                        "--headless", "--convert-to", "pdf", "--outdir", str(root), str(copy)],
                       check=True, timeout=90, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        pdf = (root / "invoice.pdf").read_bytes()
        if not pdf.startswith(b"%PDF-") or b"%%EOF" not in pdf[-1024:]:
            raise ValueError("완성된 PDF를 확인할 수 없습니다.")
        with tempfile.NamedTemporaryFile(dir=destination.parent, delete=False) as file:
            temp = Path(file.name)
        try:
            temp.write_bytes(pdf)
            os.replace(temp, destination)
        finally:
            temp.unlink(missing_ok=True)


if __name__ == "__main__":
    export(Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3])
