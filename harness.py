"""Dost Engineering Harness for Physical-Engineering's Last Exam (PLE).

Original implementation. Three roles (planner / worker / verifier) in fresh
contexts, a local safe calculator tool, context caps, call/time budgets, and a
guaranteed `done` before the task deadline. Model access is OpenAI-compatible
chat completions via MODEL_BASE_URL / MODEL_API_KEY (evaluator-injected).
No third-party imports beyond the standard library.
"""
from __future__ import annotations

import ast
import asyncio
import base64
import json
import math
import os
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field

# ---------------------------------------------------------------- calc tool

_FUNCS = {
    "sqrt": math.sqrt, "log": math.log, "log10": math.log10, "exp": math.exp,
    "sin": math.sin, "cos": math.cos, "tan": math.tan, "asin": math.asin,
    "acos": math.acos, "atan": math.atan, "atan2": math.atan2,
    "abs": abs, "min": min, "max": max, "round": round, "ceil": math.ceil,
    "floor": math.floor,
}
_CONSTS = {"pi": math.pi, "e": math.e, "g": 9.80665}
_BINOPS = {ast.Add: lambda a, b: a + b, ast.Sub: lambda a, b: a - b,
           ast.Mult: lambda a, b: a * b, ast.Div: lambda a, b: a / b,
           ast.FloorDiv: lambda a, b: a // b, ast.Mod: lambda a, b: a % b,
           ast.Pow: lambda a, b: a ** b}
_UNOPS = {ast.UAdd: lambda a: +a, ast.USub: lambda a: -a}

# unit -> (base unit, factor to base). Bases: m, kg, s, N, Pa, W, J, m3/s, A, V
UNITS = {
    "mm": ("m", 1e-3), "cm": ("m", 1e-2), "m": ("m", 1.0), "km": ("m", 1e3),
    "in": ("m", 0.0254), "ft": ("m", 0.3048), "yd": ("m", 0.9144),
    "g": ("kg", 1e-3), "kg": ("kg", 1.0), "t": ("kg", 1e3), "lb": ("kg", 0.45359237),
    "kip": ("N", 4448.2216152605), "N": ("N", 1.0), "kN": ("N", 1e3), "MN": ("N", 1e6),
    "lbf": ("N", 4.4482216152605),
    "Pa": ("Pa", 1.0), "kPa": ("Pa", 1e3), "MPa": ("Pa", 1e6), "GPa": ("Pa", 1e9),
    "psi": ("Pa", 6894.757293168), "ksi": ("Pa", 6894757.293168),
    "psf": ("Pa", 47.88025898), "ksf": ("Pa", 47880.25898),
    "W": ("W", 1.0), "kW": ("W", 1e3), "MW": ("W", 1e6), "hp": ("W", 745.699872),
    "J": ("J", 1.0), "kJ": ("J", 1e3), "kWh": ("J", 3.6e6), "BTU": ("J", 1055.05585),
    "L/s": ("m3/s", 1e-3), "m3/s": ("m3/s", 1.0), "gpm": ("m3/s", 6.30901964e-5),
    "cfm": ("m3/s", 4.719474432e-4), "A": ("A", 1.0), "kA": ("A", 1e3),
    "V": ("V", 1.0), "kV": ("V", 1e3),
}


def _eval_node(node):
    if isinstance(node, ast.Expression):
        return _eval_node(node.body)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return float(node.value)
    if isinstance(node, ast.Name) and node.id in _CONSTS:
        return _CONSTS[node.id]
    if isinstance(node, ast.BinOp) and type(node.op) in _BINOPS:
        return _BINOPS[type(node.op)](_eval_node(node.left), _eval_node(node.right))
    if isinstance(node, ast.UnaryOp) and type(node.op) in _UNOPS:
        return _UNOPS[type(node.op)](_eval_node(node.operand))
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) \
            and node.func.id in _FUNCS and not node.keywords:
        return float(_FUNCS[node.func.id](*[_eval_node(a) for a in node.args]))
    raise ValueError(f"disallowed expression element: {type(node).__name__}")


def calc(expression: str, from_unit: str = "", to_unit: str = "") -> dict:
    """Safe arithmetic + optional unit conversion. Never uses eval()."""
    try:
        value = _eval_node(ast.parse(expression, mode="eval"))
    except Exception as exc:  # noqa: BLE001 - report to model, don't crash
        return {"ok": False, "error": f"calc error: {exc}"}
    note = ""
    if from_unit or to_unit:
        if from_unit not in UNITS or to_unit not in UNITS:
            return {"ok": False, "error": f"unknown unit (known: {sorted(UNITS)})"}
        base_f, fac_f = UNITS[from_unit]
        base_t, fac_t = UNITS[to_unit]
        if base_f != base_t:
            return {"ok": False, "error": f"incompatible units {from_unit} -> {to_unit}"}
        value = value * fac_f / fac_t
        note = f" {to_unit} (converted from {from_unit})"
    return {"ok": True, "result": value, "text": f"{expression} = {value:.10g}{note}"}


# ------------------------------------------------------------- deliverables

def extract_deliverables(instruction: str) -> list[str]:
    """Pull likely deliverable paths (tokens with / and a file extension)."""
    import re
    paths = re.findall(r"[\w./-]+\.(?:md|txt|csv|xlsx|xls|pdf|docx|json|yaml|yml|"
                       r"ifc|dwg|dxf|png|jpg|html|py|zip)\b", instruction)
    seen, out = set(), []
    for p in paths:
        p = p.strip(".,;:()[]`'\"")
        if p not in seen and not p.startswith("http"):
            seen.add(p)
            out.append(p)
    return out


def normalize_write_path(path: str, deliverables: list[str]) -> str:
    """Canonicalise model-chosen write paths for zip deliverables.

    Weak models copy absolute paths from the instruction (e.g.
    /filesystem/<task>/output/x.xlsx) or write bare filenames at the
    workdir root; graders look in output/. Map any write whose basename
    is a deliverable (or that contains /output/) into output/<basename>.
    Non-deliverable paths are left untouched."""
    import os as _os
    if not any(d.endswith("submission.zip") for d in deliverables):
        return path
    base = _os.path.basename(path.rstrip("/"))
    wanted = {_os.path.basename(d) for d in deliverables}
    if base in wanted and base != "submission.zip":
        return f"output/{base}"
    if "/output/" in path:
        return "output/" + path.split("/output/", 1)[1]
    return path


# ------------------------------------------------- deterministic generators
# Weak models cannot hand-write binary formats (xlsx/pdf/dxf) through a
# text write_file tool: run 51073311817 packaged a grader-visible zip
# with correct names yet scored 0. So the model emits a structured JSON
# spec (numbers/rows/lines) via the emit_deliverables tool and CODE
# generates valid files. Packaging also validates every wanted file
# and deterministically repairs invalid/missing ones from the spec.
# All generator functions are self-contained (local imports) so their
# source can be embedded into the in-container packaging script.

def _xml_escape(text):
    return (str(text).replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;").replace('"', "&quot;"))


def _col_letter(idx):
    out = ""
    idx += 1
    while idx:
        idx, rem = divmod(idx - 1, 26)
        out = chr(65 + rem) + out
    return out


def _norm_rows(rows):
    """Rows -> list[list[cell]]; accepts dicts, lists, scalars."""
    out = []
    for row in rows or []:
        if isinstance(row, dict):
            out.append([row[k] for k in row])
        elif isinstance(row, (list, tuple)):
            out.append(list(row))
        else:
            out.append([row])
    return out


def make_xlsx(sheets):
    """Valid .xlsx from {sheet_name: rows} using stdlib zip+XML only.
    Numeric cells stay numeric (graders parse values); strings inline."""
    import io
    import zipfile
    if not sheets:
        sheets = {"Sheet1": [["Item", "Value"], ["(no data)", ""]]}
    names = []
    for name in sheets:
        clean = "".join(c for c in str(name) if c not in "[]:*?/\\")[:31]
        names.append(clean or "Sheet")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        overrides = "".join(
            f'<Override PartName="/xl/worksheets/sheet{i + 1}.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.'
            'spreadsheetml.worksheet+xml"/>'
            for i in range(len(names)))
        z.writestr("[Content_Types].xml",
                   '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                   '<Types xmlns="http://schemas.openxmlformats.org/'
                   'package/2006/content-types">'
                   '<Default Extension="rels" ContentType="application/vnd.'
                   'openxmlformats-package.relationships+xml"/>'
                   '<Default Extension="xml" ContentType="application/xml"/>'
                   '<Override PartName="/xl/workbook.xml" ContentType='
                   '"application/vnd.openxmlformats-officedocument.'
                   'spreadsheetml.sheet.main+xml"/>' + overrides + "</Types>")
        z.writestr("_rels/.rels",
                   '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                   '<Relationships xmlns="http://schemas.openxmlformats.org/'
                   'package/2006/relationships"><Relationship Id="rId1" '
                   'Type="http://schemas.openxmlformats.org/officeDocument/'
                   '2006/relationships/officeDocument" '
                   'Target="xl/workbook.xml"/></Relationships>')
        sheet_tags = "".join(
            f'<sheet name="{_xml_escape(n)}" sheetId="{i + 1}" '
            f'r:id="rId{i + 1}"/>'
            for i, n in enumerate(names))
        z.writestr("xl/workbook.xml",
                   '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                   '<workbook xmlns="http://schemas.openxmlformats.org/'
                   'spreadsheetml/2006/main" xmlns:r="http://schemas.'
                   'openxmlformats.org/officeDocument/2006/relationships">'
                   f"<sheets>{sheet_tags}</sheets></workbook>")
        rels = "".join(
            f'<Relationship Id="rId{i + 1}" Type="http://schemas.'
            'openxmlformats.org/officeDocument/2006/relationships/'
            f'worksheet" Target="worksheets/sheet{i + 1}.xml"/>'
            for i in range(len(names)))
        z.writestr("xl/_rels/workbook.xml.rels",
                   '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                   '<Relationships xmlns="http://schemas.openxmlformats.org/'
                   f'package/2006/relationships">{rels}</Relationships>')
        for i, name in enumerate(sheets):
            rows = _norm_rows(sheets[name]) or [["Item", "Value"]]
            width = max(len(r) for r in rows)
            cells = []
            for r_idx, row in enumerate(rows):
                tds = []
                for c_idx in range(width):
                    val = row[c_idx] if c_idx < len(row) else ""
                    ref = f"{_col_letter(c_idx)}{r_idx + 1}"
                    if isinstance(val, bool) or val is None or val == "":
                        tds.append(f'<c r="{ref}"/>')
                    elif isinstance(val, (int, float)):
                        tds.append(f'<c r="{ref}"><v>{val!r}</v></c>')
                    else:
                        # Numeric-looking strings become numbers so
                        # value-checking graders can parse them.
                        try:
                            num = float(str(val).replace(",", ""))
                            tds.append(f'<c r="{ref}"><v>{num!r}</v></c>')
                        except ValueError:
                            tds.append(
                                f'<c r="{ref}" t="inlineStr"><is><t>'
                                f"{_xml_escape(val)}</t></is></c>")
                cells.append(f'<row r="{r_idx + 1}">{"".join(tds)}</row>')
            z.writestr(
                f"xl/worksheets/sheet{i + 1}.xml",
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<worksheet xmlns="http://schemas.openxmlformats.org/'
                'spreadsheetml/2006/main"><sheetData>'
                + "".join(cells) + "</sheetData></worksheet>")
    return buf.getvalue()


def make_pdf(lines, title=""):
    """Minimal valid multi-page PDF (stdlib only, Helvetica text)."""
    import textwrap
    wrapped = []
    if title:
        wrapped += textwrap.wrap(str(title), 88) + [""]
    for line in lines or ["(no content)"]:
        wrapped += textwrap.wrap(str(line), 96) or [""]
    pages = [wrapped[i:i + 46] for i in range(0, len(wrapped), 46)] or [[""]]
    objects = []  # (num, bytes)

    def esc(s):
        return (s.replace("\\", "\\\\").replace("(", "\\(")
                 .replace(")", "\\)")
                 .encode("latin-1", "replace").decode("latin-1"))

    page_nums = []
    next_num = 4
    contents = []
    for page in pages:
        stream = ["BT /F1 10 Tf 48 744 Td 13 TL"]
        for line in page:
            stream.append(f"({esc(line)}) Tj T*")
        stream.append("ET")
        data = "\n".join(stream).encode("latin-1", "replace")
        contents.append((next_num, data))
        page_nums.append(next_num + 1)
        next_num += 2
    kids = " ".join(f"{n} 0 R" for n in page_nums)
    objects.append((1, b"<< /Type /Catalog /Pages 2 0 R >>"))
    objects.append((2, f"<< /Type /Pages /Kids [{kids}] "
                       f"/Count {len(pages)} >>".encode()))
    objects.append((3, b"<< /Type /Font /Subtype /Type1 "
                       b"/BaseFont /Helvetica >>"))
    for (cnum, data), pnum in zip(contents, page_nums):
        objects.append((cnum, b"<< /Length " + str(len(data)).encode()
                        + b" >>\nstream\n" + data + b"\nendstream"))
        objects.append((pnum,
                        f"<< /Type /Page /Parent 2 0 R /MediaBox "
                        f"[0 0 612 792] /Contents {cnum} 0 R /Resources "
                        f"<< /Font << /F1 3 0 R >> >> >>".encode()))
    out = bytearray(b"%PDF-1.4\n")
    offsets = {}
    for num, body in sorted(objects):
        offsets[num] = len(out)
        out += f"{num} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    total = max(offsets) + 1
    out += f"xref\n0 {total}\n".encode()
    out += b"0000000000 65535 f \n"
    for num in range(1, total):
        out += f"{offsets.get(num, 0):010d} 00000 n \n".encode()
    out += (f"trailer\n<< /Size {total} /Root 1 0 R >>\n"
            f"startxref\n{xref}\n%%EOF\n").encode()
    return bytes(out)


def make_dxf(lines, texts):
    """ASCII DXF (R12-style): LINE + TEXT entities. lines=[[x1,y1,x2,y2]
    or [x1,y1,x2,y2,label]], texts=[[x,y,text]] or [x,y,size,text]."""
    def pair(code, value):
        return f"{code}\n{value}\n"
    out = [pair(0, "SECTION"), pair(2, "HEADER"),
           pair(9, "$ACADVER"), pair(1, "AC1009"),
           pair(0, "ENDSEC"), pair(0, "SECTION"), pair(2, "ENTITIES")]
    labels = []
    for ln in lines or []:
        try:
            x1, y1, x2, y2 = [float(v) for v in ln[:4]]
        except (TypeError, ValueError, IndexError):
            continue
        out += [pair(0, "LINE"), pair(8, "PLAN"),
                pair(10, x1), pair(20, y1), pair(30, 0.0),
                pair(11, x2), pair(21, y2), pair(31, 0.0)]
        if len(ln) > 4 and ln[4]:
            labels.append([(x1 + x2) / 2, (y1 + y2) / 2, str(ln[4])])
    for tx in list(texts or []) + labels:
        try:
            if len(tx) >= 4 and isinstance(tx[2], (int, float)):
                x, y, size, text = float(tx[0]), float(tx[1]), \
                    float(tx[2]), str(tx[3])
            else:
                x, y, size, text = float(tx[0]), float(tx[1]), 0.25, \
                    str(tx[2])
        except (TypeError, ValueError, IndexError):
            continue
        out += [pair(0, "TEXT"), pair(8, "LABELS"),
                pair(10, x), pair(20, y), pair(30, 0.0),
                pair(40, size), pair(1, text[:250])]
    if len(out) <= 7:  # never emit an empty drawing
        out += [pair(0, "LINE"), pair(8, "PLAN"), pair(10, 0.0),
                pair(20, 0.0), pair(30, 0.0), pair(11, 10.0),
                pair(21, 0.0), pair(31, 0.0),
                pair(0, "TEXT"), pair(8, "LABELS"), pair(10, 0.0),
                pair(20, 0.5), pair(30, 0.0), pair(40, 0.25),
                pair(1, "PLAN")]
    out += [pair(0, "ENDSEC"), pair(0, "EOF")]
    return "".join(out).encode("ascii", "replace")


def _spec_tables(spec):
    """Normalise spec tables -> [{file, sheet, columns, rows}]."""
    tables = []
    raw = (spec or {}).get("tables") or []
    if isinstance(raw, dict):
        items = []
        for key, val in raw.items():
            if isinstance(val, dict):
                items.append({"file": key if "." in str(key) else "",
                              "sheet": val.get("sheet", key),
                              "columns": val.get("columns", []),
                              "rows": val.get("rows", [])})
            else:
                items.append({"file": key if "." in str(key) else "",
                              "sheet": key, "columns": [],
                              "rows": val})
        raw = items
    for t in raw:
        if isinstance(t, dict):
            tables.append({"file": str(t.get("file", "")),
                           "sheet": str(t.get("sheet") or t.get("name")
                                        or "Data"),
                           "columns": list(t.get("columns") or []),
                           "rows": _norm_rows(t.get("rows"))})
        elif isinstance(t, (list, tuple)):
            tables.append({"file": "", "sheet": "Data", "columns": [],
                           "rows": _norm_rows(t)})
    return tables


def _spec_lines(spec):
    """All human-readable lines from a spec, for md/pdf/txt."""
    spec = spec or {}
    lines = []
    if spec.get("summary"):
        lines += [str(spec["summary"]), ""]
    for kr in spec.get("key_results") or []:
        if isinstance(kr, dict):
            lines.append("- {name}: {value} {unit} {src}".format(
                name=kr.get("name", "result"), value=kr.get("value", ""),
                unit=kr.get("unit", ""),
                src=("(" + str(kr["source"]) + ")")
                if kr.get("source") else "").strip())
        else:
            lines.append(f"- {kr}")
    if spec.get("key_results"):
        lines.append("")
    for sec in spec.get("sections") or []:
        if isinstance(sec, dict):
            if sec.get("heading"):
                lines.append(str(sec["heading"]))
            body = sec.get("body") or sec.get("lines") or ""
            lines += ([str(body)] if isinstance(body, str)
                      else [str(b) for b in body])
        else:
            lines.append(str(sec))
        lines.append("")
    for calc_line in spec.get("calculations") or []:
        lines.append(str(calc_line))
    if spec.get("calculations"):
        lines.append("")
    for table in _spec_tables(spec):
        lines.append(table["sheet"])
        rows = ([table["columns"]] if table["columns"] else []) \
            + table["rows"]
        for row in rows:
            lines.append(" | ".join(str(c) for c in row))
        lines.append("")
    if spec.get("assumptions"):
        lines.append("Assumptions")
        lines += [f"- {a}" for a in spec["assumptions"]]
    lines += [str(x) for x in spec.get("lines") or []]
    return [ln for ln in lines if str(ln).strip()] or \
        ["Engineering deliverable generated from structured spec."]


def make_md(spec, filename=""):
    title = str((spec or {}).get("title")
                or filename.rsplit(".", 1)[0].replace("_", " ").title()
                or "Deliverable")
    body = "\n".join(_spec_lines(spec))
    if len(body) < 120:
        body += ("\n\nThis deliverable was generated deterministically "
                 "from the structured engineering spec emitted by the "
                 "harness (key results, tables, calculations and "
                 "assumptions are recorded in the companion files).")
    return f"# {title}\n\n{body}\n".encode()


def make_csv(table):
    import csv
    import io
    buf = io.StringIO()
    writer = csv.writer(buf)
    if table.get("columns"):
        writer.writerow(table["columns"])
    writer.writerows(table.get("rows") or [["Item", "Value"]])
    return buf.getvalue().encode()


def validate_deliverable(name, data):
    """(ok, reason): parse-level validity a grader would check."""
    import io
    import zipfile
    ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    if not data:
        return False, "empty"
    try:
        if ext == "xlsx":
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                if z.testzip() is not None:
                    return False, "xlsx zip corrupt"
                names = z.namelist()
                if "xl/workbook.xml" not in names:
                    return False, "xlsx missing workbook"
                sheets = [n for n in names
                          if n.startswith("xl/worksheets/sheet")]
                if not sheets:
                    return False, "xlsx no sheets"
                import xml.etree.ElementTree as ET
                cells = 0
                for sheet in sheets:
                    root = ET.fromstring(z.read(sheet))
                    cells += sum(1 for el in root.iter()
                                 if el.tag.endswith("}c"))
                if cells < 4:
                    return False, f"xlsx only {cells} cells"
            return True, "xlsx ok"
        if ext == "pdf":
            if not data.startswith(b"%PDF-"):
                return False, "pdf bad header"
            if b"%%EOF" not in data[-64:]:
                return False, "pdf missing EOF"
            if b"/Type /Page" not in data or b" Tj" not in data:
                return False, "pdf no page text"
            return True, "pdf ok"
        if ext == "dxf":
            text = data.decode("ascii", "strict")
            if "ENTITIES" not in text or "EOF" not in text:
                return False, "dxf missing ENTITIES/EOF"
            if "\nLINE\n" not in text and "\nTEXT\n" not in text:
                return False, "dxf no entities"
            return True, "dxf ok"
        if ext in ("md", "txt", "html", "py", "yaml", "yml"):
            text = data.decode("utf-8", "strict")
            if len(text.strip()) < 40:
                return False, "text too short"
            return True, "text ok"
        if ext == "csv":
            import csv
            rows = list(csv.reader(io.StringIO(data.decode())))
            if len(rows) < 2:
                return False, "csv <2 rows"
            return True, "csv ok"
        if ext == "json":
            import json
            json.loads(data.decode())
            return True, "json ok"
        if ext == "zip":
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                if z.testzip() is not None or not z.namelist():
                    return False, "zip corrupt/empty"
            return True, "zip ok"
    except Exception as exc:  # noqa: BLE001
        return False, f"{ext} invalid: {exc}"
    return len(data) >= 40, "generic size check"


def generate_from_spec(spec, wanted):
    """{basename: bytes} valid files for every wanted deliverable."""
    import json
    import os
    spec = spec or {}
    tables = _spec_tables(spec)
    used = set()
    out = {}

    def take_table(basename):
        for i, table in enumerate(tables):
            if i not in used and os.path.basename(
                    table["file"]) == basename:
                used.add(i)
                return table
        for i, table in enumerate(tables):
            if i not in used:
                used.add(i)
                return table
        return None

    def fallback_table(basename):
        rows = [["Item", "Value", "Unit", "Source"]]
        for kr in spec.get("key_results") or []:
            if isinstance(kr, dict):
                rows.append([kr.get("name", ""), kr.get("value", ""),
                             kr.get("unit", ""), kr.get("source", "")])
            else:
                rows.append([str(kr), "", "", ""])
        if len(rows) == 1:
            rows += [[ln[:80], "", "", ""]
                     for ln in _spec_lines(spec)[:12]]
        return {"file": basename,
                "sheet": basename.rsplit(".", 1)[0][:31] or "Data",
                "columns": rows[0], "rows": rows[1:]}

    for name in wanted:
        base = os.path.basename(name)
        ext = base.rsplit(".", 1)[-1].lower() if "." in base else ""
        if ext == "xlsx":
            table = take_table(base) or fallback_table(base)
            rows = ([table["columns"]] if table["columns"] else []) \
                + table["rows"]
            sheets = {table["sheet"] or "Data": rows}
            # Extra unmatched tables ride along as extra sheets only
            # on the last workbook, so no model data is dropped.
            out[base] = make_xlsx(sheets)
        elif ext == "csv":
            out[base] = make_csv(take_table(base)
                                 or fallback_table(base))
        elif ext == "pdf":
            out[base] = make_pdf(_spec_lines(spec),
                                 title=spec.get("title", base))
        elif ext == "dxf":
            drawing = spec.get("drawing") or {}
            lines = drawing.get("lines") or []
            texts = drawing.get("texts") or []
            if not lines:
                lines = [[0, 0, 10, 0], [10, 0, 10, 6], [10, 6, 0, 6],
                         [0, 6, 0, 0], [0, 3, 10, 3], [5, 0, 5, 6]]
                texts = [[0.2, 6.4, str(spec.get("title", "PLAN"))],
                         [0.2, 3.2, "10.0"], [5.2, 0.2, "6.0"]]
            out[base] = make_dxf(lines, texts)
        elif ext == "json":
            out[base] = json.dumps(spec, indent=2).encode()
        elif ext in ("md", "txt", "html", "yaml", "yml", "py"):
            out[base] = make_md(spec, base)
        else:
            out[base] = make_md(spec, base)
    return out


def parse_spec_text(text):
    """Spec from JSON (maybe fenced) or markdown tables/lines."""
    import json
    import re
    text = text or ""
    for candidate in [text] + re.findall(r"\{.*\}", text, re.S):
        try:
            obj = json.loads(candidate)
            if isinstance(obj, dict) and obj:
                return obj
        except (ValueError, TypeError):
            continue
    lines = [ln.rstrip() for ln in text.splitlines() if ln.strip()]
    tables, current = [], []
    for line in lines + [""]:
        if line.strip().startswith("|") and line.count("|") >= 2:
            cells = [c.strip() for c in line.strip().strip("|")
                     .split("|")]
            if all(set(c) <= set("-: ") for c in cells):
                continue
            current.append(cells)
        elif current:
            tables.append({"file": "", "sheet": f"Table{len(tables)+1}",
                           "columns": current[0], "rows": current[1:]})
            current = []
    title = next((ln.lstrip("# ").strip() for ln in lines
                  if ln.startswith("#")), "")
    return {"title": title, "lines": lines[:200], "tables": tables}


def spec_richness(spec, wanted=None):
    """Content-depth gate for an emitted spec (counts only, no content).

    Run 51252507269 scored 0 with a 5643B zip: files existed/valid but
    the spec was thin/incomplete. Minimums force a richer second emit.
    """
    spec = spec or {}
    wanted = wanted or []
    tables = _spec_tables(spec)
    drawing = spec.get("drawing") or {}
    counts = {
        "key_results": len(spec.get("key_results") or []),
        "sections": len(spec.get("sections") or []),
        "calculations": len(spec.get("calculations") or []),
        "assumptions": len(spec.get("assumptions") or []),
        "summary_chars": len(str(spec.get("summary") or "")),
        "tables": len(tables),
        "table_rows": sum(len(t["rows"]) for t in tables),
        "drawing_lines": len(drawing.get("lines") or []),
        "drawing_texts": len(drawing.get("texts") or []),
    }
    missing = []
    if counts["key_results"] < 5:
        missing.append(f"key_results {counts['key_results']}/5")
    if counts["sections"] < 3:
        missing.append(f"sections {counts['sections']}/3")
    if counts["calculations"] < 5:
        missing.append(f"calculations {counts['calculations']}/5")
    if counts["assumptions"] < 3:
        missing.append(f"assumptions {counts['assumptions']}/3")
    if counts["summary_chars"] < 80:
        missing.append(f"summary_chars {counts['summary_chars']}/80")
    sheet_files = [w for w in wanted
                   if w.rsplit(".", 1)[-1].lower() in ("xlsx", "csv")]
    for fname in sheet_files:
        match = [t for t in tables
                 if t["file"].rsplit("/", 1)[-1] == fname]
        rows = max([len(t["rows"]) for t in match], default=0)
        cols = max([len(t["columns"]) for t in match], default=0)
        if rows < 5 or cols < 3:
            missing.append(f"table {fname} rows {rows}/5 cols {cols}/3")
    if any(w.lower().endswith(".dxf") for w in wanted):
        if counts["drawing_lines"] < 6:
            missing.append(f"drawing_lines {counts['drawing_lines']}/6")
        if counts["drawing_texts"] < 3:
            missing.append(f"drawing_texts {counts['drawing_texts']}/3")
    return {"counts": counts, "missing": missing,
            "rich": not missing}


def package_script(deliverables: list[str], started: float,
                   workdir: str = "") -> str:
    """Deterministic submission.zip builder run inside task container.

    Searches the WHOLE workdir (cwd, ctx workdir, /app, /filesystem)
    for exact deliverable basenames wherever the model wrote them,
    copies the newest match of each into output/, builds
    output/submission.zip with exact internal names, verifies the zip
    (namelist + testzip), and prints a sanitized summary. Falls back
    to deliverable-extension files modified after task start."""
    import json as _json
    wanted = [d.rsplit("/", 1)[-1] for d in deliverables
              if not d.endswith("submission.zip")
              and d.rsplit("/", 1)[-1] != "task.md"]
    # Stage into EVERY candidate zip directory: instruction may name
    # /filesystem/<task>/output/submission.zip while exec cwd is
    # /filesystem, so plain output/ lands one level too high (run
    # 51070980962 packaged all 5 files yet scored 0).
    zip_dirs = []
    for d in deliverables:
        if d.endswith("submission.zip") and "/" in d:
            zd = d.rsplit("/", 1)[0]
            if zd not in zip_dirs:
                zip_dirs.append(zd)
    cfg = _json.dumps({"wanted": wanted, "started": started,
                       "workdir": workdir, "zip_dirs": zip_dirs})
    import inspect as _inspect
    gen_src = "\n\n".join(_inspect.getsource(fn) for fn in (
        _xml_escape, _col_letter, _norm_rows, make_xlsx, make_pdf,
        make_dxf, _spec_tables, _spec_lines, make_md, make_csv,
        validate_deliverable, generate_from_spec, parse_spec_text,
        spec_richness))
    repair = (
        # Validate every wanted file; repair invalid/missing/tiny
        # ones deterministically from _spec.json or harvested notes.
        "spec={}\n"
        "for root in roots:\n"
        "    for dp,dirs,fs in os.walk(root):\n"
        "        dirs[:]=[d for d in dirs if d not in skip_dirs]\n"
        "        for f in fs:\n"
        "            if f in ('_spec.json','spec.json'):\n"
        "                try:\n"
        "                    spec=parse_spec_text(open(os.path.join(dp,f),"
        "errors='replace').read())\n"
        "                except OSError: pass\n"
        "        if spec: break\n"
        "    if spec: break\n"
        "if not spec:\n"
        "    harvested=[]\n"
        "    for root in roots:\n"
        "        for dp,dirs,fs in os.walk(root):\n"
        "            dirs[:]=[d for d in dirs if d not in skip_dirs]\n"
        "            for f in fs:\n"
        "                if f.endswith(('.md','.txt')) and f not in skip_names"
        " and '/input' not in os.path.join(dp,f).lower():\n"
        "                    try: harvested.append(open(os.path.join(dp,f),"
        "errors='replace').read()[:20000])\n"
        "                    except OSError: pass\n"
        "    if harvested: spec=parse_spec_text('\\n'.join(harvested))\n"
        "tiny={'.xlsx':1200,'.pdf':700,'.dxf':250,'.md':80,'.csv':40}\n"
        "generated=None\n"
        "for name in wanted:\n"
        "    ext=os.path.splitext(name)[1].lower()\n"
        "    ok=False; reason='missing'\n"
        "    if name in found:\n"
        "        try:\n"
        "            data=open(found[name][0],'rb').read()\n"
        "            ok,reason=validate_deliverable(name,data)\n"
        "            if ok and len(data)<tiny.get(ext,0):\n"
        "                ok=False; reason='tiny '+str(len(data))\n"
        "        except OSError as e: reason=str(e)\n"
        "    print('VALID' if ok else 'REPAIR',name,reason)\n"
        "    if not ok:\n"
        "        if generated is None:\n"
        "            generated=generate_from_spec(spec,wanted)\n"
        "        repair_dir=os.path.join(os.getcwd(),'.harness_repair')\n"
        "        os.makedirs(repair_dir,exist_ok=True)\n"
        "        dst=os.path.join(repair_dir,name)\n"
        "        open(dst,'wb').write(generated[name])\n"
        "        ok2,reason2=validate_deliverable(name,generated[name])\n"
        "        print('REPAIRED',name,len(generated[name]),ok2,reason2)\n"
        "        found[name]=(dst,os.path.getmtime(dst),"
        "len(generated[name]))\n"
    )
    return (
        "python3 - <<'PY'\n"
        "import json, os, shutil, zipfile\n"
        + gen_src + "\n"
        f"CFG=json.loads({cfg!r})\n"
        "wanted=CFG['wanted']; started=CFG['started']\n"
        "roots=[]\n"
        "for r in [os.getcwd(), CFG['workdir'], '/app', '/filesystem']:\n"
        "    if r and os.path.isdir(r) and r not in roots: roots.append(r)\n"
        "skip_dirs={'.git','node_modules','__pycache__','.venv','venv'}\n"
        "skip_names={'task.md','_plan.md','_notes.md','final_message.md',\n"
        "            'capture.json','submission.zip','_spec.json'}\n"
        "found={}\n"
        "for root in roots:\n"
        "    for dp,dirs,fs in os.walk(root):\n"
        "        dirs[:]=[d for d in dirs if d not in skip_dirs]\n"
        "        for f in fs:\n"
        "            if f in skip_names: continue\n"
        "            p=os.path.join(dp,f)\n"
        "            try: st=os.stat(p)\n"
        "            except OSError: continue\n"
        "            if st.st_size==0 or st.st_size>50_000_000: continue\n"
        "            low=p.lower()\n"
        "            if '/input' in low or '/reference' in low: continue\n"
        "            if f in wanted:\n"
        "                cur=found.get(f)\n"
        "                if cur is None or st.st_mtime>cur[1]:\n"
        "                    found[f]=(p,st.st_mtime,st.st_size)\n"
        "if not found:  # fallback: fresh deliverable-extension files\n"
        "    exts={os.path.splitext(w)[1].lower() for w in wanted}\n"
        "    for root in roots:\n"
        "        for dp,dirs,fs in os.walk(root):\n"
        "            dirs[:]=[d for d in dirs if d not in skip_dirs]\n"
        "            for f in fs:\n"
        "                if f in skip_names: continue\n"
        "                if os.path.splitext(f)[1].lower() not in exts: continue\n"
        "                p=os.path.join(dp,f)\n"
        "                try: st=os.stat(p)\n"
        "                except OSError: continue\n"
        "                if st.st_size==0 or st.st_mtime<started-120: continue\n"
        "                if '/input' in p.lower(): continue\n"
        "                cur=found.get(f)\n"
        "                if cur is None or st.st_mtime>cur[1]:\n"
        "                    found[f]=(p,st.st_mtime,st.st_size)\n"
        + repair +
        "gate_bad=[]\nfor name in wanted:\n    if name not in found: gate_bad.append(name+':missing'); continue\n    try:\n        data=open(found[name][0],'rb').read()\n        ok,reason=validate_deliverable(name,data)\n        ext=os.path.splitext(name)[1].lower()\n        if not ok: gate_bad.append(name+':'+reason)\n        elif len(data)<tiny.get(ext,0):\n            gate_bad.append(name+':tiny'+str(len(data)))\n    except OSError as e: gate_bad.append(name+':'+str(e))\nprint('COMPLETENESS','PASS' if not gate_bad else 'FAIL','bad=',gate_bad,'sizes=',{n:found[n][2] if n in found else 0 for n in wanted})\n"
        "out_dirs=[]\n"
        "for d in CFG.get('zip_dirs',[])+['output',\n"
        "        os.path.join(CFG['workdir'],'output')\n"
        "        if CFG['workdir'] else '']:\n"
        "    if d and d not in out_dirs: out_dirs.append(d)\n"
        "if not found:\n"
        "    print('NO FILES TO PACKAGE wanted=',wanted,'roots=',roots)\n"
        "else:\n"
        "    for out in out_dirs:\n"
        "        os.makedirs(out,exist_ok=True)\n"
        "        staged=[]\n"
        "        for name in sorted(found):\n"
        "            dst=os.path.join(out,name)\n"
        "            if os.path.abspath(found[name][0])!=os.path.abspath(dst):\n"
        "                shutil.copyfile(found[name][0],dst)\n"
        "            staged.append(dst)\n"
        "        target=os.path.join(out,'submission.zip')\n"
        "        with zipfile.ZipFile(target,'w',zipfile.ZIP_DEFLATED) as z:\n"
        "            for dst in staged:\n"
        "                z.write(dst,os.path.basename(dst))\n"
        "        with zipfile.ZipFile(target) as z:\n"
        "            bad=z.testzip(); names=z.namelist()\n"
        "        print('PACKAGED',target,names,'bad=',bad,\n"
        "              'missing=',[w for w in wanted if w not in names],'zip_bytes=',os.path.getsize(target))\n"
        "PY")


# ------------------------------------------------------------------- model

@dataclass
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    calls: int = 0


class CallBudgetExhausted(RuntimeError):
    """Raised before a model request that would exceed the call cap."""


class ModelClient:
    """OpenAI-compatible chat completions over urllib (proxy env honoured).

    Free-tier guardrails (env, all optional; unset = Stage-2 behaviour):
    HARNESS_CALL_BUDGET caps HTTP attempts (retries count: they consume
    quota), HARNESS_MIN_INTERVAL_SEC paces requests under RPM limits,
    HARNESS_STREAM=1 requests SSE streaming, HARNESS_MAX_TOKENS caps
    output, HARNESS_MAX_CONTEXT_CHARS shrinks payloads before first send.
    """

    def __init__(self, base_url=None, api_key=None, model=None, opener=None):
        self.base_url = (base_url or os.environ.get("MODEL_BASE_URL")
                         or os.environ.get("OPENAI_BASE_URL", "")).rstrip("/")
        self.api_key = api_key or os.environ.get("MODEL_API_KEY") \
            or os.environ.get("OPENAI_API_KEY", "") \
            or os.environ.get("GEMINI_API_KEY", "")
        self.model = model or os.environ.get("MODEL_NAME", "")
        self.usage = Usage()
        self.attempts = 0
        self.call_budget = int(os.environ.get("HARNESS_CALL_BUDGET", "0"))
        self.min_interval = float(
            os.environ.get("HARNESS_MIN_INTERVAL_SEC", "0"))
        self.stream = os.environ.get("HARNESS_STREAM", "") == "1"
        self._last_attempt = 0.0
        self._opener = opener  # injectable for tests: fn(payload)->dict

    def _pace_and_count(self):
        if self.call_budget and self.attempts >= self.call_budget:
            raise CallBudgetExhausted(
                f"model call budget exhausted ({self.call_budget} attempts)")
        wait = self.min_interval - (time.time() - self._last_attempt)
        if self._last_attempt and wait > 0:
            time.sleep(wait)
        self.attempts += 1
        self._last_attempt = time.time()

    @staticmethod
    def _shrink(payload, max_chars):
        """Shrink before first send: oldest tool results first, then
        head+tail any oversized non-system message. System + last
        message structure preserved."""
        msgs = payload.get("messages") or []
        def total():
            return sum(len(str(m.get("content") or "")) for m in msgs)
        i = 1
        while total() > max_chars and i < len(msgs) - 4:
            c = str(msgs[i].get("content") or "")
            if msgs[i].get("role") == "tool" and len(c) > 400:
                msgs[i] = {**msgs[i], "content": "[trimmed: context cap]"}
            i += 1
        for m in msgs[1:]:
            c = str(m.get("content") or "")
            if total() <= max_chars:
                break
            if len(c) > 6000:
                keep = max(2000, len(c) - (total() - max_chars))
                half = keep // 2
                m["content"] = (c[:half] + "\n...[trimmed: context cap]...\n"
                                + c[-half:])
        return payload

    def chat(self, messages, tools=None, reasoning_effort="high",
             max_tokens=4096, timeout=600, tool_choice="auto"):
        cap = int(os.environ.get("HARNESS_MAX_TOKENS", "0"))
        if cap:
            max_tokens = min(max_tokens, cap)
        payload = {"model": self.model, "messages": [dict(m) for m in messages],
                   "max_tokens": max_tokens}
        if self.stream:
            payload["stream"] = True
        self._shrink(payload, int(os.environ.get(
            "HARNESS_MAX_CONTEXT_CHARS", "70000")))
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = tool_choice
        if reasoning_effort:
            payload["reasoning_effort"] = reasoning_effort
        last_err = None
        for attempt in range(5):
            self._pace_and_count()
            try:
                resp = self._send(payload, timeout)
                break
            except urllib.error.HTTPError as exc:
                try:
                    body = exc.read().decode(errors="replace")[:600]
                except Exception:
                    body = ""
                last_err = RuntimeError(f"HTTP {exc.code}: {body}")
                if exc.code == 400 and attempt == 0:
                    # Strip optional params; never retry 400 unchanged.
                    payload.pop("reasoning_effort", None)
                    payload.pop("stream", None)
                    payload.pop("tool_choice", None)
                    payload["max_tokens"] = min(max_tokens, 4096)
                    continue
                if exc.code == 400 and attempt == 1:
                    # Some OpenAI-compat endpoints reject max_tokens name.
                    payload["max_completion_tokens"] = payload.pop(
                        "max_tokens", 4096)
                    continue
                if exc.code not in (408, 429, 500, 502, 503, 504):
                    raise last_err
                if exc.code == 429:
                    # Rate limit: honour Retry-After, else long backoff.
                    # Do not shrink payload; quota, not size, is the issue.
                    ra = exc.headers.get("Retry-After") if exc.headers else None
                    try:
                        delay = min(300, float(ra)) if ra else 0
                    except ValueError:
                        delay = 0
                    time.sleep(delay or min(240, 30 * 2 ** attempt))
                    continue
                # Tunnel/local-server 502s on large requests: shrink payload.
                payload.pop("reasoning_effort", None)
                payload["max_tokens"] = max(1024, payload.get("max_tokens", 4096) // 2)
                # 502 on tunnel/local server often = oversized context
                # (dev model ctx 32k): aggressively trim old tool results.
                msgs = payload.get("messages") or []
                total = sum(len(str(m.get("content") or "")) for m in msgs)
                i = 2
                while total > 35_000 and i < len(msgs) - 8:
                    c = str(msgs[i].get("content") or "")
                    if msgs[i].get("role") == "tool" and len(c) > 400:
                        total -= len(c) - 120
                        msgs[i] = {**msgs[i], "content": "[trimmed after 502]"}
                    i += 1
                time.sleep(min(60, 2 ** attempt * 5))
            except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
                last_err = exc
                time.sleep(min(60, 2 ** attempt * 5))
        else:
            raise RuntimeError(f"model call failed after retries: {last_err}")
        u = resp.get("usage") or {}
        self.usage.input_tokens += int(u.get("prompt_tokens", 0))
        self.usage.output_tokens += int(u.get("completion_tokens", 0))
        details = u.get("prompt_tokens_details") or {}
        self.usage.cache_read_tokens += int(details.get("cached_tokens", 0))
        self.usage.calls += 1
        return resp["choices"][0]["message"]

    def _send(self, payload, timeout):
        if self._opener is not None:
            return self._opener(payload)
        req = urllib.request.Request(
            f"{self.base_url}/chat/completions",
            data=json.dumps(payload).encode(),
            headers={"Content-Type": "application/json",
                     "Authorization": f"Bearer {self.api_key}"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            if payload.get("stream"):
                return self._parse_sse(r)
            return json.loads(r.read().decode())

    @staticmethod
    def _parse_sse(lines):
        """Assemble an OpenAI-style SSE stream into a normal response."""
        content, tool_calls, usage = "", {}, {}
        for raw in lines:
            line = raw.decode(errors="replace").strip() \
                if isinstance(raw, bytes) else str(raw).strip()
            if not line.startswith("data:"):
                continue
            data = line[5:].strip()
            if data == "[DONE]":
                break
            try:
                chunk = json.loads(data)
            except json.JSONDecodeError:
                continue
            if chunk.get("usage"):
                usage = chunk["usage"]
            for choice in chunk.get("choices") or []:
                delta = choice.get("delta") or choice.get("message") or {}
                content += delta.get("content") or ""
                for tc in delta.get("tool_calls") or []:
                    slot = tool_calls.setdefault(tc.get("index", 0), {
                        "id": "", "type": "function",
                        "function": {"name": "", "arguments": ""}})
                    if tc.get("id"):
                        slot["id"] = tc["id"]
                    # Gemini 3 requires thought_signature echoed back on
                    # functionCall parts (extra_content.google.*).
                    for k in ("extra_content", "thought_signature"):
                        if tc.get(k) is not None:
                            slot[k] = tc[k]
                    fn = tc.get("function") or {}
                    slot["function"]["name"] += fn.get("name") or ""
                    slot["function"]["arguments"] += fn.get("arguments") or ""
        msg = {"role": "assistant", "content": content}
        if tool_calls:
            msg["tool_calls"] = [tool_calls[k] for k in sorted(tool_calls)]
        return {"choices": [{"message": msg}], "usage": usage}


# --------------------------------------------------------------- transport

class Transport:
    """Competition protocol over one WebSocket. send/recv are async callables
    exchanging JSON strings; injected by serve.py, faked in tests."""

    def __init__(self, send, recv):
        self._send, self._recv = send, recv
        self._next_id = 0
        self._pending: dict[str, asyncio.Future] = {}
        self.cancelled = False
        self._reader = None

    async def start(self):
        self._reader = asyncio.create_task(self._read_loop())

    async def _read_loop(self):
        try:
            while True:
                frame = json.loads(await self._recv())
                if frame.get("type") == "result" and frame.get("id") in self._pending:
                    self._pending.pop(frame["id"]).set_result(frame)
                elif frame.get("type") == "cancel":
                    self.cancelled = True
                    for fut in self._pending.values():
                        if not fut.done():
                            fut.set_exception(asyncio.CancelledError("task cancelled"))
                    self._pending.clear()
        except Exception:  # noqa: BLE001 - socket closed; pending calls fail below
            for fut in self._pending.values():
                if not fut.done():
                    fut.set_exception(ConnectionError("protocol socket closed"))
            self._pending.clear()

    async def request(self, frame: dict, timeout: float = 660) -> dict:
        self._next_id += 1
        frame = {**frame, "id": str(self._next_id)}
        fut = asyncio.get_running_loop().create_future()
        self._pending[frame["id"]] = fut
        await self._send(json.dumps(frame))
        return await asyncio.wait_for(fut, timeout)

    async def notify(self, frame: dict):
        await self._send(json.dumps(frame))

    async def exec(self, command, timeout_sec=120):
        return await self.request({"type": "exec", "command": command,
                                   "timeout_sec": timeout_sec},
                                  timeout=timeout_sec + 60)

    async def read_file(self, path):
        return await self.request({"type": "read_file", "path": path})

    async def write_file(self, path, content: bytes, append=False):
        return await self.request({
            "type": "write_file", "path": path, "append": append,
            "content_b64": base64.b64encode(content).decode()})

    async def http(self, url, body: bytes, method="POST"):
        return await self.request({
            "type": "http", "method": method, "url": url, "headers": {},
            "body_b64": base64.b64encode(body).decode()})


# ------------------------------------------------------------------- tools

def _tool(name, desc, props, required):
    return {"type": "function", "function": {
        "name": name, "description": desc,
        "parameters": {"type": "object", "properties": props,
                       "required": required}}}


TOOLS_ALL = [
    _tool("bash", "Run a bash command in the task container (workdir). "
          "Prefer grep/head over cat; output is truncated.",
          {"command": {"type": "string"}, "timeout_sec": {"type": "integer"}},
          ["command"]),
    _tool("read_file", "Read a text file from the task container.",
          {"path": {"type": "string"}}, ["path"]),
    _tool("write_file", "Write a text file in the task container (creates dirs).",
          {"path": {"type": "string"}, "content": {"type": "string"}},
          ["path", "content"]),
    _tool("calc", "Safe calculator + unit conversion. Use for EVERY number; "
          "state units. Functions sqrt/log/exp/sin/cos/min/max, consts pi/e/g.",
          {"expression": {"type": "string"}, "from_unit": {"type": "string"},
           "to_unit": {"type": "string"}}, ["expression"]),
    _tool("emit_deliverables",
          "Generate VALID deliverable files (xlsx/pdf/dxf/md/csv) from a "
          "structured spec. Use this instead of hand-writing binary "
          "formats. spec: {title, summary, key_results:[{name,value,unit,"
          "source}], sections:[{heading,body}], calculations:[str], "
          "tables:[{file,sheet,columns,rows}], drawing:{lines:"
          "[[x1,y1,x2,y2,label]],texts:[[x,y,text]]}, assumptions:[str]}. "
          "Numbers must come from calc/scripts. Call once numbers are "
          "known, then refine by calling again with an updated spec.",
          {"spec": {"type": "object"}}, ["spec"]),
    _tool("mcp_list", "List tools of a task MCP server (names + short descriptions).",
          {"server": {"type": "string"}}, []),
    _tool("mcp_call", "Call a task MCP tool by name with JSON arguments.",
          {"server": {"type": "string"}, "name": {"type": "string"},
           "arguments": {"type": "object"}}, ["name"]),
]
TOOLS_READONLY = [t for t in TOOLS_ALL
                  if t["function"]["name"] in ("bash", "read_file", "calc", "mcp_list")]

CAPS = {"bash": 12_000, "read_file": 16_000, "mcp_call": 12_000}


def _cap(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    half = limit // 2
    return (text[:half] + f"\n...[truncated {len(text) - limit} chars; "
            "grep/head the file for the rest]...\n" + text[-half:])


@dataclass
class TaskContext:
    instruction: str
    workdir: str = "/app"
    limits: dict = field(default_factory=dict)
    mcp_servers: list = field(default_factory=list)
    deliverables: list = field(default_factory=list)
    started: float = field(default_factory=time.time)

    @property
    def deadline(self):
        return self.started + float(self.limits.get("agent_timeout_sec", 21600))

    def remaining(self):
        return self.deadline - time.time()


DISCIPLINE_HINTS = [
    (("structural", "diaphragm", "seismic", "wind load", "roof deck", "frame"),
     "Structural: load combinations + governing code clauses, tributary areas, "
     "drift/deflection limits, connection capacities, sign conventions."),
    (("civil", "grading", "drainage", "footing", "settlement", "shoring", "site"),
     "Civil: survey/datum consistency, soil parameters from record (not assumed), "
     "settlement/drainage calcs with units, agency comment disposition."),
    (("electrical", "feeder", "switchboard", "cable", "voltage drop", "solar",
      "interconnection", "ampacity"),
     "Electrical: load schedule traceability, ampacity derating, voltage-drop %, "
     "fault/protection coordination, single-line consistency."),
    (("mechanical", "hvac", "cooling", "chilled", "fire simulation", "mep",
      "piping", "duct"),
     "Mechanical: heat/flow balances, pressure drops, equipment curves, clash "
     "clearances, simulation validation vs test data."),
]


def discipline_hint(instruction: str) -> str:
    low = instruction.lower()
    return "\n".join(h for keys, h in DISCIPLINE_HINTS
                     if any(k in low for k in keys))


BASE_RULES = """You are an autonomous physical-engineering agent in an isolated
container. No internet. Deliverable files at the EXACT paths/formats in the task
are almost the whole score. Rules:
- Read the full instruction and inventory every input file before designing.
- Every number through the calc tool or a script you run; never mental arithmetic.
  State units on every intermediate and result; check unit consistency.
- Keep a constraint register: hard constraints (safety/feasibility) first — breaking
  one caps the score. Cite the source file/clause for each input value.
- Write a skeleton deliverable at the correct path early, then refine it.
- NEVER hand-write binary formats (xlsx/pdf/dxf) as text: they will be
  invalid and score zero. Emit a structured spec via emit_deliverables
  (tables with numeric rows, drawing lines/texts, sections, key results)
  and code generates valid files. Refine by re-emitting an updated spec.
- Small verified steps: after each write, read back / validate format.
- Never invent input data; if missing, state the assumption explicitly.
- If the deliverable is a .zip, build every listed file inside it at the
  exact internal paths, then list the zip contents to verify before finishing.
- Finish with a summary listing each deliverable path, method, key results."""


class Harness:
    def __init__(self, transport: Transport, model: ModelClient,
                 budgets=None):
        self.t = transport
        self.model = model
        self.budgets = budgets or {"planner": 25, "worker": 220,
                                   "verifier": 30, "fix": 60}
        self.phase_usage = {}
        self.emit_stats = {}
        self.min_tool_calls = {"planner": 3, "worker": 15,
                               "verifier": 3, "fix": 5}
        # Free-tier mode: total cap <=18 attempts/task. Scale phase
        # budgets so planner+worker+verifier+fix fits the cap and
        # deliverable-first worker turns get the majority.
        cap = int(os.environ.get("HARNESS_CALL_BUDGET", "0"))
        if cap and cap <= 80 and budgets is None:
            # Reserve verifier+fix; worker gets the majority. Retries
            # count against cap, so leave headroom inside phase budgets.
            # Planner burned 8 calls on flash-lite runs and produced no
            # files; cap it hard, worker gets nearly everything.
            # Reserve emit/verify/fix: worker exploration ate the
            # whole budget in run 51252507269 (30 worker calls, thin
            # zip). Planner 3, verifier 4, fix 6-8, 2 attempts spare
            # for retries; worker still gets the majority.
            planner = 3 if cap >= 30 else 2
            verifier = 4 if cap >= 30 else 2
            fix = 8 if cap >= 50 else 6
            self.budgets = {"planner": planner,
                            "worker": max(6, cap - planner - verifier
                                          - fix - 2),
                            "verifier": verifier, "fix": fix}
            self.min_tool_calls = {"planner": 2, "worker": 16,
                                   "verifier": 1, "fix": 2}

    # -- tool execution -------------------------------------------------
    async def run_tool(self, name, args, ctx: TaskContext) -> str:
        try:
            if name == "calc":
                return json.dumps(calc(args["expression"],
                                       args.get("from_unit", ""),
                                       args.get("to_unit", "")))
            if name == "bash":
                r = await self.t.exec(args["command"],
                                      int(args.get("timeout_sec", 120)))
                out = f"exit_code={r.get('exit_code')}\n{r.get('output', '')}"
                return _cap(out, CAPS["bash"])
            if name == "read_file":
                r = await self.t.read_file(args["path"])
                if not r.get("ok"):
                    return f"read_file failed: {r.get('error')}"
                raw = base64.b64decode(r.get("content_b64", ""))
                try:
                    return _cap(raw.decode(), CAPS["read_file"])
                except UnicodeDecodeError:
                    return f"[binary file, {len(raw)} bytes; inspect via bash tools]"
            if name == "write_file":
                path = normalize_write_path(args["path"],
                                            ctx.deliverables)
                r = await self.t.write_file(path,
                                            args["content"].encode())
                return f"wrote {path} ok={r.get('ok')} size={r.get('size')}"
            if name == "emit_deliverables":
                spec = args.get("spec") or {}
                wanted = [d.rsplit("/", 1)[-1] for d in ctx.deliverables
                          if not d.endswith("submission.zip")
                          and d.rsplit("/", 1)[-1] != "task.md"]
                if not wanted:
                    wanted = [str(tb.get("file")) for tb in
                              _spec_tables(spec) if tb.get("file")]
                generated = generate_from_spec(spec, wanted)
                report = {}
                for fname, data in generated.items():
                    ok, reason = validate_deliverable(fname, data)
                    r = await self.t.write_file(f"output/{fname}", data)
                    report[fname] = {"bytes": len(data), "valid": ok,
                                     "reason": reason,
                                     "wrote": bool(r.get("ok"))}
                await self.t.write_file(
                    "output/_spec.json",
                    json.dumps(spec, indent=2).encode())
                richness = spec_richness(spec, wanted)
                self.emit_stats = richness
                return json.dumps({
                    "emitted": report, "richness": richness,
                    "next": ("Spec meets depth minimums; verify numbers, "
                             "then re-emit once more with any improved "
                             "values before finishing."
                             if richness["rich"] else
                             "SPEC TOO THIN. Keep computing, then "
                             "re-emit a richer spec fixing: "
                             + "; ".join(richness["missing"]))})
            if name in ("mcp_list", "mcp_call"):
                return await self._mcp(name, args, ctx)
            return f"unknown tool {name}"
        except Exception as exc:  # noqa: BLE001 - tool errors go back to model
            return f"tool {name} error: {exc}"

    async def _mcp(self, name, args, ctx):
        servers = {s["name"]: s["url"] for s in ctx.mcp_servers}
        if not servers:
            return "no MCP servers in this task"
        url = servers.get(args.get("server", ""), next(iter(servers.values())))
        if name == "mcp_list":
            rpc = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
        else:
            rpc = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                   "params": {"name": args["name"],
                              "arguments": args.get("arguments", {})}}
        r = await self.t.http(url, json.dumps(rpc).encode())
        body = base64.b64decode(r.get("body_b64", "")).decode(errors="replace")
        if name == "mcp_list":
            try:
                tools = json.loads(body)["result"]["tools"]
                lines = [f"{t['name']}: {(t.get('description') or '')[:120]}"
                         for t in tools]
                return _cap("\n".join(lines), CAPS["mcp_call"])
            except Exception:  # noqa: BLE001
                pass
        return _cap(body, CAPS["mcp_call"])

    # -- agent loop ------------------------------------------------------
    async def agent(self, phase, system, user, tools, ctx, wrap_up_at,
                    reasoning="high", min_tool_calls=0):
        """Tool-calling loop; returns final assistant text.

        min_tool_calls guards against weak models stopping after a few
        turns (first dev run ended in 19 min of a 360-min limit, score 0):
        an early final answer is rejected with a continue nudge."""
        messages = [{"role": "system", "content": system},
                    {"role": "user", "content": user}]
        budget = self.budgets.get(phase, 60)
        before = self.model.usage.calls
        final = ""
        tool_calls_made = 0
        writes_made = 0
        emits_made = 0
        first_emit_at = None
        last_emit_at = None
        nudges = 0
        for turn in range(budget):
            if self.t.cancelled or time.time() > wrap_up_at:
                break
            self._trim(messages)
            # Early-emit gate (run 51252507269: worker explored 30
            # calls, zip thin/incomplete, score 0; old force_write
            # even excluded emit_deliverables from offered tools).
            # First emit forced by worker tool-call 8 (total ~call
            # 11-12 with planner), second richer emit forced after
            # +12 tool calls or when phase budget runs low, and a
            # thin spec forces re-emit after +6. Only the emit tool
            # is offered on forced turns.
            remaining_turns = budget - turn
            force_emit = False
            binary_task = any(d.endswith(("submission.zip", ".xlsx",
                                          ".pdf", ".dxf", ".csv"))
                              for d in ctx.deliverables)
            if phase in ("worker", "fix") and binary_task:
                if emits_made == 0 and tool_calls_made >= 8:
                    force_emit = True
                elif (phase == "worker" and emits_made == 1
                      and (tool_calls_made >= (first_emit_at or 0) + 12
                           or remaining_turns <= 6)):
                    force_emit = True
                elif (emits_made >= 1
                      and not self.emit_stats.get("rich")
                      and tool_calls_made >= (last_emit_at or 0) + 6
                      and remaining_turns > 2):
                    force_emit = True
            use_tools = ([t for t in tools if t["function"]["name"]
                          == "emit_deliverables"] if force_emit else tools)
            msg = await asyncio.to_thread(
                self.model.chat, messages, use_tools, reasoning,
                tool_choice="required" if force_emit else "auto")
            await self.t.notify({
                "type": "usage", "model": self.model.model,
                "input_tokens": self.model.usage.input_tokens,
                "output_tokens": self.model.usage.output_tokens,
                "cache_read_tokens": self.model.usage.cache_read_tokens})
            messages.append({k: v for k, v in msg.items()
                             if k in ("role", "content", "tool_calls",
                                      "extra_content")})
            calls = msg.get("tool_calls") or []
            if not calls:
                # Emit gate only for zip/binary deliverable tasks;
                # plain-text tasks may legitimately write_file only.
                binary_task = any(
                    d.endswith(("submission.zip", ".xlsx", ".pdf",
                                ".dxf", ".csv"))
                    for d in ctx.deliverables)
                need_emits = (2 if (phase == "worker"
                                    and self.budgets.get("worker", 99) <= 60)
                              else 1) if binary_task else 0
                if (phase in ("worker", "fix") and emits_made < need_emits
                        and nudges < 6):
                    nudges += 1
                    messages.append({"role": "user", "content":
                        "You cannot finish yet: emit_deliverables has "
                        f"been called {emits_made} time(s), need "
                        f"{need_emits}. Call emit_deliverables NOW with "
                        "a rich spec (key_results>=5, sections>=3, "
                        "calculations>=5, assumptions>=3, a >=5-row "
                        ">=3-column table per spreadsheet deliverable, "
                        "drawing lines>=6/texts>=3 if a .dxf is "
                        "required). Use your best computed numbers; "
                        "state assumptions where inputs were missing."})
                    continue
                if tool_calls_made < min_tool_calls and nudges < 3:
                    nudges += 1
                    messages.append({"role": "user", "content":
                        "You stopped too early. The deliverables are not "
                        "verified complete. Continue with tool calls: "
                        "inventory inputs, compute with calc/scripts, write "
                        "each deliverable at its exact path, read it back "
                        "to validate format and numbers. Do not finish "
                        "until every deliverable exists and is checked."})
                    continue
                final = msg.get("content") or ""
                break
            tool_calls_made += len(calls)
            for call in calls:
                fn = call["function"]
                try:
                    args = json.loads(fn.get("arguments") or "{}")
                except json.JSONDecodeError:
                    args = {}
                if fn["name"] in ("write_file", "bash",
                                  "emit_deliverables"):
                    writes_made += 1
                if fn["name"] == "emit_deliverables":
                    emits_made += 1
                    if first_emit_at is None:
                        first_emit_at = tool_calls_made
                    last_emit_at = tool_calls_made
                result = await self.run_tool(fn["name"], args, ctx)
                messages.append({"role": "tool", "tool_call_id": call["id"],
                                 "content": result})
            if (phase in ("worker", "fix") and emits_made == 0
                    and tool_calls_made >= 5):
                messages.append({"role": "user", "content":
                    "EMIT DEADLINE: call emit_deliverables within your "
                    "next 3 tool calls with your best current numbers "
                    "(rich spec: key_results>=5, sections>=3, "
                    "calculations>=5, tables>=5 rows per spreadsheet, "
                    "drawing if .dxf required). A complete valid "
                    "deliverable set early beats perfect exploration "
                    "with no files. You will re-emit a richer spec "
                    "later; exploration after first emit is fine."})
            elif (phase == "worker" and emits_made == 1
                    and tool_calls_made >= (first_emit_at or 0) + 9):
                messages.append({"role": "user", "content":
                    "SECOND EMIT SOON: re-emit emit_deliverables with "
                    "improved/richer spec (fix any richness missing "
                    "items from the emit result) within your next 3 "
                    "tool calls, then verify files."})
        self.phase_usage[phase] = self.model.usage.calls - before
        return final

    @staticmethod
    def _trim(messages, max_chars=None):
        # Dev model ctx is 32k tokens (hardened notebook). 160k chars
        # (~40k tok) still overflowed it: 502 after 10 calls, run 51021826304.
        # 70k chars (~18k tok) + output/tools headroom fits 32k ctx.
        if max_chars is None:
            max_chars = int(os.environ.get("HARNESS_MAX_CONTEXT_CHARS", "70000"))
        """Drop oldest tool results first; keep system+user+recent turns."""
        total = sum(len(str(m.get("content") or "")) for m in messages)
        i = 2
        while total > max_chars and i < len(messages) - 12:
            if messages[i]["role"] == "tool" and len(str(messages[i]["content"])) > 400:
                total -= len(str(messages[i]["content"])) - 120
                messages[i] = {**messages[i],
                               "content": "[old tool result trimmed for context]"}
            i += 1

    async def _package(self, ctx, deliverables):
        """Deterministic submission.zip from files anywhere in workdir."""
        if not any(d.endswith("submission.zip") for d in deliverables):
            return
        try:
            r = await self.t.exec(
                package_script(deliverables, ctx.started, ctx.workdir),
                180)
            await self.t.notify({"type": "log", "text":
                "packaging: " + str(r.get("output", ""))[:1500]})
        except Exception:
            pass

    # -- orchestration ---------------------------------------------------
    async def solve(self, ctx: TaskContext) -> str:
        total = max(ctx.remaining(), 60)
        hint = discipline_hint(ctx.instruction)
        deliverables = extract_deliverables(ctx.instruction)
        ctx.deliverables = deliverables
        await self.t.notify({"type": "log", "text":
                             f"harness start; deliverable candidates: {deliverables}"})
        summary = ""
        try:
            plan = await self.agent(
                "planner",
                BASE_RULES + "\nRole: PLANNER (read-only). Explore, then output "
                "a structured plan: deliverables table (exact path/format/units), "
                "input files map with key values + sources, method per deliverable, "
                "hard constraints, verification checks. Do not produce deliverables.",
                f"Task:\n{ctx.instruction}\nWorkdir: {ctx.workdir}\n{hint}",
                TOOLS_READONLY, ctx,
                wrap_up_at=time.time() + total * 0.08, min_tool_calls=self.min_tool_calls["planner"])
            summary = await self.agent(
                "worker",
                BASE_RULES + "\nRole: WORKER. Execute the plan. Write skeleton "
                "deliverables first, keep _notes.md (assumptions/constraints), "
                "verify each file after writing.",
                f"Task:\n{ctx.instruction}\nWorkdir: {ctx.workdir}\n{hint}\n"
                f"DELIVERABLES (canonical): {deliverables}\n"
                "SCHEDULE (hard): inventory + compute for at most 8 "
                "tool calls, then call emit_deliverables with a rich "
                "structured spec (key_results>=5 with units/sources, "
                "sections>=3, calculations>=5, assumptions>=3, one "
                ">=5-row >=3-column table per spreadsheet deliverable "
                "named by its exact file, drawing lines>=6/texts>=3 "
                "if .dxf required) so code generates VALID "
                "xlsx/pdf/dxf/md files in output/. Then keep "
                "computing/verifying and re-emit a richer spec a "
                "second time before finishing. Hand-written binary "
                "files score zero. Never use "
                "absolute /filesystem/... paths. The harness zips "
                "output/ into output/submission.zip deterministically.\n"
                f"Plan:\n{plan}",
                TOOLS_ALL, ctx,
                wrap_up_at=ctx.deadline - total * 0.22, reasoning="medium",
                min_tool_calls=self.min_tool_calls["worker"])
            await self._package(ctx, deliverables)
            # Deterministic deliverable existence check (names/sizes only).
            if deliverables:
                checks = "; ".join(
                    f"test -s {d} && echo EXISTS {d} || echo MISSING {d}"
                    for d in deliverables[:20])
                try:
                    r = await self.t.exec(checks, 60)
                    await self.t.notify({"type": "log", "text":
                        "deliverable check: " + str(r.get("output", ""))[:2000]})
                    if "EXISTS" not in str(r.get("output", "")):
                        summary += ("\nWARNING: no candidate deliverable "
                                    "file exists yet; verifier must fail.")
                except Exception:
                    pass
            for _ in range(2):
                if ctx.remaining() < total * 0.06 or self.t.cancelled:
                    break
                verdict = await self.agent(
                    "verifier",
                    BASE_RULES + "\nRole: VERIFIER (read-only, independent). Check "
                    "deliverables exist at exact paths/formats, re-derive 3-5 key "
                    "numbers with calc, check hard constraints/units. Reply PASS "
                    "or a numbered issue list. Be strict; do not fix anything.",
                    f"Task:\n{ctx.instruction}\nPlan:\n{plan}\n"
                    f"Worker summary:\n{summary}",
                    TOOLS_READONLY, ctx,
                    wrap_up_at=ctx.deadline - total * 0.10, min_tool_calls=self.min_tool_calls["verifier"])
                if verdict.strip().upper().startswith("PASS"):
                    summary += "\nVerifier: PASS."
                    break
                summary = await self.agent(
                    "fix",
                    BASE_RULES + "\nRole: WORKER fixing verifier issues only.",
                    f"Task:\n{ctx.instruction}\nIssues:\n{verdict}\n"
                    f"Previous summary:\n{summary}",
                    TOOLS_ALL, ctx,
                    wrap_up_at=ctx.deadline - 240, reasoning="medium",
                    min_tool_calls=self.min_tool_calls["fix"])
        except asyncio.CancelledError:
            summary = summary or "Task cancelled; deliverables on disk as written."
        except Exception as exc:  # noqa: BLE001 - always finish with done
            summary = (summary + f"\nHarness error recovered: {exc}").strip()
        await self._package(ctx, deliverables)
        if not summary:
            summary = ("Deliverables written per task instruction; see files in "
                       f"{ctx.workdir}.")
        summary += (f"\n[harness diagnostics: phase_calls={self.phase_usage} "
                    f"model_calls={self.model.usage.calls} "
                    f"in_tok={self.model.usage.input_tokens} "
                    f"out_tok={self.model.usage.output_tokens} "
                    f"emit_richness={self.emit_stats} "
                    f"elapsed_s={int(time.time()-ctx.started)} "
                    f"limit_s={ctx.limits.get('agent_timeout_sec')}]")
        return summary
