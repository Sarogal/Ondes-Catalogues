"""Restrictive CFB v3 Workbook extraction and linked BIFF8 preflight.

Synthetic research only. No native office reader, arbitrary OLE traversal,
files on disk, network, formula evaluation or public event output.
The accepted directories are the minimal Workbook profile or the narrow
LibreOffice 0x003b profile with four exact passive auxiliary streams.
This is a deliberately narrow profile, not a general CFB implementation.
"""
import hashlib
import struct

from scripts import ondes_mail_xls_preflight as gate

FREE=gate.FREE
END=gate.END
FAT=0xfffffffd
SECTOR=512
MINI=64
CUTOFF=4096
MAX_DIRECTORY_SECTORS=4


def require(ok,reason="xls_cfb_graph"):
    gate.require(ok,reason)


def ceildiv(n,d):
    return (n+d-1)//d


def chain(start,allocation,limit,claimed,expected=None,max_length=None):
    """Claim disjoint sectors; every edge and terminal must be valid."""
    if expected==0:
        require(start==END,"xls_cfb_chain_length")
        return []
    out=[]
    while start!=END:
        require(0<=start<limit,"xls_cfb_sector")
        require(start not in claimed,"xls_cfb_sector_overlap")
        require(len(out)<limit and (expected is None or len(out)<expected) and
                (max_length is None or len(out)<max_length),"xls_cfb_chain_length")
        claimed.add(start)
        out.append(start)
        start=allocation[start]
    require(bool(out) and (expected is None or len(out)==expected),
            "xls_cfb_chain_length")
    return out


def directory_entry(raw,name,kind,child):
    expected=(name+"\x00").encode("utf-16-le")
    length,object_type,color,left,right,actual_child=struct.unpack_from("<HBBIII",raw,64)
    require(length==len(expected) and raw[:length]==expected and
            not any(raw[length:64]),"xls_cfb_directory_name")
    require(object_type==kind and color==1 and left==right==FREE and
            actual_child==child,"xls_cfb_directory_tree")
    require(not any(raw[80:100]),"xls_cfb_directory_metadata")
    start,size=struct.unpack_from("<IQ",raw,116)
    require(size<=gate.MAX_BYTES,"xls_cfb_stream_size")
    return start,size


# LibreOffice 25.2.3.2 uses a distinct CFB minor version and
# emits these exact passive streams for the synthetic CSV export.
# They are not parsed as OLE objects or used as event evidence.
LO_AUX=(
    ("\x01CompObj",73,"3b782f2ba4979fe212fc7bb0a985de42c31212a1802b70acf9d274116612476d",3,FREE),
    ("\x01Ole",20,"c36c8a4b7dee703b9ce6e288032033b718feef01ca283cfaa4332a8334b2adf3",FREE,FREE),
    ("\x05SummaryInformation",172,"47cd783c91e1c0fc90d0b8784808dde8909a0a7c5bc39cec391c47f031b8e37e",FREE,5),
    ("\x05DocumentSummaryInformation",116,"4bf70144f3e3f0b611e4aba0e93ceb37fd05a81a852137e1bf7b1f021a545c80",FREE,FREE),
)
LO_CLSID=bytes.fromhex("1008020000000000c000000000000046")
LO_FREE_DIRECTORY="336d2487cad285ec88c1293ed6a2d36af7fa23366b302c3465c8b3df1a9210be"


def lo_entry(raw,name,kind,left,right,child,clsid=b"\x00"*16):
    # All fields other than start/size must match the observed topology.
    expected=bytearray(116)
    label=(name+"\x00").encode("utf-16-le") if name else b""
    expected[:len(label)]=label
    struct.pack_into("<HBBIII",expected,64,len(label),kind,0,left,right,child)
    expected[80:96]=clsid
    require(len(raw)==128 and raw[:116]==expected,"xls_cfb_lo_directory")
    start,size=struct.unpack_from("<IQ",raw,116)
    require(size<=gate.MAX_BYTES,"xls_cfb_stream_size")
    return start,size


def lo_directory(directory):
    require(len(directory)==1024,"xls_cfb_lo_directory")
    root=lo_entry(directory[:128],"Root Entry",5,FREE,FREE,1,LO_CLSID)
    workbook=lo_entry(directory[128:256],"Workbook",2,2,4,FREE)
    extras=[]
    for index,(name,size,digest,left,right) in enumerate(LO_AUX,2):
        start,actual=lo_entry(directory[index*128:(index+1)*128],
                              name,2,left,right,FREE)
        require(actual==size,"xls_cfb_lo_aux")
        extras.append((start,size,digest))
    for index in (6,7):
        require(lo_entry(directory[index*128:(index+1)*128],"",0,
                         FREE,FREE,FREE)==(END,0),"xls_cfb_lo_directory")
    return root,workbook,extras


def workbook_bytes(body):
    """Private internal extraction; the caller must never log or persist bytes."""
    facts=gate.header_preflight(body)
    count=facts["sectorCount"]
    fat_count,dir_start=struct.unpack_from("<2I",body,44)
    mini_start,mini_count=struct.unpack_from("<2I",body,60)
    fat_ids=struct.unpack_from("<109I",body,76)[:fat_count]
    def sector(i):
        require(0<=i<count,"xls_cfb_sector")
        offset=(i+1)*SECTOR
        return body[offset:offset+SECTOR]
    def read_sectors(ids):
        return b"".join(sector(i) for i in ids)
    fat_raw=read_sectors(fat_ids)
    allocation=struct.unpack("<"+"I"*(len(fat_raw)//4),fat_raw)
    require(all(x==FREE for x in allocation[count:]),"xls_cfb_fat_padding")
    require(all(allocation[i]==FAT for i in fat_ids),"xls_cfb_fat_marker")
    require(all(x in {FREE,END,FAT} or x<count for x in allocation[:count]),
            "xls_cfb_fat_marker")
    require({i for i in range(count) if allocation[i]==FAT}==set(fat_ids),
            "xls_cfb_fat_marker")
    claimed=set(fat_ids)
    directory=read_sectors(chain(dir_start,allocation,count,claimed,
                                 max_length=MAX_DIRECTORY_SECTORS))
    lo=struct.unpack_from("<H",body,24)[0]==0x003b
    extras=[]
    if lo:
        (root_start,root_size),(stream_start,stream_size),extras=lo_directory(directory)
    else:
        root_start,root_size=directory_entry(directory[:128],"Root Entry",5,1)
        stream_start,stream_size=directory_entry(directory[128:256],"Workbook",2,FREE)
        require(not any(directory[256:]),"xls_cfb_extra_directory")
    require(stream_size>0,"xls_cfb_stream_size")
    if stream_size>=CUTOFF:
        if lo:
            # Calc moves Workbook into the regular FAT when it reaches
            # 4096 bytes. Only the four exact passive auxiliary streams
            # remain in one 512-byte mini-stream with one mini-FAT sector.
            require(root_size==SECTOR and mini_count==1,
                    "xls_cfb_lo_directory")
        else:
            require(root_start==END and root_size==0 and mini_count==0 and
                    mini_start==END,"xls_cfb_unexpected_ministream")
        raw=read_sectors(chain(stream_start,allocation,count,claimed,
                               expected=ceildiv(stream_size,SECTOR)))
        require(not any(raw[stream_size:]),"xls_cfb_stream_padding")
        result=raw[:stream_size]
        storage="regular"
    if stream_size<CUTOFF or lo:
        require(root_size>0 and root_size%MINI==0 and mini_count>0,
                "xls_cfb_ministream")
        root=read_sectors(chain(root_start,allocation,count,claimed,
                                expected=ceildiv(root_size,SECTOR)))
        require(not any(root[root_size:]),"xls_cfb_stream_padding")
        root=root[:root_size]
        mini_raw=read_sectors(chain(mini_start,allocation,count,claimed,
                                    expected=mini_count))
        mini_allocation=struct.unpack("<"+"I"*(len(mini_raw)//4),mini_raw)
        mini_sectors=root_size//MINI
        require(mini_sectors<=len(mini_allocation) and
                all(x==FREE for x in mini_allocation[mini_sectors:]),
                "xls_cfb_minifat_padding")
        mini_claimed=set()
        if stream_size<CUTOFF:
            ids=chain(stream_start,mini_allocation,mini_sectors,mini_claimed,
                      expected=ceildiv(stream_size,MINI))
            raw=b"".join(root[i*MINI:(i+1)*MINI] for i in ids)
            require(not any(raw[stream_size:]),"xls_cfb_stream_padding")
            result=raw[:stream_size]
            storage="mini"
        for start,size,digest in extras:
            ids=chain(start,mini_allocation,mini_sectors,mini_claimed,
                      expected=ceildiv(size,MINI))
            auxiliary=b"".join(root[i*MINI:(i+1)*MINI] for i in ids)
            require(not any(auxiliary[size:]) and
                    hashlib.sha256(auxiliary[:size]).hexdigest()==digest,
                    "xls_cfb_lo_aux")
        for i in range(mini_sectors):
            if i not in mini_claimed:
                require(mini_allocation[i]==FREE and
                        not any(root[i*MINI:(i+1)*MINI]),"xls_cfb_orphan_minisector")
    # No extra streams, allocated-but-unreachable sectors or concealed bytes
    # in free sectors are allowed in this intentionally narrow profile.
    legacy_free=0
    for i in range(count):
        if i not in claimed:
            require(allocation[i]==FREE,"xls_cfb_orphan_sector")
            raw=sector(i)
            if any(raw):
                # Calc leaves one exact empty directory template in a free
                # sector. Never follow it. No arbitrary nonzero slack.
                require(lo and legacy_free==0 and
                        hashlib.sha256(raw).hexdigest()==LO_FREE_DIRECTORY,
                        "xls_cfb_orphan_sector")
                legacy_free+=1
    return result,storage


def preflight(body):
    """Bind the CFB graph and BIFF boundaries to the same immutable bytes."""
    stream,storage=workbook_bytes(body)
    facts=gate.stream_preflight(stream)
    return {**facts,"format":"xls","cfbVersion":3,"storage":storage,
            "workbookBytes":len(stream),"containerPreflightOnly":True,
            "publicationAllowed":False}
