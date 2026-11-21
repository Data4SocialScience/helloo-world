#!/usr/bin/env python3
"""Structural validation for the Parenting Companion flow package.

Run from anywhere:
    python3 tools/validate_package.py
Standard library only. Reads the package; writes nothing.

Exit code 0 when every HARD check passes, 1 otherwise. REVIEW items are printed
for a human to read and never change the exit code.

What this proves: references resolve, files and anchors exist, IDs are defined
once, the register matches the criteria, stale wording is absent, and each
Revision 4 finding is linked to criteria that exist. What it does not prove:
that any specified behaviour is correct or has been implemented. It executes
no product code.
"""
import os
import re
import subprocess
import sys

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
os.chdir(ROOT)
# Windows fix (change log 2026-11-19): UTF-8 output, and '/' in every package path
if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')


def posix(path):
    return path.replace(os.sep, '/')


REQUIRED = [
    'README.md', 'decisions.md', 'flow-audit.md', 'flow-fixtures.md',
    'flow-traceability.md', 'build-order.md', 'verification.md',
    'flows/README.md', 'flows/F01.md', 'flows/F02.md', 'flows/F03.md',
    'flows/F04.md', 'flows/F05.md', 'flows/F06.md', 'flows/F07.md',
    'tools/validate_package.py', 'tools/generate_register.py',
]
REVISION = 'Revision 6'

# Revision 4 findings -> criteria that must exist (flow-audit §0)
FINDINGS = {
    'F1 safety ordering': ['F02-AC60', 'F02-AC61', 'F03-AC29', 'F03-AC34'],
    'F2 fast-path persistence': ['F02-AC62', 'F02-AC63', 'F02-AC64', 'F02-AC65', 'F02-AC66'],
    'F3 queue replay': ['F03-AC20', 'F03-AC30', 'F03-AC31', 'F03-AC32', 'F03-AC33', 'F03-AC35'],
    'F4 replay eligibility': ['F02-AC67', 'F02-AC68', 'F02-AC69'],
    'F5 plan acceptance': ['F04-AC40', 'F04-AC41', 'F04-AC42', 'F04-AC43', 'F04-AC47'],
    'F6 output checks': ['F02-AC57', 'F02-AC70', 'F02-AC71'],
    'F8 adverse reports': ['F04-AC44', 'F04-AC45', 'F07-AC25'],
    'E1 A7 takeover': ['F02-AC73'],
    'E2 observation amendment': ['F04-AC31', 'F04-AC46'],
    'E3 urgent follow-up': ['F02-AC72'],
    # Revision 5 issues (flow-audit §0a)
    'R5-1a pending safety record': ['F02-AC74', 'F03-AC42', 'F03-AC43'],
    'R5-1b crash before persistence': ['F03-AC36', 'F03-AC37'],
    'R5-2 consent snapshot': ['F02-AC75', 'F02-AC76', 'F02-AC77'],
    'R5-3 retention, deletion, active state': ['F03-AC35', 'F03-AC39', 'F03-AC40', 'F03-AC41', 'F06-AC20'],
    'R5-4 plan confirmation point': ['F04-AC41', 'F04-AC42', 'F04-AC47', 'F04-AC48', 'F04-AC49'],
    'R5-5 ordering, no queued resolutions': ['F03-AC31', 'F03-AC38'],
    'R5-S2 multi-tab and reconnect': ['F02-AC78', 'F02-AC79'],
}
R5_DECISIONS = ['D47', 'D48', 'D49']
FINDINGS.update({
    # Revision 6 requests (flow-audit §0b)
    'R6-2 D47 signal is not recovery': ['F03-AC37'],
    'R6-3 queue lifecycle and permanent loss': ['F03-AC47', 'F03-AC48', 'F03-AC49'],
    'R6-4 plan interleavings': ['F04-AC48', 'F04-AC50', 'F04-AC51', 'F04-AC52', 'F04-AC53', 'F04-AC54'],
    'R6-5 configuration and single process': ['F03-AC44', 'F03-AC45', 'F03-AC46'],
})
SAFETY_DECISIONS = ['D46', 'D47', 'D48', 'D49']
SECTION_3B_ROWS = ['Exact guarantee if approved', 'Remaining failure window', 'Affected data', 'Alternatives',
                   'Recommendation', 'Required reviewers', 'Status']
R4_FIXTURES = [f'FX{i}' for i in range(60, 92)]  # Revision 4, 5 and 6

# Wording removed in Revision 4. Each must not appear anywhere, except where a
# line explicitly records its removal (decisions change log).
STALE = [
    ('blanket stricter-default permission', r'keeps its stricter default|or its strict default kept'),
    ('bundle exemption restated outside SR-20 §5', r'Bundle: documented exemption'),
    ('pending D37 exemption treated as granted', r'are exempt from runtime output (check|assessment)(?!.*(pending|until|if approved|Approve D37))'),
    ('composer disabled while pending', r'(?i)composer (is )?disabled|disables? the composer'),
    ('version mismatch discards a concern', r'(?i)stored as history and the conversation tier is not changed'),
    ('Revision 3 "residual window accepted"', r'accepted, not hidden|window is accepted'),
    # Revision 5
    ('queue age as alert only', r'not a deletion rule|never drops? an unreplayed concern by age|[Nn]othing is dropped (by age|for being old)'),
    ('append order claimed as detection order', r'append order equals detection order'),
    ('K10 delivers before invalidation', r'Deliver first, then'),
    ('resolutions written to the queue', r'`resolution`, `lowering`|queued resolution(?! is)|resolution recorded while the database was down'),
    ('fast path reads consent after delivery', r'storage mode is read now'),
    ('late replay applied in full', r'applied in full, flagged'),
    # Revision 6
    ('plan on hold reported as not saved', r'refus(es|ing) the confirmation to the parent|returns A24, never|parent sees the refusal|the A24 refusal, not "Saved"'),
    ('alert described as detection or recovery', r'Detection: an unclean-shutdown|alert recovers (?!nothing)'),
]
# Dispositions in flow-audit before §1 quote the wording they correct, and the
# Revision 4 record (§0) is history superseded by §0a; both are exempt.
HISTORY_EXEMPT = ('flow-audit.md', '## 1.')

hard, review = [], []


def fail(name, detail):
    hard.append((name, detail))


def note(name, detail):
    review.append((name, detail))


# ---------- 1. file tree
missing = [p for p in REQUIRED if not os.path.isfile(p)]
if missing:
    fail('Required files missing', missing)
    print('Cannot continue without the required files:', missing)
    sys.exit(1)
md_files = sorted(p for p in REQUIRED if p.endswith('.md'))
extra = sorted(
    posix(os.path.relpath(os.path.join(d, f), ROOT))
    for d, _, fs in os.walk(ROOT) for f in fs
    if f.endswith('.md') and posix(os.path.relpath(os.path.join(d, f), ROOT)) not in md_files
)
if extra:
    note('Markdown files outside the advertised tree', extra)

T = {f: open(f, encoding='utf-8').read() for f in md_files}
ALL = '\n'.join(T.values())

# ---------- 2. definitions
steps = set()
dup_steps = []
for f in md_files:
    if not f.startswith('flows/F'):
        continue
    for m in re.finditer(r'^\| (F0\d-(?:S|A|X|AC)\d+) \|', T[f], re.M):
        if m.group(1) in steps:
            dup_steps.append(m.group(1))
        steps.add(m.group(1))
if dup_steps:
    fail('Step or criterion IDs defined twice', sorted(set(dup_steps)))
acs = {s for s in steps if '-AC' in s}

dec = T['decisions.md']
D = set(re.findall(r'^\*\*(D\d\d) —', dec, re.M)) | set(re.findall(r'^\| (D\d\d) \|', dec, re.M))
Copen = set(re.findall(r'^\| (C\d\d) \|', dec, re.M))
Cclosed = set()
m = re.search(r'^(C\d\d(?:–C\d\d)?(?:, C\d\d(?:–C\d\d)?)*):', dec, re.M)
if m:
    for part in m.group(1).split(','):
        part = part.strip()
        if '–' in part:
            a, b = part.split('–')
            Cclosed |= {f'C{i:02d}' for i in range(int(a[1:]), int(b[1:]) + 1)}
        else:
            Cclosed.add(part)
C = Copen | Cclosed
rd = T['flows/README.md']
SR = set(re.findall(r'^### (SR-\d\d)', rd, re.M))
CRDR = set(re.findall(r'^\| ((?:CR|DR)-\d\d) \|', rd, re.M))
AX = set(re.findall(r'^\| (AX-\d\d) \|', rd, re.M))
G = set(re.findall(r'^\| (G\d) \|', rd, re.M))
K = set(re.findall(r'^\| (K\d+) \|', rd, re.M))
P = set(re.findall(r'^\| (P\d\d) \|', dec, re.M))
aud = T['flow-audit.md']
H = set(re.findall(r'^### (H\d\d) ', aud, re.M)) | set(re.findall(r'^\| (H\d\d) ', aud, re.M))
N = set(re.findall(r'^\| (N\d\d) \|', aud, re.M))
fxp = re.findall(r'^\| (FX\d\d[a-dR]?)(?:, (FX\d\d[a-dR]?))? \|', T['flow-fixtures.md'], re.M)
FX = {x for pair in fxp for x in pair if x} | {'FX06R'}

ver = T['verification.md']
IR = set(re.findall(r'^\| (IR-\d\d) \|', ver, re.M))
TS = set(re.findall(r'^\| (TS-\d\d) \|', ver, re.M))

counts = {
    'steps and paths': len(steps - acs), 'criteria': len(acs), 'accessibility checks': len(AX),
    'decision entries': len(D), 'conflicts': len(C), 'open conflicts': len(Copen),
    'shared rules': len(SR), 'CR/DR items': len(CRDR), 'ordering guarantees': len(G),
    'reply-kind rows': len(K), 'patches': len(P), 'audit cases': len(H),
    'Revision 3 findings': len(N), 'fixtures': len(FX), 'implementation requirements': len(IR),
    'test scenarios': len(TS),
}


# ---------- 3. references
def undefined(name, pattern, defined, extra_ok=()):
    refs = set(re.findall(pattern, ALL))
    bad = sorted(refs - set(defined) - set(extra_ok))
    if bad:
        fail(f'Undefined {name}', bad)


undefined('step/criterion refs', r'F0\d-(?:S|A|X|AC)\d+', steps)
undefined('decision refs', r'(?<![\w-])D\d\d(?!\d)', D)
undefined('conflict refs', r'(?<![\w-])C\d\d(?!\d)', C)
undefined('shared-rule refs', r'SR-\d\d', SR)
undefined('CR/DR refs', r'(?:CR|DR)-\d\d', CRDR)
undefined('accessibility refs', r'AX-\d\d', AX)
undefined('patch refs', r'(?<![\w-])P\d\d(?!\d)', P)
undefined('audit-case refs', r'(?<![\w-])H\d\d(?!\d)', H, {'H01', 'H02', 'H03'})
undefined('Revision 3 finding refs', r'(?<![\w-])N\d\d(?!\d)', N)
undefined('fixture refs', r'FX\d\d[a-dR]?', FX)
undefined('ordering-guarantee refs', r'(?<![\w-])G[1-9](?!\d)', G)
undefined('implementation-requirement refs', r'(?<![\w-])IR-\d\d(?!\d)', IR)
undefined('test-scenario refs', r'(?<![\w-])TS-\d\d(?!\d)', TS)
undefined('reply-kind row refs', r'(?<![\w-])K\d{1,2}(?![\d\w])', K)

bad = []
for a, b in re.findall(r'(F0\d-(?:S|A|X|AC))\d+(?:–| to )((?:S|A|X|AC)\d+)', ALL):
    if a[:4] + b not in steps:
        bad.append(a[:4] + b)
if bad:
    fail('Range end-points undefined', sorted(set(bad)))

for n in range(1, 8):
    f = f'flows/F0{n}.md'
    t2 = re.sub(r'F0\d-[A-Z]+\d+', '', T[f])
    loc = set(re.findall(r'(?<![\w-])((?:S|A|X|AC)\d{2})(?!\d)', t2))
    miss = sorted(x for x in loc if f'F0{n}-{x}' not in steps)
    if miss:
        fail(f'{f}: unqualified refs not defined in this flow', miss)


# ---------- 4. links and anchors
def slug(h):
    h = h.strip().lower()
    h = re.sub(r'[^\w\- ]', '', h)
    return h.replace(' ', '-')


anchors = {f: {slug(m.group(1)) for m in re.finditer(r'^#+ (.+)$', T[f], re.M)} for f in md_files}
badl = []
for f in md_files:
    for link, frag in re.findall(r'\]\(([^)#\s]+)(?:#([^)]+))?\)', T[f]):
        if re.match(r'[a-z]+://', link):
            continue
        p = posix(os.path.normpath(os.path.join(os.path.dirname(f), link)))
        if not os.path.exists(p):
            badl.append(f'{f} -> {link}')
            continue
        if frag and p in anchors and frag not in anchors[p]:
            badl.append(f'{f} -> {link}#{frag}')
if badl:
    fail('Broken links or anchors', badl)

# ---------- 5. status lines
for f in md_files:
    m = re.search(r'^Status: \*\*([^*]+)\*\*', T[f], re.M) or re.search(r'^\*\*(Revision \d[^*]*)\*\*', T[f], re.M)
    if m and REVISION not in m.group(1):
        fail(f'{f}: status is not {REVISION}', m.group(1))


# ---------- 6. stale wording
def lines_matching(pat):
    out = []
    for f in md_files:
        stop = len(T[f].split('\n')) + 1
        if f == HISTORY_EXEMPT[0]:
            stop = T[f].split('\n').index(next(l for l in T[f].split('\n') if l.startswith(HISTORY_EXEMPT[1]))) + 1
        for i, l in enumerate(T[f].split('\n'), 1):
            if f == HISTORY_EXEMPT[0] and i < stop:
                continue
            # a line recording a removal, or proposing exact approval wording, is not stale use
            if re.search(pat, l) and 'removed' not in l.lower() and not re.search(r'"Approve D\d\d', l):
                out.append(f'{f}:{i}')
    return out


for label, pat in STALE:
    hits = lines_matching(pat)
    if hits:
        fail(f'Stale wording: {label}', hits)

# ---------- 7. release gates: every non-closed decision classified exactly once in decisions.md §3a
sec3a = dec.split('## 3a.')[1].split('\n## ')[0] if '## 3a.' in dec else ''
if not sec3a:
    fail('decisions.md §3a release gates', 'section missing')
else:
    rows = re.findall(r'^\| (D\d\d(?:, D\d\d)*) \| ([^|]+) \|', sec3a, re.M)
    listed = []
    for ids, status in rows:
        for d in ids.split(', '):
            listed.append(d)
            if not re.search(r'Blocks|Permitted default|Documented', status):
                fail('§3a row with no recognised release status', d)
    sec5 = dec.split('## 5. Closed decisions')[1].split('\n## ')[0] if '## 5. Closed decisions' in dec else ''
    closed = set(re.findall(r'^\| (D\d\d) \|', sec5, re.M))
    expected = sorted(D - closed)
    dup = sorted({d for d in listed if listed.count(d) > 1})
    miss = sorted(set(expected) - set(listed))
    if dup:
        fail('§3a lists a decision twice', dup)
    if miss:
        fail('§3a does not classify these open or documented decisions', miss)
    for ids, status in rows:
        if 'Permitted default' in status:
            line = [l for l in sec3a.split('\n') if l.startswith(f'| {ids} |')][0]
            if line.rstrip(' |').endswith('—'):
                fail('§3a permitted default with no stated behaviour', ids)
bo = T['build-order.md']
if '§3a' not in bo.split('## 5.')[0]:
    fail('build-order.md §4 does not point to decisions.md §3a', '')

# ---------- 8. failure column on main-path steps
empty = []
for n in range(1, 8):
    f = f'flows/F0{n}.md'
    for m in re.finditer(r'^\| (F0\d-S\d+) \|(.*)\|$', T[f], re.M):
        cells = [c.strip() for c in m.group(2).split('|')]
        if len(cells) >= 6 and cells[-2] in ('—', ''):
            empty.append(m.group(1))
if empty:
    fail('Main-path steps whose failure column is empty', empty)

# ---------- 9. register
reg = re.findall(r'^\| ((?:F0\d-AC\d+|AX-\d\d)) \|.*\| (\w[\w-]*) \|$', bo, re.M)
reg_ids = [r[0] for r in reg]
if sorted(reg_ids) != sorted(acs | AX):
    fail('Register rows differ from criteria + AX', {
        'missing': sorted((acs | AX) - set(reg_ids)),
        'extra': sorted(set(reg_ids) - (acs | AX)),
        'duplicated': sorted({x for x in reg_ids if reg_ids.count(x) > 1}),
    })
statuses = {r[1] for r in reg}
if statuses - {'specified', 'implemented', 'executed-passed', 'executed-failed'}:
    fail('Unknown register status values', sorted(statuses))
if statuses != {'specified'}:
    note('Register statuses other than "specified" (each needs a recorded run)', sorted(statuses))
gen = subprocess.run([sys.executable, 'tools/generate_register.py'], capture_output=True, text=True,
                     encoding='utf-8', errors='replace', env={**os.environ, 'PYTHONUTF8': '1'})
if gen.returncode != 0:
    fail('Register drift (tools/generate_register.py)', gen.stdout.strip().splitlines()[-1:])

# ---------- 10. Revision 4 findings linked to existing criteria and fixtures


def expand_refs(text):
    """Criteria named in text, expanding 'F02-AC62–AC66' and 'F02-AC60, AC61' forms."""
    ids = set()
    for line in text.split('\n'):
        for cell in line.split('|'):
            cur = None
            for tok in re.split(r'[;,]', cell):
                tok = tok.strip()
                m = re.match(r'(?:(F0\d)-)?AC(\d+)(?:–AC(\d+))?', tok)
                if not m:
                    continue
                cur = m.group(1) or cur
                if not cur:
                    continue
                a = int(m.group(2))
                b = int(m.group(3)) if m.group(3) else a
                ids |= {f'{cur}-AC{i:02d}' for i in range(a, b + 1)}
    return ids


audit_refs = expand_refs(aud.split('## 1.')[0])  # §0a and §0
for finding, ids in FINDINGS.items():
    miss = [i for i in ids if i not in acs]
    if miss:
        fail(f'Finding {finding}: criteria missing', miss)
    absent_in_audit = [i for i in ids if i not in audit_refs]
    if absent_in_audit:
        note(f'Finding {finding}: criteria not named in flow-audit §0', absent_in_audit)
for d in R5_DECISIONS:
    if d not in D:
        fail('Revision 5 decision missing', d)
    elif not re.search(rf'^\| {d} \| \*\*Blocks\*\*', dec, re.M):
        fail('Revision 5 decision not classified as blocking in §3a', d)
miss = [x for x in R4_FIXTURES if x not in FX]
if miss:
    fail('Revision 4 or 5 fixtures missing', miss)
fx_text = T['flow-fixtures.md']
exp = fx_text.split('## 6.')[1] if '## 6.' in fx_text else ''
miss = [x for x in R4_FIXTURES if not re.search(rf'^\| {x} \|', exp, re.M)]
if miss:
    fail('Revision 4 or 5 fixtures with no expected result in §6', miss)
for x in sorted(acs):
    if x.startswith(('F02-AC6', 'F02-AC7', 'F03-AC29', 'F03-AC3', 'F04-AC4', 'F07-AC25')):
        if x not in T['flow-traceability.md'] and not re.search(
                rf'{x[:3]}-AC\d+–AC\d+', T['flow-traceability.md']):
            note('Revision 4 criterion not named in traceability', x)

# ---------- 10b. Revision 6: decisions §3b, configuration contract, scenarios
sec3b = dec.split('## 3b.')[1].split('\n## ')[0] if '## 3b.' in dec else ''
if not sec3b:
    fail('decisions.md §3b (D46–D49 side by side)', 'section missing')
else:
    head = [l for l in sec3b.split('\n') if l.startswith('| |')]
    if not head or any(d not in head[0] for d in SAFETY_DECISIONS):
        fail('§3b header does not name D46–D49', head[:1])
    for r in SECTION_3B_ROWS:
        line = [l for l in sec3b.split('\n') if l.startswith(f'| **{r}**')]
        if not line:
            fail('§3b row missing', r)
            continue
        cells = [c.strip() for c in line[0].strip('|').split('|')][1:]
        if len(cells) != 4 or any(c in ('', '—') for c in cells):
            fail('§3b row has an empty or missing cell', r)
    st = [l for l in sec3b.split('\n') if l.startswith('| **Status**')]
    if st and any('approved' in c.lower() and 'not' not in c.lower() for c in st[0].split('|')[2:]):
        fail('§3b status claims an approval', st[0])
    for d in SAFETY_DECISIONS:
        if d not in D:
            fail('Safety-ordering decision missing', d)
sr24 = rd.split('### SR-24')[1].split('\n### ')[0].split('\n## ')[0] if '### SR-24' in rd else ''
if not sr24:
    fail('SR-24 configuration contract', 'missing')
else:
    params_sec = rd.split('## 4. Named parameters')[1].split('\n## ')[0]
    for s in set(re.findall(r'^\| `(P_[A-Z0-9_]+)`', sr24, re.M)) | set(re.findall(r'`(P_BAND_[A-Z0-9_]+)`', sr24)):
        if f'`{s}`' not in params_sec:
            fail('SR-24 setting not in the parameter table', s)
    for s in ['P_SAFETY_PENDING_WAIT_MS', 'P_SAFETY_QUEUE_ALERT_AGE', 'P_SAFETY_QUEUE_MAX_AGE', 'P_ADMITTING_PROCESSES']:
        if f'`{s}`' not in sr24:
            fail('SR-24 does not cover', s)
for m in re.finditer(r'^\| (TS-\d\d) \|(.*)\|$', ver, re.M):
    cells = [c.strip() for c in m.group(2).split('|')]
    if cells[-1] != 'Not executed' and f'Run record {m.group(1)}' not in ver:
        fail('Scenario marked executed without a run record', m.group(1))
    for ref in re.findall(r'F0\d-AC\d+', cells[0]) + [a[:4] + b for a, b in re.findall(r'(F0\d-AC)\d+(?:, |–)(AC\d+)', cells[0])]:
        if ref not in acs:
            fail(f'{m.group(1)} names a missing criterion', ref)
    for ref in re.findall(r'FX\d\d', cells[1]):
        if ref not in FX:
            fail(f'{m.group(1)} names a missing fixture', ref)

# ---------- 11. review-only heuristics
neg = re.compile(r'(?i)unapproved|not approved|none is approved|approve d\d\d|until|pending|only|if |once|whether|'
                 r'needs|must|cannot|never|nothing|none\b|approval|approved by id|approver|approved_at|approved '
                 r'(at|hash|record|entry|with|and|or|for)|approved:|state: approved|marked approved|approved →|'
                 r'→ approved|to approved|approved\)|approved\s*\||set to approved|is approved in a test')
cand = []
for f in md_files:
    in_fence = False
    for i, l in enumerate(T[f].split('\n'), 1):
        if l.startswith('```'):
            in_fence = not in_fence  # skip quoted tool output, such as the copy of this report in flow-audit §4
            continue
        if not in_fence and re.search(r'(?i)\bapproved\b', l) and not neg.search(l):
            cand.append(f'{f}:{i}: {l.strip()[:120]}')
if cand:
    note('Lines saying "approved" with no negation or condition (check none claims an approval)', cand)

# ---------- report
print('Parenting Companion package — structural validation')
print('Root:', ROOT)
print('Counts:', ', '.join(f'{v} {k}' for k, v in counts.items()))
print()
if hard:
    print(f'HARD FAILURES ({len(hard)}):')
    for k, v in hard:
        print(f'  - {k}: {v}')
else:
    print('HARD CHECKS: all passed')
    print('  file tree; IDs unique; step, criterion, decision, conflict, rule, CR/DR, AX, patch, audit, finding,')
    print('  fixture, G and K references; ranges; links and anchors; status lines; stale wording; release-gate')
    print('  classification; failure columns; register rows and drift; Revision 4, 5 and 6 findings -> criteria,')
    print('  fixtures and blocking decisions; decisions §3b; SR-24 coverage; IR and TS references; scenarios')
    print('  marked Not executed')
print()
if review:
    print(f'FOR HUMAN REVIEW ({len(review)}; never affects the exit code):')
    for k, v in review:
        if isinstance(v, list) and len(v) > 6:
            print(f'  - {k}: {len(v)} items')
            for x in v:
                print(f'      {x}')
        else:
            print(f'  - {k}: {v}')
print()
print('This validator executes no product code. Every criterion remains "specified" until a recorded run says otherwise.')
sys.exit(1 if hard else 0)
