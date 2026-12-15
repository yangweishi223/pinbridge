from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pinbridge.models import (
    Eprj3Project,
    PcbInfo,
    PcbPadNet,
    SchComponent,
    SchPinConnection,
    SymbolPinDef,
)

NET_FLAG_HINTS = (
    "GND",
    "AGND",
    "DGND",
    "PGND",
    "GNDA",
    "3V3",
    "+3V3",
    "3.3V",
    "+3.3V",
    "VCC",
    "VDD",
    "VDDA",
    "VREF",
    "5V",
    "+5V",
    "VBUS",
    "VBAT",
    "12V",
    "+12V",
    "24V",
    "+24V",
    "VMOTOR",
)


@dataclass
class Eprj3Record:
    line_no: int
    shell: dict[str, Any]
    body: dict[str, Any]
    raw_line: str

    @property
    def rec_type(self) -> str:
        return str(self.shell.get("type", ""))

    @property
    def rec_id(self) -> str:
        return str(self.shell.get("id", ""))


def parse_record_stream(path: str | Path) -> list[Eprj3Record]:
    """Parse an .esch2 / .epcb2 / .epan2 line-oriented record file."""
    records: list[Eprj3Record] = []
    text = Path(path).read_text(encoding="utf-8", errors="replace")
    for line_no, raw in enumerate(text.splitlines(), 1):
        s = raw.strip()
        if not s:
            continue
        if s.endswith("|"):
            s = s[:-1]
        if "||" not in s:
            continue
        shell_s, body_s = s.split("||", 1)
        shell = json.loads(shell_s)
        body = json.loads(body_s) if body_s.strip() else {}
        records.append(Eprj3Record(line_no=line_no, shell=shell, body=body, raw_line=raw))
    return records


def split_documents(records: list[Eprj3Record]) -> list[tuple[dict[str, Any], list[Eprj3Record]]]:
    docs: list[tuple[dict[str, Any], list[Eprj3Record]]] = []
    cur_head: dict[str, Any] | None = None
    cur_recs: list[Eprj3Record] = []
    for rec in records:
        if rec.rec_type == "DOCHEAD":
            if cur_head is not None:
                docs.append((cur_head, cur_recs))
            cur_head = rec.body
            cur_recs = [rec]
        elif cur_head is not None:
            cur_recs.append(rec)
    if cur_head is not None:
        docs.append((cur_head, cur_recs))
    return docs


def _transform_point(
    px: float, py: float, cx: float, cy: float, rotation: float, is_mirror: bool
) -> tuple[float, float]:
    # In .esch2 file convention: file_rotation = (360 - api_angle) % 360.
    x = -px if is_mirror else px
    y = py
    rad = math.radians((360.0 - rotation) % 360.0)
    cos_a = round(math.cos(rad), 10)
    sin_a = round(math.sin(rad), 10)
    rx = x * cos_a - y * sin_a
    ry = x * sin_a + y * cos_a
    return (round(cx + rx, 3), round(cy + ry, 3))


def _pin_candidate_points(
    pin: SymbolPinDef, cx: float, cy: float, comp_rot: float, is_mirror: bool
) -> list[tuple[float, float]]:
    # Pin anchor in symbol space is (pin.x, pin.y); tip lies along (pin.rotation + 180) % 360 by length.
    p0 = _transform_point(pin.x, pin.y, cx, cy, comp_rot, is_mirror)
    pts = [p0]
    if pin.length:
        ang = math.radians((pin.rotation + 180.0) % 360.0)
        tx = pin.x + pin.length * round(math.cos(ang), 10)
        ty = pin.y + pin.length * round(math.sin(ang), 10)
        pts.append(_transform_point(tx, ty, cx, cy, comp_rot, is_mirror))
    return pts


def _point_on_segment(
    px: float, py: float, x1: float, y1: float, x2: float, y2: float, tol: float = 0.6
) -> bool:
    if abs(x1 - x2) <= tol:
        return abs(px - x1) <= tol and min(y1, y2) - tol <= py <= max(y1, y2) + tol
    if abs(y1 - y2) <= tol:
        return abs(py - y1) <= tol and min(x1, x2) - tol <= px <= max(x1, x2) + tol
    # General fallback for diagonal segments
    dx, dy = x2 - x1, y2 - y1
    length_sq = dx * dx + dy * dy
    if length_sq == 0:
        return math.hypot(px - x1, py - y1) <= tol
    t = max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / length_sq))
    proj_x, proj_y = x1 + t * dx, y1 + t * dy
    return math.hypot(px - proj_x, py - proj_y) <= tol


def _segments_touch(
    a: tuple[float, float, float, float], b: tuple[float, float, float, float], tol: float = 0.6
) -> bool:
    ax1, ay1, ax2, ay2 = a
    bx1, by1, bx2, by2 = b
    return (
        _point_on_segment(ax1, ay1, bx1, by1, bx2, by2, tol)
        or _point_on_segment(ax2, ay2, bx1, by1, bx2, by2, tol)
        or _point_on_segment(bx1, by1, ax1, ay1, ax2, ay2, tol)
        or _point_on_segment(bx2, by2, ax1, ay1, ax2, ay2, tol)
    )


class _UnionFind:
    def __init__(self) -> None:
        self.parent: dict[str, str] = {}

    def find(self, x: str) -> str:
        self.parent.setdefault(x, x)
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def union(self, a: str, b: str) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.parent[rb] = ra


def _parse_esch2_file(path: Path) -> tuple[list[SchComponent], set[str]]:
    records = parse_record_stream(path)
    docs = split_documents(records)

    symbols: dict[str, list[SymbolPinDef]] = {}
    for head, recs in docs:
        if head.get("docType") != "SYMBOL":
            continue
        sym_uuid = str(head.get("uuid", ""))
        pin_attrs: dict[str, dict[str, str]] = {}
        pin_recs: list[Eprj3Record] = []
        for r in recs:
            if r.rec_type == "PIN":
                pin_recs.append(r)
            elif r.rec_type == "ATTR":
                pid = str(r.body.get("parentId", ""))
                k = str(r.body.get("key", ""))
                v = str(r.body.get("value", ""))
                pin_attrs.setdefault(pid, {})[k] = v
        defs: list[SymbolPinDef] = []
        for pr in pin_recs:
            amap = pin_attrs.get(pr.rec_id, {})
            name = amap.get("Pin Name") or amap.get("NAME") or amap.get("Name") or ""
            number = amap.get("Pin Number") or amap.get("NUMBER") or amap.get("Number") or ""
            ptype = amap.get("Pin Type") or amap.get("PIN_TYPE") or "UNSPECIFIED"
            defs.append(
                SymbolPinDef(
                    pin_id=pr.rec_id,
                    name=name.strip(),
                    number=number.strip(),
                    pin_type=ptype.strip(),
                    x=float(pr.body.get("x", 0.0)),
                    y=float(pr.body.get("y", 0.0)),
                    length=float(pr.body.get("length", 0.0)),
                    rotation=float(pr.body.get("rotation", 0.0)),
                    part_id=str(pr.body.get("partId", "")),
                )
            )
        symbols[sym_uuid] = defs

    page_components: list[SchComponent] = []
    discovered_nets: set[str] = set()

    for head, recs in docs:
        if head.get("docType") != "SCH_PAGE":
            continue

        attrs_by_parent: dict[str, dict[str, Eprj3Record]] = {}
        comp_recs: list[Eprj3Record] = []
        wire_recs: list[Eprj3Record] = []
        line_recs: list[Eprj3Record] = []

        for r in recs:
            if r.rec_type == "COMPONENT":
                comp_recs.append(r)
            elif r.rec_type == "WIRE":
                wire_recs.append(r)
            elif r.rec_type == "LINE":
                line_recs.append(r)
            elif r.rec_type == "ATTR":
                pid = str(r.body.get("parentId", ""))
                key = str(r.body.get("key", ""))
                attrs_by_parent.setdefault(pid, {})[key] = r

        # Build wire geometry and wire connectivity via Union-Find
        uf = _UnionFind()
        wire_segments: dict[str, list[tuple[float, float, float, float]]] = {
            w.rec_id: [] for w in wire_recs
        }
        for lr in line_recs:
            lg = str(lr.body.get("lineGroup", ""))
            if not lg:
                continue
            seg = (
                float(lr.body.get("startX", 0.0)),
                float(lr.body.get("startY", 0.0)),
                float(lr.body.get("endX", 0.0)),
                float(lr.body.get("endY", 0.0)),
            )
            wire_segments.setdefault(lg, []).append(seg)
            uf.find(lg)

        wire_ids = list(wire_segments.keys())
        for i in range(len(wire_ids)):
            wi = wire_ids[i]
            for j in range(i + 1, len(wire_ids)):
                wj = wire_ids[j]
                if any(
                    _segments_touch(sa, sb)
                    for sa in wire_segments[wi]
                    for sb in wire_segments[wj]
                ):
                    uf.union(wi, wj)

        # Collect net labels attached to wires (ATTR parentId=wire_id, key="NET" or "Net")
        wire_net_attr: dict[str, Eprj3Record] = {}
        root_net_name: dict[str, str] = {}
        for wid in wire_ids:
            amap = attrs_by_parent.get(wid, {})
            nrec = amap.get("NET") or amap.get("Net") or amap.get("Name")
            if nrec and str(nrec.body.get("value", "")).strip():
                nval = str(nrec.body["value"]).strip()
                wire_net_attr[wid] = nrec
                root_net_name[uf.find(wid)] = nval
                discovered_nets.add(nval)

        # Parse components and identify net flags first so their nets propagate to touching wires
        parsed_comps: list[SchComponent] = []
        for cr in comp_recs:
            amap = {k: str(v.body.get("value", "")) for k, v in attrs_by_parent.get(cr.rec_id, {}).items()}
            c_attrs = cr.body.get("attrs") or {}
            sym_uuid = amap.get("Symbol", "")
            dev_name = amap.get("Manufacturer Part") or c_attrs.get("DeviceName", "") or amap.get("Name", "")
            designator = amap.get("Designator", "").strip()
            fp_name = c_attrs.get("FootprintName", "") or amap.get("Footprint", "")
            val = amap.get("Value", "")
            if amap.get("Name") == "={Value}" and val:
                pass
            elif not val and amap.get("Name") and not amap["Name"].startswith("="):
                val = amap["Name"]

            net_flag_name = ""
            if amap.get("NET"):
                net_flag_name = amap["NET"].strip()
            elif not designator and any(
                h == (c_attrs.get("SymbolName", "").upper()) or h == (amap.get("Name", "").upper())
                for h in NET_FLAG_HINTS
            ):
                net_flag_name = (amap.get("Name") or c_attrs.get("SymbolName", "")).strip()

            comp = SchComponent(
                comp_id=cr.rec_id,
                designator=designator,
                device_name=dev_name,
                symbol_uuid=sym_uuid,
                footprint_name=fp_name,
                value=val,
                supplier_part=amap.get("Supplier Part", ""),
                manufacturer_part=amap.get("Manufacturer Part", ""),
                part_id=str(cr.body.get("partId", "")),
                x=float(cr.body.get("x", 0.0)),
                y=float(cr.body.get("y", 0.0)),
                rotation=float(cr.body.get("rotation", 0.0)),
                is_mirror=bool(cr.body.get("isMirror", False)),
                page_path=str(path),
                attrs=amap,
                is_net_flag=bool(net_flag_name),
            )

            # Propagate net-flag net name to any touching wire
            if net_flag_name:
                discovered_nets.add(net_flag_name)
                flag_pts = [(comp.x, comp.y)]
                for pdef in symbols.get(sym_uuid, []):
                    flag_pts.extend(_pin_candidate_points(pdef, comp.x, comp.y, comp.rotation, comp.is_mirror))
                for wid, segs in wire_segments.items():
                    if any(
                        _point_on_segment(px, py, *seg)
                        for px, py in flag_pts
                        for seg in segs
                    ):
                        root_net_name.setdefault(uf.find(wid), net_flag_name)

            parsed_comps.append(comp)

        # Resolve component pin connections
        for comp in parsed_comps:
            if comp.is_net_flag:
                continue
            sym_pins = symbols.get(comp.symbol_uuid, [])
            for pdef in sym_pins:
                if pdef.part_id and comp.part_id and pdef.part_id != comp.part_id:
                    continue
                cands = _pin_candidate_points(pdef, comp.x, comp.y, comp.rotation, comp.is_mirror)
                sheet_x, sheet_y = cands[0]
                matched_wire = ""
                for wid, segs in wire_segments.items():
                    if any(
                        _point_on_segment(px, py, *seg)
                        for px, py in cands
                        for seg in segs
                    ):
                        matched_wire = wid
                        break
                net_name = ""
                nrec = None
                if matched_wire:
                    root = uf.find(matched_wire)
                    net_name = root_net_name.get(root, "")
                    # Find the specific net label ATTR attached to this wire or its group
                    nrec = wire_net_attr.get(matched_wire)
                    if nrec is None:
                        for wid in wire_ids:
                            if uf.find(wid) == root and wid in wire_net_attr:
                                nrec = wire_net_attr[wid]
                                break
                comp.pins.append(
                    SchPinConnection(
                        pin_name=pdef.name,
                        pin_number=pdef.number,
                        pin_type=pdef.pin_type,
                        sheet_x=sheet_x,
                        sheet_y=sheet_y,
                        net_name=net_name,
                        wire_id=matched_wire,
                        net_attr_id=nrec.rec_id if nrec else "",
                        net_attr_x=float(nrec.body["x"]) if (nrec and nrec.body.get("x") is not None) else None,
                        net_attr_y=float(nrec.body["y"]) if (nrec and nrec.body.get("y") is not None) else None,
                        page_path=str(path),
                    )
                )
            page_components.append(comp)

    return page_components, discovered_nets


def _transform_pcb_pad(
    lx: float, ly: float, cx: float, cy: float, angle: float, layer_id: int
) -> tuple[float, float]:
    # Mirror X when component is placed on Bottom Layer (layerId == 2).
    x = -lx if layer_id == 2 else lx
    y = ly
    rad = math.radians(angle % 360.0)
    cos_a = round(math.cos(rad), 10)
    sin_a = round(math.sin(rad), 10)
    rx = x * cos_a - y * sin_a
    ry = x * sin_a + y * cos_a
    return (round(cx + rx, 4), round(cy + ry, 4))


def _parse_epcb2_file(path: Path) -> PcbInfo:
    records = parse_record_stream(path)
    docs = split_documents(records)
    info = PcbInfo(pcb_path=str(path))

    # First collect local pad coordinates for every embedded FOOTPRINT document
    footprint_pads: dict[str, dict[str, tuple[float, float]]] = {}
    for head, recs in docs:
        if head.get("docType") != "FOOTPRINT":
            continue
        fp_uuid = str(head.get("uuid", ""))
        pmap: dict[str, tuple[float, float]] = {}
        for r in recs:
            if r.rec_type == "PAD":
                pnum = str(r.body.get("num", "")).strip()
                if pnum:
                    pmap[pnum] = (
                        float(r.body.get("centerX", 0.0)),
                        float(r.body.get("centerY", 0.0)),
                    )
        footprint_pads[fp_uuid] = pmap

    for head, recs in docs:
        if head.get("docType") != "PCB":
            continue
        comp_designator: dict[str, str] = {}
        comp_footprint: dict[str, str] = {}
        comp_meta: dict[str, dict[str, Any]] = {}
        pad_net_recs: list[Eprj3Record] = []
        xs: list[float] = []
        ys: list[float] = []

        for r in recs:
            if r.rec_type == "NET":
                # id is '["NET","VCC"]'
                try:
                    arr = json.loads(r.rec_id)
                    if isinstance(arr, list) and len(arr) >= 2:
                        info.nets.append(str(arr[1]))
                except Exception:
                    pass
            elif r.rec_type == "COMPONENT":
                comp_meta[r.rec_id] = {
                    "id": r.rec_id,
                    "x": float(r.body.get("x", 0.0)),
                    "y": float(r.body.get("y", 0.0)),
                    "layerId": int(r.body.get("layerId", 1)),
                    "angle": float(r.body.get("angle", 0.0)),
                }
            elif r.rec_type == "ATTR":
                pid = str(r.body.get("parentId", ""))
                key = str(r.body.get("key", ""))
                if key == "Designator":
                    comp_designator[pid] = str(r.body.get("value", "")).strip()
                elif key == "Footprint":
                    comp_footprint[pid] = str(r.body.get("value", "")).strip()
            elif r.rec_type == "PAD_NET":
                pad_net_recs.append(r)
            elif r.rec_type == "POLY" and r.body.get("layerId") == 11:
                pts = r.body.get("path") or []
                nums = [float(v) for v in pts if isinstance(v, (int, float))]
                for i in range(0, len(nums) - 1, 2):
                    xs.append(nums[i])
                    ys.append(nums[i + 1])

        for cid, meta in comp_meta.items():
            des = comp_designator.get(cid, cid)
            fp_uuid = comp_footprint.get(cid, "")
            meta["designator"] = des
            meta["footprint_uuid"] = fp_uuid
            info.components[des] = meta
            for pnum, (lx, ly) in footprint_pads.get(fp_uuid, {}).items():
                info.pad_positions[(des, pnum)] = _transform_pcb_pad(
                    lx, ly, meta["x"], meta["y"], meta["angle"], meta["layerId"]
                )

        for pr in pad_net_recs:
            try:
                arr = json.loads(pr.rec_id)
                if isinstance(arr, list) and len(arr) >= 4 and arr[0] == "PAD_NET":
                    cid, pad_num, pad_id = str(arr[1]), str(arr[2]), str(arr[3])
                    des = comp_designator.get(cid, cid)
                    info.pad_nets.append(
                        PcbPadNet(
                            component_id=cid,
                            designator=des,
                            pad_num=pad_num,
                            pad_id=pad_id,
                            net_name=str(pr.body.get("padNet", "")).strip(),
                        )
                    )
            except Exception:
                continue

        if xs and ys:
            info.outline_bbox_mil = (min(xs), min(ys), max(xs), max(ys))

    info.nets = sorted(set(n for n in info.nets if n))
    return info


def load_eprj3_project(project_path: str | Path) -> Eprj3Project:
    """Load an EasyEDA Pro .eprj3 project folder (or direct path to *.eprj3 file)."""
    p = Path(project_path)
    if p.is_file() and p.suffix.lower() == ".eprj3":
        root = p.parent
        eprj3_file = p
    elif p.is_dir():
        root = p
        candidates = sorted(root.glob("*.eprj3"))
        if not candidates:
            raise FileNotFoundError(f"No .eprj3 index file found in {root}")
        eprj3_file = candidates[0]
    else:
        raise FileNotFoundError(f"Project path not found: {p}")

    sch_files = sorted(str(f) for f in root.rglob("*.esch2"))
    pcb_files = sorted(str(f) for f in root.rglob("*.epcb2"))

    all_components: list[SchComponent] = []
    all_nets: set[str] = set()
    net_to_pins: dict[str, list[tuple[str, str, str]]] = {}

    for sf in sch_files:
        comps, nets = _parse_esch2_file(Path(sf))
        all_components.extend(comps)
        all_nets.update(nets)

    for comp in all_components:
        for pin in comp.pins:
            if pin.net_name:
                all_nets.add(pin.net_name)
                net_to_pins.setdefault(pin.net_name, []).append(
                    (comp.designator, pin.pin_number, pin.pin_name)
                )

    pcb_info = _parse_epcb2_file(Path(pcb_files[0])) if pcb_files else None

    return Eprj3Project(
        root_dir=str(root),
        project_name=eprj3_file.stem,
        eprj3_file=str(eprj3_file),
        sch_files=sch_files,
        pcb_files=pcb_files,
        components=all_components,
        net_to_pins=net_to_pins,
        all_nets=sorted(all_nets),
        pcb=pcb_info,
    )


def patch_esch2_net_labels(
    esch2_path: str | Path,
    attr_updates: dict[str, str],
    out_path: str | Path | None = None,
) -> int:
    """Safely update wire NET ATTR values in an .esch2 record stream using LF line endings."""
    src = Path(esch2_path)
    dst = Path(out_path) if out_path else src
    lines = src.read_text(encoding="utf-8", errors="replace").splitlines()
    out_lines: list[str] = []
    changed = 0

    for raw in lines:
        s = raw.strip()
        if not s or "||" not in s:
            out_lines.append(raw)
            continue
        trailing_pipe = s.endswith("|")
        core = s[:-1] if trailing_pipe else s
        shell_s, body_s = core.split("||", 1)
        shell = json.loads(shell_s)
        if shell.get("type") == "ATTR" and str(shell.get("id", "")) in attr_updates:
            body = json.loads(body_s)
            new_val = attr_updates[str(shell["id"])]
            if body.get("value") != new_val:
                body["value"] = new_val
                changed += 1
            rebuilt = (
                json.dumps(shell, ensure_ascii=False, separators=(",", ":"))
                + "||"
                + json.dumps(body, ensure_ascii=False, separators=(",", ":"))
                + ("|" if trailing_pipe else "")
            )
            out_lines.append(rebuilt)
        else:
            out_lines.append(raw)

    dst.parent.mkdir(parents=True, exist_ok=True)
    # Official .eprj3 spec requires LF line endings (not CRLF).
    dst.write_bytes(("\n".join(out_lines) + "\n").encode("utf-8"))
    return changed
