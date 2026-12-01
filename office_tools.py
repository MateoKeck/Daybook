"""Create-only Word and Excel tools scoped to the configured local files directory."""
from datetime import date, datetime, time, timedelta
from hashlib import sha256
from importlib.util import find_spec
from io import BytesIO
import json
import math
import os
from pathlib import PurePosixPath
import posixpath
import re
import stat
from uuid import uuid4
from zipfile import BadZipFile, ZipFile, ZIP_DEFLATED, ZIP_STORED

from assistant_tools import _folder, _parts, _tool, PATH

MB = 1024 * 1024
TEXT = {"type": "string", "minLength": 1, "maxLength": 4000}
SHEET = {**TEXT, "maxLength": 31}
RANGE = {**TEXT, "description": "A1 range, at most 200 rows and 30 columns, e.g. A1:D20."}
PARS = {"type": "array", "maxItems": 100, "items": TEXT}
ROWS = {"type": "array", "minItems": 1, "maxItems": 200, "items": {
    "type": "array", "minItems": 1, "maxItems": 30,
    "items": {"type": ["string", "number", "boolean", "null"]}}}


def definitions():
    tools = [
        _tool("docx_read", "Read body paragraphs and table cell text in document order.", {"path":PATH}, ("path",)),
        _tool("docx_create", "Create a new Word document with a title and ordered paragraphs at the reviewed path.",
              {"path":PATH,"title":TEXT,"paragraphs":PARS}, ("path","title","paragraphs"), True),
        _tool("xlsx_read", "List sheets or read a small A1 range of cached cell values. Supply sheet and range together.",
              {"path":PATH,"sheet":SHEET,"range":RANGE}, ("path",)),
        _tool("xlsx_create", "Create a new single-sheet workbook of literal values. The first row is styled as a header.",
              {"path":PATH,"sheet":SHEET,"rows":ROWS}, ("path","sheet","rows"), True),
    ]
    for tool in tools:
        required = ["lxml", "docx" if tool["name"].startswith("docx") else "openpyxl"]
        if any(find_spec(pkg) is None for pkg in required):
            tool.update(available=False, availability_reason="Install office-requirements.txt.")
    return tools


def _text(v, limit=4000):
    if not isinstance(v,str) or len(v)>limit or re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]",v):
        raise ValueError("Choose valid document text within the length limit.")
    return v


def _validate_name(name, args):
    tool = next((t for t in definitions() if t["name"]==name),None)
    if not tool or not isinstance(args,dict):
        raise ValueError("Unknown office tool or arguments.")
    schema=tool["parameters"]
    if set(args)-schema["properties"].keys() or set(schema["required"])-args.keys():
        raise ValueError("Provide the fields in the office tool definition.")
    if len(json.dumps(args,allow_nan=False).encode())>40000:
        raise ValueError("Office request is too large.")
    parts=_parts(_text(args["path"],500))
    if not parts[-1].lower().endswith("."+name.split("_")[0]):
        raise ValueError("Use the matching .docx or .xlsx extension.")
    return parts


def _input(parent, leaf):
    fd=os.open(leaf,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=parent)
    with os.fdopen(fd,"rb") as src:
        info=os.fstat(src.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_nlink!=1 or info.st_size>8*MB:
            raise ValueError("Select a regular Office file with a single hard link, at most 8 MiB.")
        data=src.read(8*MB+1)
        if len(data)>8*MB:
            raise ValueError("Office file exceeds 8 MiB.")
        return data


def _archive(data, doc):
    from lxml import etree
    main="word/document.xml" if doc else "xl/workbook.xml"
    try:
        with ZipFile(BytesIO(data)) as z:
            entries=z.infolist()
            if len(entries)>512 or sum(e.file_size for e in entries)>24*MB:
                raise ValueError("Office package is too large to inspect.")
            names=set()
            external_parts=("vbaproject","activex/","embeddings/","externallinks/","macrosheets/","connections.xml","querytables/")
            for e in entries:
                path=e.filename
                mode=e.external_attr>>16
                if (path in names or "\\" in path or path.startswith("/") or ".." in PurePosixPath(path).parts
                        or stat.S_ISLNK(mode) or e.flag_bits&1 or e.compress_type not in (ZIP_STORED, ZIP_DEFLATED)
                        or e.file_size>8*MB or any(x in path.lower() for x in external_parts)):
                    raise ValueError("Unsupported package member or embedded content.")
                names.add(path)
            if main not in names or "[Content_Types].xml" not in names:
                raise ValueError("Missing Office package contents.")
            main_xml=None
            for path in names:
                if not path.lower().endswith((".xml",".rels")):
                    continue
                parser=etree.XMLParser(resolve_entities=False,load_dtd=False,no_network=True,huge_tree=False)
                root=etree.fromstring(z.read(path), parser)
                if root.getroottree().docinfo.doctype:
                    raise ValueError("XML document type declarations are unsupported.")
                if path == "[Content_Types].xml":
                    for part in root:
                        content_type = part.get("ContentType", "").lower()
                        if any(marker in content_type for marker in ("macroenabled", "vbaproject", "oleobject", "activex")):
                            raise ValueError("Embedded Office objects and macros are unsupported.")
                if path.lower().endswith(".rels"):
                    for link in root:
                        if not isinstance(link.tag,str):
                            continue
                        relationship = link.get("Type", "").rsplit("/", 1)[-1].lower()
                        if relationship in {"oleobject", "package", "vbaproject", "attachedtemplate", "control", "afchunk"}:
                            raise ValueError("Embedded Office relationship is unsupported.")
                        target=link.get("Target","")
                        base=posixpath.dirname(posixpath.dirname(path))
                        internal=posixpath.normpath(posixpath.join(base,target.lstrip("/"))) if not target.startswith("/") else posixpath.normpath(target.lstrip("/"))
                        if (link.get("TargetMode","Internal")!="Internal" or re.match(r"^[a-z]+:",target,re.I)
                                or target.startswith("//") or "\\" in target or internal==".." or internal.startswith("../")):
                            raise ValueError("External or escaping relationship in Office file.")
                if path==main:
                    main_xml=root
            return main_xml
    except (BadZipFile,etree.XMLSyntaxError) as exc:
        raise ValueError("Invalid Office package.") from exc


def _write(parent, leaf, data):
    if len(data)>8*MB:
        raise ValueError("Generated file is too large.")
    tmp=".daybook-office-"+uuid4().hex
    fd=os.open(tmp,os.O_CREAT|os.O_WRONLY|os.O_EXCL,0o600,dir_fd=parent)
    try:
        with os.fdopen(fd,"wb") as output:
            output.write(data)
            output.flush()
            os.fsync(output.fileno())
        os.link(tmp,leaf,src_dir_fd=parent,dst_dir_fd=parent,follow_symlinks=False)
        os.fsync(parent)
    finally:
        os.unlink(tmp,dir_fd=parent)


def _word(args):
    from docx import Document
    title=_text(args["title"])
    paragraphs=args["paragraphs"]
    if not title.strip() or not isinstance(paragraphs,list) or len(paragraphs)>100:
        raise ValueError("Provide a title and up to 100 paragraphs.")
    doc=Document()
    doc.add_heading(title,level=0)
    for p in paragraphs:
        doc.add_paragraph(_text(p))
    output=BytesIO()
    doc.save(output)
    return output.getvalue()


def _sheet(args):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    title=_text(args["sheet"],31)
    rows=args["rows"]
    if not title.strip() or re.search(r"[\\/?*\[\]:]",title) or title.startswith("'") or title.endswith("'"):
        raise ValueError("Choose a valid worksheet name.")
    if not isinstance(rows,list) or not 1<=len(rows)<=200:
        raise ValueError("Provide 1 to 200 rows.")
    wb=Workbook()
    ws=wb.active
    ws.title=title
    ws.freeze_panes="A2"
    for r,row in enumerate(rows,1):
        if not isinstance(row,list) or not 1<=len(row)<=30:
            raise ValueError("Use 1 to 30 columns per row.")
        for c,value in enumerate(row,1):
            cell=ws.cell(r,c)
            if isinstance(value,str):
                cell.value=_text(value)
                cell.data_type="s"
            elif value is None or type(value) in (bool,int,float) and math.isfinite(value):
                cell.value=value
            else:
                raise ValueError("Use text, finite numbers, booleans or null in cells.")
            if r==1:
                cell.font=Font(bold=True,color="FFFFFF")
                cell.fill=PatternFill("solid",fgColor="245747")
    output=BytesIO()
    wb.save(output)
    return output.getvalue()


def _read_doc(root):
    ns="{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    body=root.find(ns+"body")
    if body is None:
        raise ValueError("Unsupported Word document body.")
    lines=[]
    count=0
    for p in body.iter(ns+"p"):
        line="".join(t.text or "" for t in p.iter(ns+"t"))
        if len(lines)>=350 or count+len(line)>18000:
            if count<18000 and len(lines)<350:
                lines.append(line[:18000-count])
            return {"paragraphs":lines,"truncated":True}
        lines.append(line)
        count+=len(line)
    return {"paragraphs":lines,"truncated":False}


def _read_sheet(data,args):
    from openpyxl import load_workbook
    from openpyxl.utils.cell import range_boundaries
    wb=load_workbook(BytesIO(data),read_only=True,data_only=True,keep_links=False)
    try:
        if "sheet" not in args and "range" not in args:
            return {"sheets":wb.sheetnames}
        address=_text(args.get("range"),30).upper()
        if not re.fullmatch(r"[A-Z]{1,3}[1-9]\d{0,6}(?::[A-Z]{1,3}[1-9]\d{0,6})?",address):
            raise ValueError("Enter an A1 cell or rectangular A1 range.")
        a,b,c,d=range_boundaries(address)
        if c<a or d<b or d-b>=200 or c-a>=30 or c>16384 or d>1048576:
            raise ValueError("Choose up to 200 rows by 30 columns within worksheet limits.")
        sheet=_text(args.get("sheet"),31)
        if sheet not in wb.sheetnames:
            raise ValueError("Worksheet not found.")
        rows=[]
        size=0
        for row in wb[sheet].iter_rows(min_row=b,max_row=d,min_col=a,max_col=c,values_only=True):
            values=[v.isoformat() if isinstance(v,(time,date,datetime)) else str(v) if isinstance(v,timedelta) else v for v in row]
            size+=len(json.dumps(values,ensure_ascii=False,default=str))
            if size>18000:
                raise ValueError("Range contains too much text. Select a smaller range.")
            rows.append(values)
        return {"sheet":sheet,"range":address,"rows":rows}
    finally:
        wb.close()


def execute(name,args):
    parts=_validate_name(name,args)
    doc=name.startswith("docx_")
    try:
        with _folder(parts[:-1]) as parent:
            if name.endswith("_create"):
                data=_word(args) if doc else _sheet(args)
                _write(parent,parts[-1],data)
                info={"bytes":len(data),"status":"created"}
            else:
                data=_input(parent,parts[-1])
                root=_archive(data,doc)
                info=_read_doc(root) if doc else _read_sheet(data,args)
            return {"path":args["path"],"sha256":sha256(data).hexdigest(),**info}
    except ImportError as exc:
        raise ValueError("Install the optional dependencies from office-requirements.txt.") from exc
