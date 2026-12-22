"""OpenXML support for the optional GSTR-2B Conso table slicer."""

from __future__ import annotations

import os
import posixpath
import uuid
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET


_CONTENT_TYPES = "http://schemas.openxmlformats.org/package/2006/content-types"
_MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_REL = "http://schemas.openxmlformats.org/package/2006/relationships"
_DOC_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_X14 = "http://schemas.microsoft.com/office/spreadsheetml/2009/9/main"
_X15 = "http://schemas.microsoft.com/office/spreadsheetml/2010/11/main"

ET.register_namespace("", _MAIN)
ET.register_namespace("r", _DOC_REL)
ET.register_namespace("x14", _X14)
ET.register_namespace("x15", _X15)


def add_type_slicer(workbook_path: Path, *, sheet_name: str = "2B_Conso") -> None:
    """Add the five-column ``type`` slicer to the named Conso table sheet."""
    with zipfile.ZipFile(workbook_path) as source:
        parts = {entry.filename: source.read(entry.filename) for entry in source.infolist()}

    sheet_part, table_part = _resolve_sheet_and_table(parts, sheet_name)
    table = ET.fromstring(parts[table_part])
    table_id = table.attrib["id"]
    columns = table.find(f"{{{_MAIN}}}tableColumns")
    if columns is None:
        raise ValueError("The GSTR 2B Conso table has no columns.")
    type_column_id = next(
        (column.attrib.get("id") for column in columns if column.attrib.get("name") == "type"),
        None,
    )
    if type_column_id is None:
        raise ValueError("The GSTR 2B Conso table does not contain a type column.")

    workbook_rels = ET.fromstring(parts["xl/_rels/workbook.xml.rels"])
    workbook_rel_id = _next_rel_id(workbook_rels)
    ET.SubElement(
        workbook_rels,
        f"{{{_REL}}}Relationship",
        Id=workbook_rel_id,
        Type="http://schemas.microsoft.com/office/2007/relationships/slicerCache",
        Target="slicerCaches/slicerCache1.xml",
    )
    parts["xl/_rels/workbook.xml.rels"] = _xml(workbook_rels)

    workbook = ET.fromstring(parts["xl/workbook.xml"])
    _append_workbook_slicer_cache(workbook, workbook_rel_id)
    _append_slicer_defined_name(workbook, "Slicer_type")
    parts["xl/workbook.xml"] = _xml(workbook)

    sheet_rels_part = _relationship_part(sheet_part)
    sheet_rels = ET.fromstring(parts.get(sheet_rels_part, _empty_relationships()))
    drawing_rel_id = _next_rel_id(sheet_rels)
    ET.SubElement(
        sheet_rels,
        f"{{{_REL}}}Relationship",
        Id=drawing_rel_id,
        Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/drawing",
        Target="../drawings/drawing1.xml",
    )
    slicer_rel_id = _next_rel_id(sheet_rels)
    ET.SubElement(
        sheet_rels,
        f"{{{_REL}}}Relationship",
        Id=slicer_rel_id,
        Type="http://schemas.microsoft.com/office/2007/relationships/slicer",
        Target="../slicers/slicer1.xml",
    )
    parts[sheet_rels_part] = _xml(sheet_rels)

    sheet = ET.fromstring(parts[sheet_part])
    _append_sheet_slicer_parts(sheet, drawing_rel_id, slicer_rel_id)
    parts[sheet_part] = _xml(sheet)

    cache_uid = _guid()
    slicer_uid = _guid()
    parts["xl/slicerCaches/slicerCache1.xml"] = (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<slicerCacheDefinition xmlns="{_X14}" name="Slicer_type" '
        f'xmlns:x="{_MAIN}" xmlns:xr10="http://schemas.microsoft.com/office/spreadsheetml/2016/revision10" '
        f'xr10:uid="{cache_uid}" sourceName="type"><extLst>'
        f'<x:ext uri="{{2F2917AC-EB37-4324-AD4E-5DD8C200BD13}}" xmlns:x15="{_X15}">'
        f'<x15:tableSlicerCache tableId="{table_id}" column="{type_column_id}"/>'
        f'</x:ext></extLst></slicerCacheDefinition>'
    ).encode()
    parts["xl/slicers/slicer1.xml"] = (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<slicers xmlns="{_X14}" xmlns:xr10="http://schemas.microsoft.com/office/spreadsheetml/2016/revision10">'
        f'<slicer name="type" xr10:uid="{slicer_uid}" cache="Slicer_type" caption="type" '
        f'columnCount="5" rowHeight="241300"/></slicers>'
    ).encode()
    parts["xl/drawings/drawing1.xml"] = _drawing_xml().encode()

    content_types = ET.fromstring(parts["[Content_Types].xml"])
    _add_override(content_types, "/xl/slicerCaches/slicerCache1.xml", "application/vnd.ms-excel.slicerCache+xml")
    _add_override(content_types, "/xl/slicers/slicer1.xml", "application/vnd.ms-excel.slicer+xml")
    _add_override(content_types, "/xl/drawings/drawing1.xml", "application/vnd.openxmlformats-officedocument.drawing+xml")
    parts["[Content_Types].xml"] = _xml(content_types)

    temporary_path = workbook_path.with_suffix(".slicer-tmp.xlsx")
    try:
        with zipfile.ZipFile(temporary_path, "w", zipfile.ZIP_DEFLATED) as target:
            for name, content in parts.items():
                target.writestr(name, content)
        os.replace(temporary_path, workbook_path)
    finally:
        if temporary_path.exists():
            temporary_path.unlink()


def _resolve_sheet_and_table(parts: dict[str, bytes], sheet_name: str) -> tuple[str, str]:
    workbook = ET.fromstring(parts["xl/workbook.xml"])
    relationship_id = next(
        (sheet.attrib.get(f"{{{_DOC_REL}}}id") for sheet in workbook.findall(f".//{{{_MAIN}}}sheet") if sheet.attrib.get("name") == sheet_name),
        None,
    )
    if not relationship_id:
        raise ValueError(f"Worksheet {sheet_name!r} was not found.")
    rels = ET.fromstring(parts["xl/_rels/workbook.xml.rels"])
    target = next((item.attrib.get("Target") for item in rels if item.attrib.get("Id") == relationship_id), None)
    if not target:
        raise ValueError(f"Worksheet relationship for {sheet_name!r} was not found.")
    sheet_part = target.lstrip("/") if target.startswith("/") else f"xl/{target}"
    sheet_rels = ET.fromstring(parts[_relationship_part(sheet_part)])
    table_target = next((item.attrib.get("Target") for item in sheet_rels if item.attrib.get("Type", "").endswith("/table")), None)
    if not table_target:
        raise ValueError("The GSTR 2B Conso worksheet has no Excel table.")
    return sheet_part, _resolve_relative_part(sheet_part, table_target)


def _append_workbook_slicer_cache(workbook: ET.Element, relationship_id: str) -> None:
    ext_list = workbook.find(f"{{{_MAIN}}}extLst")
    if ext_list is None:
        ext_list = ET.SubElement(workbook, f"{{{_MAIN}}}extLst")
    extension = ET.SubElement(ext_list, f"{{{_MAIN}}}ext", uri="{46BE6895-7355-4a93-B00E-2C351335B9C9}")
    caches = ET.SubElement(extension, f"{{{_X15}}}slicerCaches")
    ET.SubElement(caches, f"{{{_X14}}}slicerCache", {f"{{{_DOC_REL}}}id": relationship_id})


def _append_slicer_defined_name(workbook: ET.Element, name: str) -> None:
    defined_names = workbook.find(f"{{{_MAIN}}}definedNames")
    if defined_names is None:
        defined_names = ET.Element(f"{{{_MAIN}}}definedNames")
        calc_index = next((index for index, item in enumerate(workbook) if item.tag == f"{{{_MAIN}}}calcPr"), len(workbook))
        workbook.insert(calc_index, defined_names)
    ET.SubElement(defined_names, f"{{{_MAIN}}}definedName", name=name).text = "#N/A"


def _append_sheet_slicer_parts(sheet: ET.Element, drawing_rel_id: str, slicer_rel_id: str) -> None:
    drawing = ET.Element(f"{{{_MAIN}}}drawing", {f"{{{_DOC_REL}}}id": drawing_rel_id})
    table_parts_index = next((index for index, item in enumerate(sheet) if item.tag == f"{{{_MAIN}}}tableParts"), len(sheet))
    sheet.insert(table_parts_index, drawing)
    ext_list = sheet.find(f"{{{_MAIN}}}extLst")
    if ext_list is None:
        ext_list = ET.SubElement(sheet, f"{{{_MAIN}}}extLst")
    extension = ET.SubElement(ext_list, f"{{{_MAIN}}}ext", uri="{3A4CF648-6AED-40f4-86FF-DC5316D8AED3}")
    slicer_list = ET.SubElement(extension, f"{{{_X14}}}slicerList")
    ET.SubElement(slicer_list, f"{{{_X14}}}slicer", {f"{{{_DOC_REL}}}id": slicer_rel_id})


def _drawing_xml() -> str:
    return '''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<xdr:wsDr xmlns:xdr="http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing" xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006">
  <xdr:twoCellAnchor editAs="absolute"><xdr:from><xdr:col>0</xdr:col><xdr:colOff>0</xdr:colOff><xdr:row>0</xdr:row><xdr:rowOff>0</xdr:rowOff></xdr:from><xdr:to><xdr:col>7</xdr:col><xdr:colOff>47625</xdr:colOff><xdr:row>3</xdr:row><xdr:rowOff>180974</xdr:rowOff></xdr:to><mc:AlternateContent><mc:Choice xmlns:sle15="http://schemas.microsoft.com/office/drawing/2012/slicer" Requires="sle15"><xdr:graphicFrame><xdr:nvGraphicFramePr><xdr:cNvPr id="2" name="type"/><xdr:cNvGraphicFramePr/></xdr:nvGraphicFramePr><xdr:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/></xdr:xfrm><a:graphic><a:graphicData uri="http://schemas.microsoft.com/office/drawing/2010/slicer"><sle:slicer xmlns:sle="http://schemas.microsoft.com/office/drawing/2010/slicer" name="type"/></a:graphicData></a:graphic></xdr:graphicFrame></mc:Choice><mc:Fallback><xdr:sp><xdr:nvSpPr><xdr:cNvPr id="0" name=""/><xdr:cNvSpPr/></xdr:nvSpPr><xdr:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="7277100" cy="752474"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></xdr:spPr></xdr:sp></mc:Fallback></mc:AlternateContent><xdr:clientData/></xdr:twoCellAnchor>
</xdr:wsDr>'''


def _next_rel_id(root: ET.Element) -> str:
    values = [int(item.attrib["Id"][3:]) for item in root if item.attrib.get("Id", "").startswith("rId") and item.attrib["Id"][3:].isdigit()]
    return f"rId{max(values, default=0) + 1}"


def _relationship_part(part: str) -> str:
    parent, filename = part.rsplit("/", 1)
    return f"{parent}/_rels/{filename}.rels"


def _resolve_relative_part(base_part: str, target: str) -> str:
    if target.startswith("/"):
        return target.lstrip("/")
    return posixpath.normpath(posixpath.join(posixpath.dirname(base_part), target))


def _empty_relationships() -> bytes:
    return f'<Relationships xmlns="{_REL}"/>'.encode()


def _add_override(root: ET.Element, part_name: str, content_type: str) -> None:
    if not any(item.attrib.get("PartName") == part_name for item in root):
        ET.SubElement(root, f"{{{_CONTENT_TYPES}}}Override", PartName=part_name, ContentType=content_type)


def _xml(element: ET.Element) -> bytes:
    return ET.tostring(element, encoding="utf-8", xml_declaration=True)


def _guid() -> str:
    return "{" + str(uuid.uuid4()).upper() + "}"
