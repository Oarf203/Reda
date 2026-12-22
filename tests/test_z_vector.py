"""Z09–12 合成 SVG 与不可信输入。内存替代文件读取，不写样板或临时文件。"""
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from reda.understanding import vector
from reda.understanding.topology import reconstruct


class VectorTests(unittest.TestCase):
    def read(self, raw, ext="svg"):
        with patch.object(vector, "read_file", return_value=raw):
            out = vector.read(Path("synthetic." + ext))
        json.dumps(out, allow_nan=False)
        self.assertFalse(out["verified"])
        self.assertNotEqual(out["status"], "pass")
        for key in ("parts", "segments", "labels", "junctions", "pins", "issues"):
            self.assertIsInstance(out[key], list)
        for key in ("parts", "segments", "labels", "junctions", "pins"):
            for row in out[key]:
                self.assertIsInstance(row["page"], str)
        return out

    def svg(self, content):
        raw = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 120 90">'
               + content + '</svg>').encode()
        out = self.read(raw)
        self.assertEqual(out["status"], "candidates", out["issues"])
        return out

    def test_transform_use_and_text(self):
        out = self.svg("""
          <defs><g id="lead"><path class="wire" d="m1 1h5v3l2 -1"/>
             <text x="1" y="1">R17</text><text x="1" y="9">4k7</text></g></defs>
          <g transform="translate(40,5) rotate(90)"><use href="#lead" x="2" y="1"/></g>
          <g display="none"><line x2="32"/><text>U9</text></g>
          <g style="visibility:hidden"><circle r="3"/></g>
          <line x2="33" stroke="none"/><path stroke-dasharray="2 3" d="M1,1 L8 20"/>
        """)
        self.assertEqual([(r["a"], r["b"]) for r in out["segments"]],
                         [([38, 8], [38, 13]), ([38, 13], [35, 13]), ([35, 13], [36, 15])])
        self.assertEqual(len(out["parts"]), 1)
        r = out["parts"][0]
        self.assertEqual([r[k] for k in ("ref", "x", "y", "value")], ["R17", 38, 8, "4k7"])
        self.assertEqual(out["texts"][0]["angle"], 90)

    def test_geometry_and_scope(self):
        out = self.svg("""
          <rect x="1" y="1" width="118" height="88" fill="none" stroke="gray"/>
          <path class="symbol" d="M20,4 L33,12"/>
          <path d="M1,2 C2,9 30,0 33,6"/>
          <polygon points="1,2 3,2 4,3"/>
          <path class="wire" d="M10 30H30 M50 30L80 30"/>
          <g data-ref="U2" data-value="芯片">
            <rect x="30" y="15" width="20" height="30"/>
            <line data-pin="01" data-name=" " x1="30" y1="30" x2="35" y2="30"/>
            <circle data-pin="02" data-name="OUT" cx="50" cy="30" r="1"/>
          </g>
          <text class="port" data-scope="hierarchical" data-target-page="2" x="10" y="30">输入</text>
          <text class="label" data-scope="global" x="80" y="30">GND</text>
          <text x="68" y="30">SCL</text>
        """)
        self.assertEqual(out["parts"][0]["value"], "芯片")
        self.assertEqual(len(out["segments"]), 2)
        self.assertEqual(len(out["junctions"]), 0)
        self.assertIn("frame", {p["class"] for p in out["primitives"]})
        self.assertEqual([(p["ref"], p["pin"], p["name"], p["point"]) for p in out["pins"]],
                         [("U2", "01", "", [30, 30]), ("U2", "02", "OUT", [50, 30])])
        self.assertEqual([(s["text"], s["scope"]) for s in out["labels"]],
                         [("输入", "hierarchical"), ("GND", "global"), ("SCL", "unknown")])
        self.assertEqual(out["ports"][0]["target_page"], "2")

    def test_four_way_without_dot(self):
        for path in ("M0 10H20 M10 0V20", "M0 10H10H20 M10 0V20",
                     "M0 10H10H20 M10 0V10V20", "M0 0L10 10 20 20 M0 20L20 0"):
            with self.subTest(path=path):
                out = self.svg(f'<path stroke="#234" d="{path}"/>')
                self.assertEqual(out["junctions"], [])
                self.assertEqual([q["point"] for q in out["crossings"]], [[10, 10]])

    def test_explicit_dot_candidate_hollow_and_t(self):
        base = '<path d="M0 10H20 M10 0V20 M15 10V30" class="wire"/>'
        for attrs, expected in (('class="junction"', True), ('fill="black"', False),
                                ('fill="none" stroke="red"', None)):
            with self.subTest(attrs=attrs):
                out = self.svg(base + f'<circle {attrs} r="2" cx="10" cy="10"/>')
                self.assertEqual([j["confirmed"] for j in out["junctions"]],
                                 [] if expected is None else [expected])
                self.assertEqual(len(out["crossings"]), 0 if expected else 1)
                self.assertEqual([q["point"] for q in out["branches"]], [[15, 10]])

    def test_zero_length_label_not_lost(self):
        out = self.svg("""
          <line x1="1" y1="4" x2="1" y2="4" data-net="D-"/>
          <text data-scope="local" x="1" y="4">D-</text>
          <circle class="junction" cx="1" cy="4" r="2"/>
        """)
        self.assertEqual(out["zero_length"], out["segments"])
        self.assertEqual(out["segments"][0]["net"], "D-")
        self.assertEqual(out["labels"][0]["point"], [1, 4])
        self.assertEqual(out["junctions"], [])

    def test_ambiguous_nearby_and_distant_labels(self):
        out = self.svg("""
          <path class="wire" d="M10 10h80 M10 20h80"/>
          <text x="20" y="15" class="label">SDA</text>
          <text x="20" y="80" class="port">B</text>
          <text x="20" y="9" data-scope="project">CLK</text>
          <text class="pin" data-ref="U1" data-pin=" " x="10" y="20">PD</text>
          <text class="label" x="20" y="10">  </text>
        """)
        self.assertEqual(out["pins"], [])
        self.assertEqual(len(out["unbound"]), 4)
        self.assertEqual(len(out["labels"]), 1)
        self.assertEqual(out["labels"][0]["scope"], "unknown")
        self.assertEqual(out["labels"][0]["point"], [20, 10])

    def test_pin_number_conflicts_and_missing_display_name(self):
        out = self.svg("""
          <polyline class="wire" points="0,5 50,5 60,5"/>
          <text x="0" y="5">U1.4</text><text x="60" y="5">U1:4</text>
          <text data-ref="U2" data-pin="A5" x="50" y="5"> </text>
        """)
        self.assertEqual([(p["ref"], p["pin"], p["name"]) for p in out["pins"]], [("U2", "A5", "")])
        self.assertTrue(any("冲突" in m for m in out["issues"]))

    def test_ordinary_number_near_unique_part(self):
        out = self.svg("""
          <path class="wire" d="M0,12 L25,12"/>
          <text x="22" y="3"><tspan>R</tspan><tspan>5</tspan></text>
          <text x="25" y="12">1</text><text x="0" y="12">3V3</text>
        """)
        self.assertEqual(out["pins"][0]["ref"], "R5")
        self.assertEqual(out["pins"][0]["pin"], "1")
        self.assertEqual(out["labels"][0]["text"], "3V3")
        self.assertEqual(out["pins"][0]["evidence"], "inferred")
        self.assertIsNone(reconstruct(out)["pins"][0]["net"])

    def test_unconfirmed_dot_does_not_join_four_split_arms(self):
        for tag, lower in (("", 2), ('class="junction"', 1)):
            out = self.svg(f"""
              <path class="wire" d="M10 1V10V20 M1 10H10H20"/>
              <circle cx="10" cy="10" r="1.8" {tag}/>
              <text data-scope="page" x="1" y="10">AUX</text>
              <text data-ref="J9" data-pin="B1" data-name="" x="20" y="10"/>
            """)
            graph = reconstruct(out)
            self.assertEqual(len(graph["bounds"]["lower"]), lower)
            self.assertEqual(len(graph["bounds"]["upper"]), 1)
            self.assertEqual(graph["pins"][0]["net"], "AUX")
            self.assertEqual(out["pins"][0]["name"], "")

    def test_port_outline_bus_and_exact_anchor(self):
        out = self.svg("""
          <line class="wire" x1="25" y1="20" x2="58" y2="20" stroke="black"/>
          <polygon points="0,15 19,15 25,20 19,25 0,25" stroke="red" fill="none"/>
          <text x="2" y="22">EN</text>
          <text class="label" text-anchor="end" x="58" y="20" data-scope="local">OUT</text>
          <line class="bus" x1="5" y1="50" x2="80" y2="50" data-net="D[3:0]"/>
        """)
        self.assertEqual([(p["point"],p["text"]) for p in out["ports"]], [([25,20],"EN")])
        self.assertEqual(out["labels"][1]["point"], [58,20])
        self.assertTrue(out["segments"][1]["bus"])
        self.assertEqual(reconstruct(out)["bounds"]["lower"], [[0]])

    def test_pin_straddling_two_wires_is_not_assigned(self):
        out = self.svg("""
          <path class="wire" d="M1,5H10 M20,5H30"/>
          <line x1="10" y1="5" x2="20" y2="5" data-pin="1" data-ref="J4"/>
          <text x="10" y="5" data-ref="J4" data-pin="unknown">OUT</text>
          <line x1="2" x2="50" stroke-opacity="0"/>
        """)
        self.assertEqual(len(out["segments"]), 2)
        self.assertEqual(out["pins"], [])
        self.assertEqual(len(out["unbound"]), 2)

    def test_pin_name_requires_unique_text_inside_symbol(self):
        for names, expected in (('<text x="35" y="32">CLK</text>', "CLK"),
                                ('<text x="35" y="32">CLK</text><text x="36" y="31">ALT</text>', ""),
                                ('<text x="35" y="42">OUT</text>', "")):
            with self.subTest(expected=expected):
                out = self.svg(f"""
                  <line class="wire" x1="1" y1="30" x2="20" y2="30"/>
                  <line class="pin-stub" x1="20" y1="30" x2="30" y2="30"/>
                  <rect data-ref="U7" x="30" y="10" width="70" height="51"/>
                  <text x="21" y="29">5</text>{names}
                """)
                self.assertEqual(len(out["pins"]), 1)
                self.assertEqual(out["pins"][0]["name"], expected)
                self.assertEqual(out["pins"][0]["point"], [20,30])

    def test_reject_entities_recursion_nonfinite_and_path(self):
        for raw in ('<!DOCTYPE svg [<!ENTITY test "X">]><svg>&test;</svg>',
                    '<svg><g id="loop"><use href="#loop"/></g></svg>',
                    '<svg><line x2="NaN"/></svg>', '<svg><path d="M0 1 L3 1e900"/></svg>',
                    '<svg><line x2="1.0000000001"/></svg>',
                    '<svg><line x2="1e-9999999999999999999999"/></svg>',
                    '<svg><path d="M0 0 H2 L"/></svg>', '<html></html>',
                    '<svg>' + '<g>'*51 + '</g>'*51 + '</svg>',
                    '<svg><text>'+'甲'*300+'</text></svg>'):
            with self.subTest(raw=raw[:40]):
                out = self.read(raw.encode())
                self.assertEqual(out["status"], "unknown")
                self.assertTrue(out["issues"])
                self.assertEqual(out["segments"], [])
        for path in (None, "x.svg", Path("a.txt"), Path("../x.svg"), Path("absent-vector-1.svg")):
            out = vector.read(path)
            self.assertEqual(out["status"], "unknown")
            self.assertTrue(out["issues"])

    def test_no_external_content(self):
        out = self.svg("""
           <image href="https://example.invalid/t"/>
           <use href="file:///unknown.svg#x"/><script>throw 5</script>
           <g transform="matrix(2,0,0,2,1,4)"><line class="wire" x2="4"/></g>
        """)
        self.assertEqual(out["segments"][0]["b"], [9,4])
        self.assertTrue(out["issues"])
        self.assertNotIn("example.invalid", json.dumps(out))

    def test_geometry_limit_returns_no_partial_wires(self):
        with patch("reda.understanding.topo_geometry.MAX_WORK", 4):
            out = self.read(b'<svg><path d="M0 0H10 M0 1H10 M0 2H10"/></svg>')
        self.assertEqual(out["status"], "unknown")
        self.assertEqual(out["segments"], [])
        self.assertTrue(any("超限" in i for i in out["issues"]))
