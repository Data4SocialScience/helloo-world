#!/usr/bin/env python3
"""Regenerate the acceptance-criteria register (build-order.md §5) from the flows and flow-traceability.md.

Run from the package root:
    python3 tools/generate_register.py           # check: exit 1 if build-order.md has drifted
    python3 tools/generate_register.py --write   # rewrite the register table in build-order.md
Standard library only. The task and verification-method rules below are heuristics; review any change they make.
"""
import re,glob,os,sys
# Windows fix (change log 2026-11-19): read and write UTF-8 regardless of the system code page
if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
root=os.path.join(os.path.dirname(os.path.abspath(__file__)),'..')+os.sep
flows={n:open(root+f'flows/F0{n}.md',encoding='utf-8').read() for n in range(1,8)}
trace=open(root+'flow-traceability.md',encoding='utf-8').read()
readme=open(root+'flows/README.md',encoding='utf-8').read()

# ---- ACs
acs=[]
for n,t in flows.items():
    for m in re.finditer(r'^\| (F0\d-AC\d+) \| ([^|]+) \| (.+) \|$',t,re.M):
        acs.append((m.group(1),m.group(2).strip(),m.group(3).strip()))
ax=re.findall(r'^\| (AX-\d\d) \| (.+) \|$',readme,re.M)

# ---- requirement inverse map from traceability §1 and §3
def expand(cell):
    ids=set()
    for m in re.finditer(r'(F0\d)-AC(\d+)(?:–AC(\d+))?',cell):
        f,a,b=m.group(1),int(m.group(2)),m.group(3)
        rng=range(a,(int(b) if b else a)+1)
        for i in rng: ids.add(f'{f}-AC{i:02d}')
    # bare "ACnn" after a flow prefix in same cell: "F02-AC01, AC03, AC44"
    cur=None
    for tok in re.split(r'[;,]',cell):
        tok=tok.strip()
        m=re.match(r'(F0\d)-AC(\d+)',tok)
        if m: cur=m.group(1); continue
        m=re.match(r'AC(\d+)(?:–AC(\d+))?\b',tok)  # R4: tolerate trailing '(R4)' annotations
        if m and cur:
            a=int(m.group(1)); b=int(m.group(2)) if m.group(2) else a
            for i in range(a,b+1): ids.add(f'{cur}-AC{i:02d}')
    return ids
req={}
sec1=trace.split('## 2.')[0]
for m in re.finditer(r'^\| (R\d+) \| [^|]+ \| [^|]+ \| (.+) \|$',sec1,re.M):
    for a in expand(m.group(2)): req.setdefault(a,[]).append(m.group(1))
for a in expand('F02-AC37, AC38, AC39; F03-AC18'): req.setdefault(a,[]).append('Logging blocker (TD §6)')
sec2=trace.split('## 2.')[1].split('## 3.')[0]
feat={}
for m in re.finditer(r'^\| ([^|]+) \| [^|]+ \| (.+) \|$',sec2,re.M):
    if m.group(1).strip() in ('Feature','---'): continue
    for a in expand(m.group(2)): feat.setdefault(a,[]).append('Boundary: '+m.group(1).strip())
intent=trace.split('### BP §7 intent table')[1].split('## 4.')[0]
for m in re.finditer(r'^\| ([^|]+) \| [^|]+ \| (.+) \|$',intent,re.M):
    if m.group(1).strip() in ('Intent','---'): continue
    for a in expand(m.group(2)): feat.setdefault(a,[]).append('BP §7 intent: '+m.group(1).strip())
sec3=trace.split('## 3.')[1].split('### BP')[0]
rule={}
for m in re.finditer(r'^\| ([^|]+) \| ([^|]+) \| [^|]+ \| (.+) \|$',sec3,re.M):
    if m.group(1).strip() in ('Rule','---'): continue
    for a in expand(m.group(3)): rule.setdefault(a,[]).append(m.group(1).strip())

# ---- step-level decision deps from each flow's open-dependencies table
stepdeps={}
for n,t in flows.items():
    part=t.split('Open dependencies')[-1]
    for m in re.finditer(r'^\| ([^|]+) \| ([^|]+) \|$',part,re.M):
        ds=re.findall(r'D\d\d',m.group(1)); 
        if not ds: continue
        for s in re.findall(r'\b(?:S|A|X|H)\d{2}\b',m.group(2)):
            stepdeps.setdefault(f'F0{n}-{s}',set()).update(ds)

# ---- task mapping
def task(ac,steps,text):
    f=ac[:3]; ss=set(steps)
    if f=='F01':
        if ac in('F01-AC05','F01-AC07'): return 'T14'
        if ac=='F01-AC12': return 'T6 + T1'
        return 'T3'
    if f=='F02':
        n=int(ac.split('AC')[1])
        if n in (18,31,33): return 'T10'  # 31 Dec 2026: need plans
        if n in (37,38,39): return 'T5 + T9'
        if n in (60,61,70,71,72): return 'T6 + T9'  # R4: delivery gate, CR-28, output-check rows, urgent follow-up
        if n in (62,63,64,65,66): return 'T6'  # R4: fast-path persistence (SR-17 §7)
        if n in (74,75,76,77): return 'T6'  # R5: pending rule, consent snapshot
        if n in (78,79): return 'T6 + T9'  # R5: multi-tab and reconnect display
        if n in (44,45,49): return 'T6 + T9'
        if n in (1,2,3,47,50,51,52,53): return 'T6 + T9' if n in (47,50) else 'T6'
        if ss & {'S07','S08','S09','S10','X05','X06','X07','X08','X09','X10','X13','A17','A18','A19','A24'}: return 'T8'
        if ss & {'A12','A13','A14'}: return 'T8'
        return 'T9'
    if f=='F03':
        if int(ac.split('AC')[1]) in (44,45,46,47): return 'T1 + T6'  # R6: configuration contract, single process, volume reset
        if 'A09' in ss: return 'T12'
        if ss & {'S13','S14'}: return 'T14 + T6'
        if ss & {'S09','S10','S11','A08'}: return 'T8'
        return 'T6'
    if f=='F04': return 'T10'
    if f=='F05': return 'T11'
    if f=='F06':
        if ss & {'S05','S06','A03','A05'} and not ss & {'S08'}: return 'T11 + T13'
        return 'T13'
    if f=='F07':
        if ac in ('F07-AC17','F07-AC22','F07-AC23'): return 'T4 + T1'
        if ac=='F07-AC02': return 'T2'
        return 'T4'
slice_of={'T1':'S0','T2':'S0','T3':'S1','T4':'S1','T5':'S1','T6':'S1','T9':'S1','T7':'S2','T8':'S2','T10':'S2','T11':'S2','T13':'S3','T14':'S3','T12':'S4'}
S1_T8={'F02-AC07','F02-AC08','F02-AC09','F02-AC10','F02-AC25','F02-AC59'}
def first_slice(ac,t):
    ts=[x.strip() for x in t.split('+')]
    s=max(slice_of[x] for x in ts)
    if ac in S1_T8: s='S1'
    return s
def method(text):
    tl=text.lower()
    if 'canary' in tl: return 'Log-scan test with canaries under fault injection'
    if re.search(r'process is stopped|process stopped',tl): return 'Fault-injection integration test (process stop at a test hook, then restart)'
    if re.search(r'when the process starts|second process',tl): return 'Startup integration test (configuration and process layout varied per run)'
    if 'restored from the queue' in tl: return 'Queue replay integration test (fault injection, restart, controlled database state)'
    if 'test hook' in tl: return 'Concurrency integration test (controlled interleaving through test hooks)'
    if re.search(r'gated_at|family_safety_mark',tl): return 'Client test with two tabs and a forced reconnect, plus API contract test'
    if 'instrumented' in tl: return 'Instrumented ordering test (event timestamps on epoch raise, first byte, fence write)'
    if re.search(r'the client shows|client is told|held on the client',tl): return 'Client test with controlled response order, plus API contract test'
    if re.search(r'queue is replayed|queued concern|when replayed|unreplayed',tl): return 'Queue replay integration test (fault injection, restart, controlled database state)'
    if re.search(r'epoch|delivery gate|run concurrently|concurrently',tl): return 'Concurrency integration test (two database sessions, controlled interleaving)'
    if re.search(r'restor',tl): return 'Restore rehearsal, scripted and recorded'
    if re.search(r'release gate|test set',tl): return 'Release-gate check in the evaluation harness'
    if re.search(r'simultaneous|while a worker|holds a shared|lease|crash|stall|two tabs|lost its lease|immediately afterwards|during generation|sheet is open|while the sheet|before the commit|after composition|is processing|while it was processing|when both complete|holds the slot|resumes|takeover|is being composed|withdrawal starts',tl): return 'Concurrency integration test (two database sessions, controlled interleaving)'
    if re.search(r'unreachable|unavailable|fails to save|cannot be written|commit failure|times out|malformed|exception',tl): return 'Fault-injection integration test'
    if re.search(r'production build|the build|bundle|service starts|import|export',tl): return 'Build and startup pipeline test'
    if re.search(r'database refuses|staff endpoint|response is 403',tl): return 'Database role and row-level-security test'
    if re.search(r'is rendered|description|visible|screen',tl): return 'Component test with API contract test'
    return 'Deterministic orchestration test (FakeLLM, test database)'

rows=[]
for ac,stepcol,text in acs:
    steps=re.findall(r'\b(?:S|A|X|H)\d{2}\b',stepcol)
    t=task(ac,steps,text)
    r=req.get(ac) or [f'Rule: {x}' for x in rule.get(ac,[])][:1] or feat.get(ac,[])[:1] or ['—']
    deps=set(re.findall(r'D\d\d',text))
    for s in steps: deps |= stepdeps.get(f'{ac[:3]}-{s}',set())
    rows.append((ac,', '.join(sorted(set(r))),t,first_slice(ac,t),', '.join(sorted(deps)) or '—',method(text),'specified'))
for axid,crit in ax:
    rows.append((axid,'SR-23','T3, T9, T10, T11, T4 (UI)','S2','D45','Automated accessibility checks plus a manual keyboard and screen-reader pass','specified'))

table='\n'.join(f'| {a} | {b} | {c} | {d} | {e} | {f} | {g} |' for a,b,c,d,e,f,g in rows)
norreq=[r[0] for r in rows if r[1]=='—']
counts={}
for r in rows: counts[r[3]]=counts.get(r[3],0)+1
bo_path=root+'build-order.md'
bo=open(bo_path,encoding='utf-8').read()
hdr='| Criterion | Requirement | Task | First slice | Depends on | Verification | Status |\n|---|---|---|---|---|---|---|\n'
assert bo.count(hdr)==1, 'register header not found in build-order.md'
head=bo.split(hdr)[0]+hdr
new=head+table+'\n'
print(len(rows),'rows; no requirement mapped:',norreq or 'none')
print('per slice',dict(sorted(counts.items())))
if '--write' in sys.argv:
    open(bo_path,'w',encoding='utf-8',newline='\n').write(new); print('build-order.md register rewritten')
elif bo!=new:
    print('DRIFT: build-order.md register differs from the generated one; run with --write and review the diff'); sys.exit(1)
else:
    print('build-order.md register matches the flows and traceability')
