"""仅在内存构造最小 PDF，同一份入口覆盖实际子进程、缺依赖及资源超限。"""
import importlib.util
import json
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch
import zlib

from reda.understanding import vector


def pdf_bytes(pages):
    """每页为 (旋转角度, 绘图指令)，PDF 结构、字体声明与交叉引用表均在此生成。"""
    kids = " ".join(f"{4 + 2*i} 0 R" for i in range(len(pages)))
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        f"<< /Type /Pages /Kids [{kids}] /Count {len(pages)} >>".encode(),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    for rotation, commands in pages:
        content = zlib.compress(commands.encode("ascii"))
        objects.append((f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 180 110] /Rotate {rotation} "
                        f"/Resources << /Font << /F1 3 0 R >> >> /Contents {len(objects)+2} 0 R >>").encode())
        objects.append(f"<< /Length {len(content)} /Filter /FlateDecode >>\nstream\n".encode()
                       + content + b"\nendstream")
    raw = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, obj in enumerate(objects, 1):
        offsets.append(len(raw))
        raw.extend(f"{i} 0 obj\n".encode() + obj + b"\nendobj\n")
    start = len(raw)
    raw.extend(f"xref\n0 {len(objects)+1}\n0000000000 65535 f \n".encode())
    for offset in offsets:
        raw.extend(f"{offset:010} 00000 n \n".encode())
    raw.extend((f"trailer\n<< /Size {len(objects)+1} /Root 1 0 R >>\n"
                f"startxref\n{start}\n%%EOF\n").encode())
    return bytes(raw)


PDF_AVAILABLE = importlib.util.find_spec("pdfminer") is not None


class VectorPdfTests(unittest.TestCase):
    def read(self, content):
        with patch.object(vector, "read_file", return_value=content):
            out = vector.read(Path("memory.PDF"))
        json.dumps(out, allow_nan=False)
        self.assertFalse(out["verified"])
        return out

    @unittest.skipUnless(PDF_AVAILABLE, "需要已有可选 PDF 依赖")
    def test_rotation_two_pages_and_text(self):
        out = self.read(pdf_bytes([
            (0, """0.3 w 10 70 m 60 70 l S 60 70 m 60 70 l S
                   60 20 30 30 re S
                   BT /F1 9 Tf 60 78 Td (R) Tj (12) Tj ET
                   BT /F1 9 Tf 60 65 Td (10k) Tj ET
                   BT /F1 9 Tf 10 70 Td (SCL) Tj ET
                   BT /F1 9 Tf 60 70 Td (R12.1) Tj ET
                   BT /F1 9 Tf 3 Tr 100 70 Td (U99) Tj ET"""),
            (90, """10 70 m 60 70 l S
                    BT /F1 9 Tf 60 70 Td (C9) Tj ET
                    0 0 m 2 4 6 8 10 11 c S""")]))
        self.assertEqual(out["status"], "candidates", out["issues"])
        self.assertEqual([p["width"] for p in out["pages"]], [180, 110])
        self.assertEqual([(s["page"], s["a"], s["b"]) for s in out["segments"]],
                         [("1", [10,40], [60,40]), ("1", [60,40], [60,40]), ("2", [70,10], [70,60])])
        self.assertEqual([(p["ref"], p["value"]) for p in out["parts"]], [("R12", "10k"), ("C9", "")])
        self.assertEqual(out["texts"][-1]["angle"], 90)
        self.assertEqual(out["labels"][0]["point"], [10,40])
        self.assertEqual(len(out["pins"]), 1)
        self.assertEqual(out["pins"][0]["name"], "")
        self.assertEqual(out["pins"][0]["point"], [60,40])
        self.assertEqual(len(out["zero_length"]), 1)
        self.assertEqual({p["kind"] for p in out["primitives"]}, {"line", "rect", "curve"})

    @unittest.skipUnless(PDF_AVAILABLE, "需要已有可选 PDF 依赖")
    def test_pdf_cubic_dot_and_dashes(self):
        out = self.read(pdf_bytes([(0, """
          5 50 m 95 50 l S 50 5 m 50 95 l S
          52 50 m 52 51.104 51.104 52 50 52 c
          48.896 52 48 51.104 48 50 c 48 48.896 48.896 48 50 48 c
          51.104 48 52 48.896 52 50 c f
          [1 2] 0 d 10 10 m 90 90 l S""")]))
        self.assertEqual(len(out["segments"]), 2)
        self.assertEqual(out["junctions"][0]["point"], [50,60])
        self.assertFalse(out["junctions"][0]["confirmed"])
        self.assertEqual(len(out["crossings"]), 1)

    @unittest.skipUnless(PDF_AVAILABLE, "需要已有可选 PDF 依赖")
    def test_style_classification_does_not_depend_on_green(self):
        # 两种颜色交替充当导线，重复等长的短线用作引脚层。
        for wire, pin in (("1 0 0", "0 0 1"), ("0 0 1", "1 0 0")):
            commands = [wire + " RG"]
            x = 10
            for i in range(15):
                step = i % 3 + 3
                commands.append(f"{x} 20 m {x+step} 20 l S")
                x += step
            commands.append(pin + " RG")
            commands.extend(f"40 {y} m 46 {y} l S" for y in range(50, 90, 2))
            out = self.read(pdf_bytes([(0, " ".join(commands))]))
            self.assertEqual(len(out["segments"]), 15)
            self.assertEqual(sum(p["class"] == "pin_stub" for p in out["primitives"]), 20)

    def test_failed_pdf_has_no_partial_candidate(self):
        for exc in (ImportError(), subprocess.TimeoutExpired("worker", 15), MemoryError()):
            with patch.object(vector.vector_pdf, "parse", side_effect=exc):
                out = self.read(b"%PDF-1.4\n")
                self.assertEqual(out["status"], "unknown")
                self.assertEqual(out["segments"], [])
                self.assertTrue(out["issues"])
        for raw in (b"", b"not pdf", b"%PDF-1.4\ninvalid"):
            self.assertEqual(self.read(raw)["status"], "unknown")
