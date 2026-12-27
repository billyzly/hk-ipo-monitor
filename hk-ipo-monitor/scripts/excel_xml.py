"""Write-only Excel primitives for fixed reports, using only the Python standard library."""
import math
import os
import re
import tempfile
from datetime import date
from decimal import Decimal
from pathlib import Path
from urllib.parse import urlsplit
from xml.etree import ElementTree as ET
from zipfile import ZIP_DEFLATED, ZipFile

MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PKG = "http://schemas.openxmlformats.org/package/2006/relationships"
DRAW = "http://schemas.openxmlformats.org/drawingml/2006/"
NAVY, RED, PALE = "113A62", "E72742", "E8F1F8"


def node(parent,tag,**attrs):
    return ET.SubElement(parent,tag,{k:str(v) for k,v in attrs.items()})


def col(index):
    result = ""
    while index:
        index,rem = divmod(index-1,26)
        result = chr(65+rem)+result
    return result


def remote(url):
    return (isinstance(url,str) and len(url)<=2079 and not re.search(r'[\s\\\x00-\x1f]',url)
            and url.startswith("https://") and bool(urlsplit(url).hostname)
            and not urlsplit(url).username)


def relation(root,kind,target,external=False):
    rid = "rId"+str(len(root)+1)
    item = node(root,"Relationship",Id=rid,Type=REL+"/"+kind,Target=target)
    if external:
        item.set("TargetMode","External")
    return rid


def styles():
    root = ET.Element("styleSheet",xmlns=MAIN)
    nums = node(root,"numFmts",count=5)
    for i,code in enumerate(["yyyy-mm-dd","#,##0.00;[Red](#,##0.00);0.00",
                             "0.00%;[Red](0.00%);0.00%","#,##0","0.0000"],164):
        node(nums,"numFmt",numFmtId=i,formatCode=code)
    fonts = node(root,"fonts",count=9)
    for i,color in enumerate(("193951","1757B8","08795B","FFFFFF","FFFFFF",NAVY,"A34716","096A99",NAVY)):
        font = node(fonts,"font")
        if i in (3,4,5,6,8):
            node(font,"b")
        if i==7:
            node(font,"u")
        node(font,"sz",val={4:15,8:16}.get(i,10))
        node(font,"color",rgb="FF"+color)
        node(font,"name",val="Microsoft YaHei")
    fills = node(root,"fills",count=8)
    for i,c in enumerate(("none","gray125",NAVY,PALE,"FFF0D8","F4F8FC",RED,"E3F5EF")):
        pat = node(node(fills,"fill"),"patternFill",patternType=c if i<2 else "solid")
        if i>=2:
            node(pat,"fgColor",rgb="FF"+c)
            node(pat,"bgColor",indexed=64)
    border = node(node(root,"borders",count=1),"border")
    for part in ("left","right","top","bottom","diagonal"):
        node(border,part)
    node(node(root,"cellStyleXfs",count=1),"xf",numFmtId=0,fontId=0,fillId=0,borderId=0)
    xfs = node(root,"cellXfs")
    ids = {}
    def register(name,font,fill,fmt=0,align="left",wrap=False):
        ids[name] = len(xfs)
        xf = node(xfs,"xf",xfId=0,fontId=font,fillId=fill,numFmtId=fmt,borderId=0,
                  applyFont=1,applyFill=1,applyNumberFormat=1,applyAlignment=1)
        node(xf,"alignment",horizontal=align,vertical="center",wrapText=int(wrap),
             shrinkToFit=int(not wrap),indent=int(not wrap and align in ("left","right")))
    register("text",0,0)
    register("title",4,2)
    register("badge",3,6,align="center")
    register("section",3,2)
    register("header",5,3,align="center",wrap=True)
    register("note",0,5,wrap=True)
    register("warn",6,4,align="center",wrap=True)
    register("pass",2,7,align="center")
    register("nav",7,3,align="center")
    register("link",7,0,align="center")
    register("wrap",0,0,wrap=True)
    for style,fmt in (("date",164),("money",165),("pct",166),("int",167),("px",168),("id",49)):
        for prefix,font in (("",1),("calc",0),("ref",2)):
            register(prefix+style,font,0,fmt,"center" if style in ("date","id") else "right")
        register("big"+style,8,5,fmt,"center")
    for key,idx in list(ids.items()):
        if xfs[idx].get("fillId")=="0":
            ids[key+"-"] = len(xfs)
            copy = ET.fromstring(ET.tostring(xfs[idx]))
            copy.set("fillId","5")
            xfs.append(copy)
    xfs.set("count",str(len(xfs)))
    node(node(root,"cellStyles",count=1),"cellStyle",name="Normal",xfId=0,builtinId=0)
    dxf = node(node(root,"dxfs",count=1),"dxf")
    node(node(dxf,"font"),"color",rgb="FF9B2543")
    node(node(node(dxf,"fill"),"patternFill",patternType="solid"),"bgColor",rgb="FFFFE1E5")
    return root,ids


STYLES, IDS = styles()


class Sheet:
    def __init__(self,name,widths,freeze=6,pin=2):
        self.name,self.widths,self.freeze,self.pin = name,widths,freeze,pin
        self.rows,self.heights,self.merges,self.links = {},{},[],[]
        self.filters,self.alerts,self.charts = None,[],[]
        self.rels = ET.Element("Relationships",xmlns=PKG)

    def put(self,r,c,value,style="text",formula=None):
        if r<1 or c<1 or c>len(self.widths) or r>1048576:
            raise ValueError(f"bad cell {self.name} {r},{c}")
        row = self.rows.setdefault(r,{})
        if c in row:
            raise ValueError(f"duplicate cell {self.name} {r},{c}")
        if isinstance(value,date):
            value = (value-date(1899,12,30)).days
            style = "date"
        if isinstance(value,(float,Decimal)) and not math.isfinite(value):
            raise ValueError("non-finite cell")
        if isinstance(value,str) and (len(value)>32767 or re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f]",value)):
            raise ValueError(f"invalid Excel text at {self.name} {r},{c}")
        row[c] = value,style,formula

    def span(self,r,c,last,value,style="note",formula=None):
        self.put(r,c,value,style,formula)
        if c!=last:
            self.merges.append(f"{col(c)}{r}:{col(last)}{r}")

    def link(self,r,c,label,target,last=None,internal=False):
        if not target or (not internal and not remote(target)):
            return
        self.span(r,c,last or c,label,"nav" if internal else "link")
        self.links.append((col(c)+str(r),target,internal))

    def header(self,r,labels):
        self.heights[r] = 30
        for c,label in enumerate(labels.split("|"),1):
            self.put(r,c,label,"header")

    def section(self,r,title):
        self.heights[r] = 24
        self.span(r,1,min(9,len(self.widths)),title,"section")

    def table(self,first,last,width):
        if last>first:
            self.filters = f"A{first}:{col(width)}{last}"

    def xml(self,index):
        root = ET.Element("worksheet",xmlns=MAIN,**{"xmlns:r":REL})
        prop = node(root,"sheetPr")
        node(prop,"tabColor",rgb="FF"+(RED if index==1 else NAVY))
        node(prop,"pageSetUpPr",fitToPage=1)
        node(root,"dimension",ref=f"A1:{col(len(self.widths))}{max(self.rows)}")
        view = node(node(root,"sheetViews"),"sheetView",showGridLines=0,zoomScale=85,workbookViewId=0)
        if self.freeze:
            node(view,"pane",xSplit=self.pin,ySplit=self.freeze,topLeftCell=col(self.pin+1)+str(self.freeze+1),
                 activePane="bottomRight" if self.pin else "bottomLeft",state="frozen")
        node(root,"sheetFormatPr",defaultRowHeight=20)
        widths = node(root,"cols")
        for i,w in enumerate(self.widths,1):
            node(widths,"col",min=i,max=i,width=w,customWidth=1)
        body = node(root,"sheetData")
        for r,cells in sorted(self.rows.items()):
            row = node(body,"row",r=r,ht=self.heights.get(r,20),customHeight=1)
            for c,(v,style,formula) in sorted(cells.items()):
                stripe = r>6 and not r%2 and style+"-" in IDS
                cell = node(row,"c",r=col(c)+str(r),s=IDS[style+"-" if stripe else style])
                if formula:
                    node(cell,"f").text = formula
                    if v is None or isinstance(v,str):
                        cell.set("t","str")
                    node(cell,"v").text = "" if v is None else str(v)
                elif isinstance(v,str):
                    cell.set("t","inlineStr")
                    node(node(cell,"is"),"t").text = v
                elif v is not None:
                    node(cell,"v").text = str(v)
        if self.filters:
            node(root,"autoFilter",ref=self.filters)
        if self.merges:
            merged = node(root,"mergeCells",count=len(self.merges))
            for ref in self.merges:
                node(merged,"mergeCell",ref=ref)
        for i,(ref,condition) in enumerate(self.alerts,1):
            cf = node(root,"conditionalFormatting",sqref=ref)
            node(node(cf,"cfRule",type="expression",priority=i,dxfId=0),"formula").text = condition
        if self.links:
            hyperlinks = node(root,"hyperlinks")
            for ref,url,internal in self.links:
                link = node(hyperlinks,"hyperlink",ref=ref)
                if internal:
                    link.set("location",url)
                else:
                    link.set("r:id",relation(self.rels,"hyperlink",url,True))
        node(root,"pageMargins",left=".25",right=".25",top=".4",bottom=".4",header=".2",footer=".2")
        node(root,"pageSetup",paperSize=8,orientation="landscape",fitToWidth=1,fitToHeight=0)
        node(node(root,"headerFooter"),"oddFooter").text = "&LHK IPO Monitor  /  &A&R&P / &N"
        if self.charts:
            rid = relation(self.rels,"drawing",f"../drawings/drawing{index}.xml")
            node(root,"drawing",**{"r:id":rid})
        return root


def chart(sheet,start,end,series):
    """Reference actual cells. Missing points are gaps in the chart cache."""
    root = ET.Element("c:chartSpace",{"xmlns:c":DRAW+"chart","xmlns:a":DRAW+"main"})
    body = node(root,"c:chart")
    plot = node(body,"c:plotArea")
    line = node(plot,"c:lineChart")
    node(line,"c:grouping",val="standard")
    def fill(parent,kind,c):
        is_text = kind=="cat"
        ref = node(parent,"c:strRef" if is_text else "c:numRef")
        node(ref,"c:f").text = "'%s'!$%s$%s:$%s$%s"%(sheet.name,col(c),start,col(c),end)
        cache = node(ref,"c:strCache" if is_text else "c:numCache")
        if not is_text:
            node(cache,"c:formatCode").text = "General"
        node(cache,"c:ptCount",val=end-start+1)
        for r in range(start,end+1):
            v = sheet.rows[r].get(c,(None,))[0]
            if v is not None:
                node(node(cache,"c:pt",idx=r-start),"c:v").text = str(v)
    for i,(label,x,y,color) in enumerate(series):
        ser = node(line,"c:ser")
        node(ser,"c:idx",val=i)
        node(ser,"c:order",val=i)
        node(node(ser,"c:tx"),"c:v").text = label
        pen = node(node(ser,"c:spPr"),"a:ln",w=29000)
        node(node(pen,"a:solidFill"),"a:srgbClr",val=color)
        if i in (1,2):
            node(pen,"a:prstDash",val="dash" if i==1 else "dot")
        node(node(ser,"c:marker"),"c:symbol",val="none")
        fill(node(ser,"c:cat"),"cat",x)
        fill(node(ser,"c:val"),"val",y)
        node(ser,"c:smooth",val=0)
    for i in (1,2):
        node(line,"c:axId",val=i)
    for i in (1,2):
        ax = node(plot,"c:catAx" if i==1 else "c:valAx")
        node(ax,"c:axId",val=i)
        scaling = node(ax,"c:scaling")
        node(scaling,"c:orientation",val="minMax")
        if i==2 and end-start>20:
            values = [sheet.rows[r][series[0][2]][0] for r in range(start,end+1)]
            node(scaling,"c:max",val=math.ceil(max(values)/5)*5+5)
            node(scaling,"c:min",val=max(0,math.floor(min(values)/5)*5-5))
        node(ax,"c:delete",val=0)
        node(ax,"c:axPos",val="b" if i==1 else "l")
        if i==2:
            node(ax,"c:majorGridlines")
            node(ax,"c:numFmt",formatCode="#,##0.0",sourceLinked=0)
        node(ax,"c:tickLblPos",val="nextTo")
        node(ax,"c:crossAx",val=3-i)
        node(ax,"c:crosses",val="autoZero")
        if i==1 and end-start>20:
            node(ax,"c:tickLblSkip",val=1)
    node(node(body,"c:legend"),"c:legendPos",val="b")
    node(body,"c:plotVisOnly",val=0)
    node(body,"c:dispBlanksAs",val="gap")
    return root


def save(path,sheets):
    """Only publish a closed ZIP. Concurrent exports cannot overwrite each other."""
    path.parent.mkdir(exist_ok=True,parents=True)
    types = ET.Element("Types",xmlns="http://schemas.openxmlformats.org/package/2006/content-types")
    node(types,"Default",Extension="rels",ContentType="application/vnd.openxmlformats-package.relationships+xml")
    node(types,"Default",Extension="xml",ContentType="application/xml")
    wb = ET.Element("workbook",xmlns=MAIN,**{"xmlns:r":REL})
    tabs = node(wb,"sheets")
    top = ET.Element("Relationships",xmlns=PKG)
    relation(top,"officeDocument","xl/workbook.xml")
    rels = ET.Element("Relationships",xmlns=PKG)
    with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
        staging = Path(tmp)/"book.xlsx"
        with ZipFile(staging,"w",compression=ZIP_DEFLATED) as z:
            def write(name,root,kind=None):
                if kind:
                    node(types,"Override",PartName="/"+name,
                         ContentType=f"application/vnd.openxmlformats-officedocument.{kind}+xml")
                z.writestr(name,ET.tostring(root,encoding="utf-8",xml_declaration=True))
            write("_rels/.rels",top)
            relation(rels,"styles","styles.xml")
            write("xl/styles.xml",STYLES,"spreadsheetml.styles")
            for i,s in enumerate(sheets,1):
                rid = relation(rels,"worksheet",f"worksheets/sheet{i}.xml")
                node(tabs,"sheet",name=s.name,sheetId=i,**{"r:id":rid})
                write(f"xl/worksheets/sheet{i}.xml",s.xml(i),"spreadsheetml.worksheet")
                if len(s.rels):
                    write(f"xl/worksheets/_rels/sheet{i}.xml.rels",s.rels)
                if s.charts:
                    drawing = ET.Element("xdr:wsDr",{"xmlns:xdr":DRAW+"spreadsheetDrawing",
                                                     "xmlns:a":DRAW+"main","xmlns:r":REL,"xmlns:c":DRAW+"chart"})
                    dr = ET.Element("Relationships",xmlns=PKG)
                    for j,(box,first,last,series) in enumerate(s.charts,1):
                        key = f"chart{i}_{j}.xml"
                        write("xl/charts/"+key,chart(s,first,last,series),"drawingml.chart")
                        rid = relation(dr,"chart","../charts/"+key)
                        anchor = node(drawing,"xdr:twoCellAnchor")
                        for side,(x,y) in zip(("from","to"),(box[:2],box[2:])):
                            mark = node(anchor,"xdr:"+side)
                            for tag,val in zip(("col","colOff","row","rowOff"),(x,0,y,0)):
                                node(mark,"xdr:"+tag).text = str(val)
                        frame = node(anchor,"xdr:graphicFrame",macro="")
                        nv = node(frame,"xdr:nvGraphicFramePr")
                        node(nv,"xdr:cNvPr",id=j,name=f"Trend {i}-{j}")
                        node(nv,"xdr:cNvGraphicFramePr")
                        trans = node(frame,"xdr:xfrm")
                        node(trans,"a:off",x=0,y=0)
                        node(trans,"a:ext",cx=0,cy=0)
                        data = node(node(frame,"a:graphic"),"a:graphicData",uri=DRAW+"chart")
                        node(data,"c:chart",**{"r:id":rid})
                        node(anchor,"xdr:clientData")
                    write(f"xl/drawings/drawing{i}.xml",drawing,"drawing")
                    write(f"xl/drawings/_rels/drawing{i}.xml.rels",dr)
            node(wb,"calcPr",calcId=191029,fullCalcOnLoad=1)
            write("xl/workbook.xml",wb,"spreadsheetml.sheet.main")
            write("xl/_rels/workbook.xml.rels",rels)
            write("[Content_Types].xml",types)
        os.link(staging,path)
