#!/usr/bin/env python3
"""Parse the kicad-cli netlist and print nets (used by gen_sch verification and build_pcb)."""
import re, sys
def blocks(text, head):
    i=0
    while (i:=text.find(head,i))!=-1:
        j=i; depth=0; instr=False
        while True:
            c=text[j]
            if instr:
                if c=='"' and text[j-1]!='\\': instr=False
            elif c=='"': instr=True
            elif c=='(': depth+=1
            elif c==')':
                depth-=1
                if depth==0: break
            j+=1
        yield text[i:j+1]; i=j
def read_netlist(path):
    s=open(path,encoding="utf-8").read()
    netsblk=list(blocks(s,"\n\t(nets"))[0]
    nets={}
    for b in blocks(netsblk,"\n\t\t(net\n"):
        name=re.search(r'\(name "([^"]*)"',b).group(1)
        nodes=[(re.search(r'\(ref "([^"]*)"',n).group(1),re.search(r'\(pin "([^"]*)"',n).group(1)) for n in blocks(b,"(node\n")]
        nets[name]=nodes
    comps={}
    for b in blocks(s,"\n\t\t(comp\n"):
        ref=re.search(r'\(ref "([^"]*)"',b).group(1)
        fp=re.search(r'\(footprint "([^"]*)"',b); val=re.search(r'\(value "([^"]*)"',b)
        ts_all=re.findall(r'\(tstamps "([^"]*)"',b); ts=ts_all[-1] if ts_all else ""; dnp="(dnp" in b or '(property\n\t\t\t\t(name "dnp")' in b
        fields={}
        for fb in blocks(b,"(field\n"):
            fm=re.search(r'\(name "([^"]*)"\)\s*"((?:[^"\\]|\\.)*)"',fb)
            if fm: fields[fm.group(1)]=fm.group(2)
        comps[ref]=dict(fp=fp.group(1) if fp else "", value=val.group(1) if val else "", tstamp=ts, dnp=dnp, fields=fields, nobom="exclude_from_bom" in b)
    return nets, comps
if __name__=="__main__":
    nets,comps=read_netlist(sys.argv[1])
    print(len(nets),"nets,",len(comps),"components")
    for n in sorted(nets):
        if not n.startswith("unconnected"):
            print(f"{n:22s} {len(nets[n]):2d}  "+" ".join(f"{r}.{p}" for r,p in nets[n]))
    print("A1 pins used:", sorted(int(p) for n in nets.values() for r,p in n if r=="A1" and not n[0][0].startswith("unconnected")))
    print("single-node nets:", [n for n,v in nets.items() if len(v)==1 and not n.startswith("unconnected")])
    print("no footprint:", [r for r,c in comps.items() if not c["fp"] and not r.startswith("#")])
