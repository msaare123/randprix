# Copyright 2026 msaare123
# SPDX-License-Identifier: Apache-2.0
"""Formats RTL to docs/verilog-style.md: aligned parameters, ports, declarations, assigns, _next/_reg blocks, instances.
Whitespace and blank lines only (instances also get blank-line groups). Usage: python scripts/fmt_rtl.py [--check] file.v ...
All columns are absolute: a field starts at ceil4(longest end + 1), trailing comments at ceil4(longest end + 4)."""
import re, sys

def c4(n): return (n + 4) // 4 * 4                      # next multiple of 4 strictly after n (n = end column, one space minimum)
def cc(n): return c4(n + 3)                             # comment column: at least four spaces

def split_top(s, sep=','):
    out, d, cur = [], 0, ''
    for ch in s:
        if ch in '([{': d += 1
        elif ch in ')]}': d -= 1
        if ch == sep and d == 0: out.append(cur); cur = ''
        else: cur += ch
    out.append(cur)
    return [x.strip() for x in out]

def split_comment(line):
    m = re.search(r'\s*//.*$', line)
    return (line[:m.start()], m.group(0).strip()) if m else (line, '')

def padw(widths):
    """Right-align the high bound of every [hi:lo] in a run so the colons line up (symbolic bounds included)."""
    ms = [re.fullmatch(r'\[\s*([^:\]]+?)\s*:\s*([^\]]+?)\s*\]', w) if w else None for w in widths]
    wd = max([len(m.group(1)) for m in ms if m] + [0])
    return [f'[{m.group(1):>{wd}}:{m.group(2)}]' if m else w for w, m in zip(widths, ms)]

def put(line, col, text):
    return line.ljust(col) + text if len(line) < col else line + ' ' + text

def comments(rows, lines_code):
    cols = cc(max(len(c) for c, k in zip(lines_code, rows) if k)) if any(rows) else 0
    return [put(c, cols, k) if k else c for c, k in zip(lines_code, rows)]

# ---- declaration runs -------------------------------------------------------------------------------------------------
DECL = re.compile(r'^(\s*)(reg|wire|localparam)((?:\s+signed)?)\s*(\[[^\]]*\])?\s+([^;]+);\s*(//.*)?$')

def fmt_decl_run(run):
    ind = [m.group(1) for m in run]
    heads_w = padw([m.group(4) or '' for m in run])
    anysg = any(m.group(3) for m in run)                      # unsigned lines keep the width column of 'signed'
    heads = [m.group(2) + (' signed' if m.group(3) else ('       ' if anysg and m.group(4) else '')) + (f' {w}' if w else '')
             for m, w in zip(run, heads_w)]
    decls = []
    for m in run:
        ds = []
        for d in split_top(m.group(5)):
            nm, _, init = d.partition('=')
            if '=' in d and not re.match(r'^\w+(\s*\[[^\]]*\])*\s*=', d): nm, init = d, ''          # no split inside names
            ds.append((nm.strip(), ('= ' + init.strip()) if '=' in d else ''))
        decls.append(ds)
    base = len(ind[0])
    ncol = c4(base + max(len(h) for h in heads)) if len(set(heads)) > 1 else base + len(heads[0]) + 1
    if not any(i for ds in decls for n, i in ds) and any(len(ds) > 1 for ds in decls):      # plain name lists: no column per name
        out = [(ind[k] + heads[k]).ljust(ncol) + ', '.join(n for n, i in ds) + ';' for k, ds in enumerate(decls)]
        return comments([m.group(6) or '' for m in run], out)
    for ds in decls:                                         # a name list without initialisers stays 'a, b;'
        if len(ds) > 1 and not any(i for n, i in ds): ds[:] = [(', '.join(n for n, i in ds), '')]
    nmax = max(len(ds[j][0]) for ds in decls for j in range(len(ds)))
    nj = max(len(ds) for ds in decls)
    lines = []
    # column widths per declarator index
    widths = []
    for j in range(nj):
        cells = [(ds[j][0], ds[j][1]) for ds in decls if len(ds) > j]
        nw = max(len(n) for n, i in cells)
        widths.append(nw)
    # compute each declarator cell text, column of the next declarator = c4(end of longest cell)
    texts = [[None] * len(ds) for ds in decls]
    col = ncol
    for j in range(nj):
        nw = widths[j]
        iw = max((len(ds[j][1]) for ds in decls if len(ds) > j), default=0)
        cells = []
        for ds in decls:
            if len(ds) <= j: continue
            n, i = ds[j]
            tail = ',' if j < len(ds) - 1 else ';'
            if iw and i:
                body = n.ljust(nw) + ' ' + i
                text = body + tail
            else:
                text = n + tail
            cells.append(text)
        width = max(len(t) for t in cells)
        for k, ds in enumerate(decls):
            if len(ds) > j:
                n, i = ds[j]
                tail = ',' if j < len(ds) - 1 else ';'
                texts[k][j] = ((n.ljust(nw) + ' ' + i) if (iw and i) else n) + tail
        widths[j] = (nw, iw, width)
    out = []
    for k, ds in enumerate(decls):
        line = ind[k] + heads[k]
        line = line.ljust(ncol) if len(line) < ncol else line + ' '
        col = ncol
        for j, t in enumerate(texts[k]):
            line = line.ljust(col)
            line += t
            if j < len(ds) - 1:
                col = c4(col + widths[j][2])
        out.append(line)
    return comments([m.group(6) or '' for m in run], out)

# ---- assignment runs --------------------------------------------------------------------------------------------------
ASSIGN = re.compile(r'^(\s*)(assign\s+)?([A-Za-z_]\w*(?:\[[^\]]*\])?)\s*(<=|=)\s*([^;,]*?)([;,])\s*(//.*)?$')
KEYW = {'if', 'else', 'for', 'while', 'case', 'begin', 'end', 'return'}

def fmt_assign_run(run):
    ind = run[0].group(1); pre = run[0].group(2) or ''; op = run[0].group(4)
    end = len(ind) + len(pre) + max(len(m.group(3)) for m in run)
    defaults = len(run) >= 3 and all(m.group(3).endswith('_next') and m.group(5).strip() == m.group(3)[:-5] + '_reg' for m in run)
    col = c4(end) if ((pre and len(run) > 1) or defaults) else end + 1                      # assign lines and the _next = _reg block use the wide column
    out = [put(ind + pre + m.group(3), col, f'{op} {m.group(5).strip()}{m.group(6)}') for m in run]
    return comments([m.group(7) or '' for m in run], out)

# ---- case items -------------------------------------------------------------------------------------------------------
ITEM = re.compile(r"^(\s*)((?:[\w'`$]+|default)):\s+(\S.*(?:;|end))\s*(//.*)?$")

def fmt_item_run(run):
    ind = run[0].group(1)
    lw = max(len(m.group(2)) for m in run) + 2                 # labels padded to one column
    asg = [re.match(r'^([^=<;]+?)\s*(<=|=)\s*(.*;)$', m.group(3)) for m in run]
    if all(asg):                                              # label: target   <= value;  (operators in one column)
        tw = max(len(a.group(1)) for a in asg)
        out = [ind + (m.group(2) + ':').ljust(lw) + a.group(1).ljust(tw) + f' {a.group(2)} ' + a.group(3) for m, a in zip(run, asg)]
    else:
        out = [ind + (m.group(2) + ':').ljust(lw) + m.group(3) for m in run]
    return comments([m.group(4) or '' for m in run], out)

# ---- module header ----------------------------------------------------------------------------------------------------
PORT = re.compile(r'^(\s*)(input|output|inout)\s+((?:wire|reg)(?:\s+signed)?)\s*(\[[^\]]*\])?\s*(\w+)\s*(,?)\s*(//.*)?$')
PARAM = re.compile(r'^(\s*)parameter\s+(\w+)\s*=\s*([^/]*?)\s*(,?)\s*(//.*)?$')

def fmt_brackets(lines):
    """`module name #(`, `)(` and `module name (`, each on one line."""
    out = []
    for l in lines:
        if l.strip() == '(' and re.fullmatch(r'module \w+( #)?|\)', out[-1] if out else ''):
            out[-1] += '(' if out[-1].endswith(('#', ')')) else ' ('
        else: out.append(l)
    return out

def fmt_header(lines):
    ports = [(i, PORT.match(l)) for i, l in enumerate(lines)]
    pm = [m for i, m in ports if m]
    if pm:
        wd = padw([m.group(4) or '' for m in pm]); wd = iter(wd)
        wlen = max(len(w) for w in padw([m.group(4) or '' for m in pm]))
        kinds = max(len(m.group(3)) for m in pm)
        heads = {}
        for i, m in ports:
            if m:
                w = next(wd)
                heads[i] = f'{m.group(2):<6} {m.group(3):<{kinds}}' + (' ' + w.rjust(wlen) if wlen else '')
        ncol = len(pm[0].group(1)) + max(len(h) for h in heads.values()) + 1          # ports: one space after the widest head
        out = list(lines)
        code = {}
        for i, m in ports:
            if m: code[i] = (m.group(1) + heads[i]).ljust(ncol) + m.group(5) + m.group(6)
        cc_ = cc(max(len(c) for i, c in code.items() if ports[i][1].group(7))) if any(ports[i][1].group(7) for i in code) else 0
        for i, c in code.items():
            k = ports[i][1].group(7)
            out[i] = put(c, cc_, k) if k else c
        lines = out
    pr = [(i, PARAM.match(l)) for i, l in enumerate(lines)]
    pm = [(i, m) for i, m in pr if m]
    if pm:
        ind = len(pm[0][1].group(1))
        ncol = ind + 10 + max(len(m.group(2)) for i, m in pm) + 1      # one space after the longest name
        vend = max(ncol + 2 + len(m.group(3)) + 1 for i, m in pm)
        ccol = cc(vend)
        for i, m in pm:
            line = (m.group(1) + 'parameter ' + m.group(2)).ljust(ncol) + '= ' + m.group(3) + m.group(4)
            lines[i] = put(line, ccol, m.group(5)) if m.group(5) else line
    return lines

# ---- instances --------------------------------------------------------------------------------------------------------
CONN = re.compile(r'^\s*\.(\w+)\s*\((.*)\)\s*(,?)\s*(//.*)?$')

def group_key(n):
    if n in ('clk', 'rst', 'rst_n'): return 'sys'
    m = re.match(r'^([sm](?:_\w+?)?_axi[sl])_', n)
    return m.group(1) if m else 'ctl'

def group_label(g):
    if g == 'ctl': return 'Control'
    if g == 'status': return 'Status'
    m = re.match(r'^([sm])_(?:(\w+?)_)?(axi[sl])$', g)
    if m:
        kind = 'AXIS' if m.group(3) == 'axis' else 'AXI-Lite'
        return ((m.group(2).upper() + ' ') if m.group(2) else '') + kind + (' Input' if m.group(1) == 's' else ' Output')
    return g

MISSING = []          # instance groups without a comment, found by the last format_text

def regroup(ents):
    """Instance connections: clk/rst, then controls, then each stream, blank line between groups, a comment on each group.
    Own grouping (blank lines after the first group) is kept; comments are only added where missing."""
    conns = [e for e in ents if e[0] == 'conn']
    if not conns: return ents
    blanks = [i for i, e in enumerate(ents) if e[0] == 'blank']
    sys_len = 0
    while sys_len < len(ents) and ents[sys_len][0] == 'conn' and group_key(ents[sys_len][1]) == 'sys': sys_len += 1
    if all(b == sys_len for b in blanks):                      # no own grouping beyond the clk/rst block
        flat = [e for e in ents if e[0] != 'blank']
        new, prev, notes = [], None, []
        for e in flat:
            if e[0] != 'conn': notes.append(e); continue
            g = group_key(e[1]) if not e[1].startswith('status_') else 'status'
            if prev is not None and (g != prev or notes): new.append(('blank',))
            new += notes + [e]; notes = []; prev = g
        new += notes
        ents = new
    out = []
    for i, e in enumerate(ents):
        if e[0] == 'conn':
            g = group_key(e[1]) if not e[1].startswith('status_') else 'status'
            starts = i == 0 or ents[i - 1][0] == 'blank'
            if starts and g != 'sys' and not (i > 0 and ents[i - 1][0] == 'comment'):
                MISSING.append(group_label(g) + ' group at ' + e[1])
        out.append(e)
    return out

def conn_entries(chunk):
    ents = []
    for l in chunk:
        if not l.strip(): ents.append(('blank',)); continue
        if l.strip().startswith('//'): ents.append(('comment', l.strip())); continue
        m = CONN.match(l)
        if not m: return None
        if m.group(2).count('(') != m.group(2).count(')'): return None
        ents.append(('conn', m.group(1), m.group(2).strip(), m.group(4) or ''))
    return ents

def fmt_instance(lines):
    """lines: from the line with the module name to the closing ');' (inclusive). Returns new lines or None."""
    first = lines[0]
    m = re.match(r'^(\w+)\s*(#\s*\()?\s*(?:(\w+)\s*\()?\s*$', first)
    if not m: return None
    mod = m.group(1); i = 1; pents = None; name = m.group(3)
    if m.group(2):
        j = i
        while not lines[j].lstrip().startswith(')'): j += 1
        pents = conn_entries(lines[i:j])
        if pents is None: return None
        rest = lines[j].strip()
        k = j + 1
        mm = re.match(r'^\)\s*(\w+)\s*\($', rest)
        if mm: name = mm.group(1)
        elif rest == ')':
            mm = re.match(r'^(\w+)\s*\($', lines[k].strip())
            if not mm: return None
            name = mm.group(1); k += 1
        else: return None
        i = k
    elif not name: return None
    if lines[-1].strip() != ');': return None
    ents = conn_entries(lines[i:-1])
    if ents is None: return None
    ents = regroup(ents)
    allc = [e for e in (pents or []) + ents if e[0] == 'conn']
    ncol = c4(4 + max(len(e[1]) + 1 for e in allc))
    ccol_ = None
    def render(es):
        out = []
        for idx, e in enumerate(es):
            if e[0] == 'blank': out.append(''); continue
            if e[0] == 'comment': out.append('    ' + e[1]); continue
            last = not any(x[0] == 'conn' for x in es[idx + 1:])
            line = ('    .' + e[1]).ljust(ncol) + '(' + e[2] + ')' + ('' if last else ',')
            out.append(put(line, ccol_, e[3]) if e[3] else line)
        return out
    cm = [len(('    .' + e[1]).ljust(ncol) + '(' + e[2] + '),') for e in allc if e[3]]
    ccol_ = cc(max(cm)) if cm else 0
    out = []
    if pents is not None:
        out += [f'{mod} #('] + render(pents) + [f') {name} (']
    else:
        out += [f'{mod} {name} (']
    return out + render(ents) + [');']

INST_START = re.compile(r'^(\w+)\s*(#\s*\(\s*|\s+\w+\s*\(\s*)$')

# ---- driver -----------------------------------------------------------------------------------------------------------
def format_text(text):
    """Formats every module of the text (generated files hold several)."""
    lines = text.split('\n')
    starts = [i for i, l in enumerate(lines) if l.startswith('module ')]
    if len(starts) <= 1: return capitalise(format_module(text))
    chunks = [lines[:starts[0]]] + [lines[a:b] for a, b in zip(starts, starts[1:] + [len(lines)])]
    return capitalise('\n'.join(format_module('\n'.join(c)) for c in chunks))

def format_module(text):
    lines = text.split('\n')
    # header: from 'module' to the line ');' that closes the ports
    try:
        mi = next(i for i, l in enumerate(lines) if l.startswith('module '))
        he = next(i for i in range(mi, len(lines)) if lines[i] == ');')
    except StopIteration:
        return text
    lines[mi:he + 1] = fmt_header(fmt_brackets(lines[mi:he + 1]))
    he = next(i for i in range(mi, len(lines)) if lines[i] == ');')
    out = lines[:he + 1]
    i = he + 1
    while i < len(lines):
        l = lines[i]
        prev = next((x for x in reversed(out) if x.strip() and not x.strip().startswith('//')), '')
        if prev.rstrip().endswith(CONT_OPS):                    # Continuation of an expression: keep as written
            out.append(l); i += 1; continue
        if INST_START.match(l) and not l.startswith(('module', 'function', 'task', 'case', 'always', 'initial', 'generate', 'if', 'for')):
            j = i
            while j < len(lines) and lines[j] != ');': j += 1
            if j < len(lines):
                new = fmt_instance(lines[i:j + 1])
                if new is not None:
                    out += new; i = j + 1; continue
        m = DECL.match(l)
        if m and l.count(';') == 1:
            run = [m]; j = i + 1
            while j < len(lines):
                n = DECL.match(lines[j])
                if n and lines[j].count(';') == 1 and n.group(1) == m.group(1) and n.group(2) == m.group(2) or (n and lines[j].count(';') == 1 and n.group(1) == m.group(1) and m.group(2) in ('reg', 'wire') and n.group(2) in ('reg', 'wire')): run.append(n); j += 1
                else: break
            out += fmt_decl_run(run); i = j; continue
        m = ITEM.match(l)
        if m and l.strip() != 'default: begin' and not l.strip().startswith(('//', '`')):
            run = [m]; j = i + 1
            while j < len(lines):
                n = ITEM.match(lines[j])
                if n and n.group(1) == m.group(1): run.append(n); j += 1
                else: break
            if len(run) > 1: out += fmt_item_run(run); i = j; continue
        m = ASSIGN.match(l)
        if m and m.group(3) not in KEYW and not l.strip().startswith(('//', '`')):
            run = [m]; j = i + 1
            while j < len(lines):
                n = ASSIGN.match(lines[j])
                if n and n.group(3) not in KEYW and n.group(1) == m.group(1) and n.group(4) == m.group(4) and bool(n.group(2)) == bool(m.group(2)): run.append(n); j += 1
                else: break
            out += fmt_assign_run(run); i = j; continue
        out.append(l); i += 1
    return '\n'.join(out)

CONT_OPS = ('||', '&&', '+', '-', '?', ':', '|', '&', '==', '!=', '<', '>', '*')

IDENT_WORDS = {'tdata', 'tvalid', 'tready', 'tlast', 'tuser', 'tkeep', 'clk', 'rst', 'wire', 'reg'}

def cap(m):
    w = m.group(2)
    if '_' in w or any(c.isdigit() for c in w) or w in IDENT_WORDS or w == 'verilator' or m.group(3).startswith(('(', '[', ' ->', '=')): return m.group(0)
    return m.group(1) + w[0].upper() + w[1:] + m.group(3)

def capitalise(text):
    """Comments start with a capital letter (signal names excepted); the
    continuation lines of a // block keep the writer's case."""
    out, prev = [], False
    for l in text.split('\n'):
        whole = l.lstrip().startswith('//')
        out.append(l if whole and prev else re.sub(r'(//!?\s*)([a-z]\w*)(.?.?.?)', cap, l))
        prev = whole
    text = '\n'.join(out)
    return re.sub(r'(?m)^( \* - )([a-z]\w*)(.?.?.?)', cap, text)

def strip(t):
    return re.sub(r'\s+', '', re.sub(r'//[^\n]*', '', re.sub(r'/\*.*?\*/', '', t, flags=re.S)))

if __name__ == '__main__':
    check = '--check' in sys.argv; bad = False
    for p in [a for a in sys.argv[1:] if not a.startswith('--')]:
        s = open(p).read(); del MISSING[:]; t = format_text(s)
        assert strip(s) == strip(t), f'{p}: tokens changed'
        for m in MISSING:
            print(f'{p}: no comment above the {m}'); bad = True
        if t != s:
            print(('would change ' if check else 'formatted ') + p)
            if check: bad = True
            else: open(p, 'w').write(t)
    sys.exit(1 if bad else 0)
