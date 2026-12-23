import re, sys
def rows(path):
    out = {}
    for line in open(path, encoding="utf-8", errors="replace"):
        for m in re.finditer(r'(\d{1,2},\d{3}|\d{1,3})\s+(\d{1,2},\d{3}|\d{2,3})((?:\s+\d{1,2},?\d{0,3}\*?){8})', line):
            lo, hi = (int(m.group(i).replace(',', '')) for i in (1, 2))
            if hi - lo == 50 or (lo == 1 and hi == 50):
                out.setdefault(lo, m.group(3).split())
    return out
need = [int(x) for x in sys.argv[3:]]
a, b = rows(sys.argv[1]), rows(sys.argv[2])
for x in need:
    lo = x - x % 50
    print(lo, a.get(lo), "same" if a.get(lo) == b.get(lo) else ("DRAFT " + str(b.get(lo))))
