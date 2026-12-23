"""Symbolize host frame-pointer samples and JIT leaf PCs from the exact ELFs."""
from collections import Counter
from html import escape
from pathlib import Path
import json, subprocess
from build import OUT, LLVM, VARIANTS

def profile(name, mode):
    stem = OUT / (name+"-"+mode)
    lines = stem.with_suffix(".txt").read_text().splitlines()
    entries = [line.split()[1:] for line in lines if line.startswith("S ")]
    assert len(entries) == next(json.loads(line)["samples"] for line in lines if line.startswith("{"))
    addresses = sorted({addr for module,pc,*stack in entries if module!="jit"
                        for addr in (stack+([pc] if module==name else []))})
    symbols={}
    if addresses:
        data = "".join("0x"+addr+"\n" for addr in addresses)
        result = subprocess.check_output([LLVM/"llvm-addr2line.exe","-f","-e",OUT/name],input=data,text=True)
        symbols=dict(zip(addresses,result.splitlines()[::2]))
    stacks=Counter()
    leaves=Counter()
    for module,pc,*stack in entries:
        if module=="jit":
            leaf="JIT +0x"+pc+" "+stack[0]
            path=(leaf,)
        else:
            leaf=symbols[pc] if module==name else module
            path=tuple(symbols[a] for a in reversed(stack))+(leaf,)
        stacks[path]+=1
        leaves[leaf]+=1
    n=len(entries)
    print(stem.name,n,leaves.most_common(8))
    stem.with_suffix(".folded").write_text("".join(";".join(k)+f" {v}\n" for k,v in stacks.most_common()))
    depth=max(map(len,stacks))
    h=100+depth*28
    svg=[f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1120 {h}" width="1120" height="{h}">',
         '<style>text {font-family:monospace;fill:#142334;font-size:13px} g:hover rect{fill:#6dd5cc}</style>',
         '<rect width="100%" height="100%" fill="#faf9f5"/>',
         f'<text x="20" y="25" style="font-size:18px">{stem.name} / {n} SIGPROF samples</text>',
         '<text x="20" y="49">Host frame pointers where available. Translated code is shown as leaf PCs. Width = sample count.</text>']
    def draw(prefix,x,level):
        parts=Counter()
        for path,count in stacks.items():
            if path[:level]==prefix and len(path)>level:
                parts[path[level]]+=count
        y=h-62-level*28
        for label,k in parts.most_common():
            width=k*1080/n
            title=escape(f"{label} | {k} ({k/n:.1%})")
            color=("#f7be72","#f9a05a","#f5865f","#ee7557")[level%4]
            svg.append(f'<g><title>{title}</title><rect x="{x:.2f}" y="{y}" width="{max(.35,width-.7):.2f}" height="27" fill="{color}"/>')
            if width>32:
                shown=label+f" {k/n:.1%}"
                svg.append(f'<text x="{x+4:.2f}" y="{y+18}">{escape(shown[:int((width-8)/8)])}</text>')
            svg.append('</g>')
            draw(prefix+(label,),x,level+1)
            x+=width
    draw((),20,0)
    svg.append(f'<text x="20" y="{h-11}">MEIZU 21 / AArch64 / standalone / {mode} / sampled separately from timing</text></svg>')
    stem.with_suffix(".svg").write_text("\n".join(svg),encoding="utf8")

for name in VARIANTS:
    for mode in ("straight","memory"):
        profile(name,mode)
