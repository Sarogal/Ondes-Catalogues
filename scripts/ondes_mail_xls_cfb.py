"""Restrictive CFB v3 Workbook extraction and linked BIFF8 preflight.

Synthetic research only. No native office reader, arbitrary OLE traversal,
files on disk, network, formula evaluation or public event output.
The accepted directory has exactly one Workbook stream under Root Entry.
This is a deliberately narrow profile, not a general CFB implementation.
"""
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
    root_start,root_size=directory_entry(directory[:128],"Root Entry",5,1)
    stream_start,stream_size=directory_entry(directory[128:256],"Workbook",2,FREE)
    require(not any(directory[256:]),"xls_cfb_extra_directory")
    require(stream_size>0,"xls_cfb_stream_size")
    if stream_size>=CUTOFF:
        require(root_start==END and root_size==0 and mini_count==0 and
                mini_start==END,"xls_cfb_unexpected_ministream")
        raw=read_sectors(chain(stream_start,allocation,count,claimed,
                               expected=ceildiv(stream_size,SECTOR)))
        require(not any(raw[stream_size:]),"xls_cfb_stream_padding")
        result=raw[:stream_size]
        storage="regular"
    else:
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
        ids=chain(stream_start,mini_allocation,mini_sectors,mini_claimed,
                  expected=ceildiv(stream_size,MINI))
        raw=b"".join(root[i*MINI:(i+1)*MINI] for i in ids)
        require(not any(raw[stream_size:]),"xls_cfb_stream_padding")
        for i in range(mini_sectors):
            if i not in mini_claimed:
                require(mini_allocation[i]==FREE and
                        not any(root[i*MINI:(i+1)*MINI]),"xls_cfb_orphan_minisector")
        result=raw[:stream_size]
        storage="mini"
    # No extra streams, allocated-but-unreachable sectors or concealed bytes
    # in free sectors are allowed in this intentionally narrow profile.
    for i in range(count):
        if i not in claimed:
            require(allocation[i]==FREE and not any(sector(i)),
                    "xls_cfb_orphan_sector")
    return result,storage


def preflight(body):
    """Bind the CFB graph and BIFF boundaries to the same immutable bytes."""
    stream,storage=workbook_bytes(body)
    facts=gate.stream_preflight(stream)
    return {**facts,"format":"xls","cfbVersion":3,"storage":storage,
            "workbookBytes":len(stream),"containerPreflightOnly":True,
            "publicationAllowed":False}
