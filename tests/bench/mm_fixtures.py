"""Portable synthetic attachments. No system fonts, image or Office dependencies."""
import struct
import zlib
import zipfile

# 5x7 bitmap capitals, one byte per row.
FONT = dict(zip("ABCDEFGHIJKLMNOPQRSTUVWXYZ", (
    "0e11111f111111","1e11111e11111e","0f10101010100f","1e11111111111e","1f10101e10101f",
    "1f10101e101010","0f10101311110f","1111111f111111","1f04040404041f","0702020212120c",
    "11121418141211","1010101010101f","111b1515111111","11191915131311","0e11111111110e",
    "1e11111e101010","0e11111115120d","1e11111e141211","0f10100e01011e","1f040404040404",
    "1111111111110e","11111111110a04","1111111515150a","11110a040a1111","11110a04040404",
    "1f01020408101f")))


def png(path, lines):
    width,height = 720,max(320,56*len(lines)+40)
    rows = [bytearray([245]*width) for _ in range(height)]
    if path.name=="login.png":
        for x,y,w,h in [(20,76,670,52),(20,132,670,52),(20,188,670,52)]:
            for i in range(y,y+h):
                rows[i][x:x+w] = bytes([155 if i in (y,y+h-1) else 210 if y==188 else 255])*w
                rows[i][x]=rows[i][x+w-1]=155
    for n,line in enumerate(lines):
        scale = 5 if n==0 else 4
        y = 32+56*n
        for j,char in enumerate(line):
            for i,mask in enumerate(bytes.fromhex(FONT.get(char,""))):
                for bit in range(5):
                    if mask & (16>>bit):
                        x = 30+(j*6+bit)*scale
                        for k in range(scale):
                            rows[y+i*scale+k][x:x+scale] = bytes([20])*scale
    def chunk(key, data):
        return struct.pack(">I",len(data))+key+data+struct.pack(">I",zlib.crc32(key+data))
    path.write_bytes(b"\x89PNG\r\n\x1a\n"+chunk(b"IHDR",struct.pack(">IIBBBBB",width,height,8,0,0,0,0))+
                     chunk(b"IDAT",zlib.compress(b"".join(b"\x00"+r for r in rows)))+chunk(b"IEND",b""))


def pdf(path):
    stream = b"BT /F 16 Tf 40 720 Td (Multi-agent collaboration latency optimization) Tj ET"
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>",b"<< /Type /Pages /Count 1 /Kids [3 0 R] >>",
               b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F 4 0 R >> >> /Contents 5 0 R >>",
               b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
               b"<< /Length %d >>\nstream\n"%len(stream)+stream+b"\nendstream"]
    data = b"%PDF-1.4\n"
    refs = b"xref\n0 6\n0000000000 65535 f \n"
    for i,obj in enumerate(objects,1):
        refs += b"%010d 00000 n \n"%len(data)
        data += b"%d 0 obj\n"%(i+1)+obj+b"\nendobj\n"
    path.write_bytes(data+refs+b"trailer << /Size 6 /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n"%len(data))


def workbook(path):
    prefix = "http://schemas.openxmlformats.org/"
    sheet = prefix+"spreadsheetml/2006/main"
    rel = prefix+"officeDocument/2006/relationships"
    with zipfile.ZipFile(path,"w") as z:
        z.writestr("[Content_Types].xml",f'<Types xmlns="{prefix}package/2006/content-types">'
                   '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                   '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
                   '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/></Types>')
        for name,target,kind in [("_rels/.rels","xl/workbook.xml","officeDocument"),
                                 ("xl/_rels/workbook.xml.rels","worksheets/sheet1.xml","worksheet")]:
            z.writestr(name,f'<Relationships xmlns="{prefix}package/2006/relationships"><Relationship Id="r1" Type="{rel}/{kind}" Target="{target}"/></Relationships>')
        z.writestr("xl/workbook.xml",f'<workbook xmlns="{sheet}" xmlns:r="{rel}"><sheets><sheet name="首屏性能" sheetId="1" r:id="r1"/></sheets></workbook>')
        z.writestr("xl/worksheets/sheet1.xml",f'<worksheet xmlns="{sheet}"><sheetData><row r="1"><c r="A1" t="inlineStr"><is><t>Template 渲染引擎首屏加载耗时</t></is></c><c r="B1"><v>0.18</v></c></row></sheetData></worksheet>')


def fixtures(folder):
    png(folder/"image1.png",["NETWORK ERROR","DNS LOOKUP FAILED","CANNOT RESOLVE HOST","CHECK DNS SETTINGS","RETRY"])
    png(folder/"image2.png",["PINNED CHATS","XD WORKSPACE","ARTICLE STRUCTURE","AI SKILL REVIEW","CODEX THREAD PROBLEM"])
    png(folder/"login.png",["SIGN IN","PHONE NUMBER","VERIFICATION CODE","SEND VERIFICATION CODE","LOG IN"])
    line = "生鲜冷链配送温控优化研究：控制运输温度波动，降低生鲜损耗。\n".encode()
    config = b'api_key = "sk-abcdefghijklmnopqrst"\n'
    data = line + config
    data += line*((25600-len(data))//len(line))
    (folder/"已粘贴的文本.txt").write_bytes(data.ljust(25600))
    end = "\r\nERROR: 签名失败，证书过期。Code signing failed: certificate expired.\r\n".encode("utf-16-le")
    block = ("INFO: packaging resources\r\n".ljust(512)).encode("utf-16-le")
    with (folder/"package.log").open("wb") as f:
        f.write(b"\xff\xfe")
        for _ in range(5*1024):
            f.write(block)
        f.seek(5*1024*1024-len(end))
        f.write(end)
        f.truncate()
    workbook(folder/"Template渲染引擎首屏性能优化方案.xlsx")
    for name in ("download (3).pdf","123 (1).pdf"):
        pdf(folder/name)
