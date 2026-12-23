# Table lookup used by gen.py to produce eval/scenarios/heldout/scenarios.json in commit b429b99. Only its paths were changed since.
# Rebuild that version: python3 eval/scenarios/heldout/gen/gen.py <output file>. Needs pdftotext (poppler).
import json, subprocess
from pathlib import Path
ROOT=Path(__file__).resolve().parents[4]
FIX=str(ROOT/'tests/official/fixtures/eitc_table_%d.json')
_t={}
def table(y):
    if y not in _t: _t[y]=json.load(open(FIX%y))
    return _t[y]
def lookup(y, amount, mfj, kids):
    """EIC Table credit for `amount`; returns (credit, row text)."""
    d=table(y); kids=min(kids,3)
    col=d['columns'].index(('mfj_%d' if mfj else 'single_%d')%kids)
    for r in d['rows']:
        lo,hi=r[0],r[1]
        if lo<=amount<hi:
            c=r[2+col]
            for s in d['footnote_splits']:
                if s['column']==d['columns'][col] and s['at_least']==lo:
                    c=s['credit_below_split'] if amount<s['split_at'] else s['credit_at_or_above_split']
            return c, f"row 'at least ${lo:,} but less than ${hi:,}', column {'Married filing jointly' if mfj else 'Single, head of household, or qualifying surviving spouse (or MFS meeting the separated-spouse rule)'}, {kids if kids<3 else '3'} child{'ren' if kids!=1 else ''}"
    return 0, f"amount ${amount:,} is at or above the last row of the table (completed phaseout)"
def credit(y, earned, agi, mfj, kids):
    """EIC Worksheet A lines 1-6: smaller of table(earned) and table(AGI) once AGI reaches the phaseout start."""
    c1,r1=lookup(y,earned,mfj,kids)
    if earned<=0: return 0,'no earned income'
    if agi==earned: return c1, f"line 2 (earned ${earned:,}): {r1} = ${c1:,}; line 3 AGI equals line 1, so line 6 = line 2"
    c2,r2=lookup(y,agi,mfj,kids)
    if c2>=c1: return c1, f"line 2 (earned ${earned:,}): {r1} = ${c1:,}; line 5 (AGI ${agi:,}): {r2} = ${c2:,}; line 6 = smaller = ${c1:,}"
    return c2, f"line 2 (earned ${earned:,}): {r1} = ${c1:,}; line 5 (AGI ${agi:,}): {r2} = ${c2:,}; line 6 = smaller = ${c2:,}"
if __name__=='__main__':
    assert lookup(2026,33030,True,2)[0]==6923, lookup(2026,33030,True,2)
    assert lookup(2026,33555,True,2)[0]==6807
    assert credit(2026,33030,33555,True,2)[0]==6807
    d=table(2025); print(d['rows'][-1], d['footnote_splits'][0])
    print(json.dumps(table(2026)['footnote_splits']))
    print(json.dumps(table(2025)['footnote_splits']))
    print('ok')

import re
_pages={}
def rowpage(y, amount):
    """Pub 596 page holding the EIC Table row that contains `amount`."""
    if y not in _pages:
        _pages[y]=subprocess.run(['pdftotext','-layout',str(ROOT/f'lawtext/irs/{y}/p596--{y}.pdf'),'-'],capture_output=True,text=True,check=True).stdout.split('\f')
    for r in table(y)['rows']:
        if r[0]<=amount<r[1]:
            pat=re.compile(r'(?<![\d,])%s\s+%s(?![\d,])'%(re.escape(f'{r[0]:,}'),re.escape(f'{r[1]:,}')))
            hits=[i for i,t in enumerate(_pages[y],1) if i>25 and pat.search(t)]
            assert len(hits)==1,(y,amount,hits)
            return hits[0]
    return None
