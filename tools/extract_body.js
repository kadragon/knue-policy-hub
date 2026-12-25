// Extracted from parse_preview.py so the table logic can be exercised against local
// HTML fixtures (tools/tests/test_extract_body.py) instead of only the live site.
// Optional exact header-piece sequences must be verified for the source document.
// Evaluates to a function: (root: Element, confirmedLabels?: string[][]) => (string | string[])[].
// The result keeps document order: a string per stretch of text, a list of Markdown rows per table.
(root, confirmedLabels = []) => {
    const BLOCK_TAGS = new Set([
        'P','DIV','LI','TR','TD','TH','CAPTION','ARTICLE','SECTION',
        'HEADER','FOOTER','H1','H2','H3','H4','H5','H6',
        'BLOCKQUOTE','PRE','THEAD','TBODY','TFOOT','BR',
    ]);
    // A cell's blocks are either stacked values (4.50 / 4.40-4.49 …), which need a
    // visible separator, or one label HWP wrapped mid-word. Only one shape tells the
    // two apart with certainty: a run of blocks that are each a single character is
    // 세로쓰기, never a list of values. Two multi-character blocks are ambiguous
    // (부처 + 국본부장 is a wrapped label, 합격 + 불합격 is two values), so they keep
    // the separator — splitting a label costs a grep, gluing two values loses data.
    // A block that is only a middle dot is the same kind of certainty: it is the
    // joint of one wrapped label (대위 + ․ + 소위 → 대위․소위), never a value.
    function joinPieces(parts) {
        if (parts.length < 2) return parts.join('');
        // Numeric and Latin one-character values are lists, not vertical Korean.
        const single = s => /^[가-힣]$/.test(s);
        const joint = s => /^[·․ㆍ‧・]$/.test(s);
        const merged = [];
        let run = false;   // the last entry is a run of single-character blocks
        let glue = false;  // the last entry ends with a joint; the next block attaches
        for (const s of parts) {
            if (merged.length && (glue || joint(s))) {
                merged[merged.length - 1] += s;
                glue = joint(s);
                run = false;
            } else if (run && single(s)) {
                merged[merged.length - 1] += s;   // 계 + 급 + 별 → 계급별
            } else {
                merged.push(s);
                run = single(s);
            }
        }
        // Never double a slash the source already wrote (학술지 + /출판사).
        return merged.reduce((acc, s) => !acc ? s
            : acc.endsWith('/') || s.startsWith('/') ? acc + s
            : acc + ' / ' + s, '');
    }
    function cellText(td, isHeader) {
        // textContent glues stacked values together because <br> and block
        // boundaries inside a cell carry no character (4.50 + 4.40-4.49 →
        // "4.504.40-4.49"). Walk the cell and join the pieces with the same
        // ' / ' separator the header-band fold below uses.
        const parts = [];
        let buf = '';
        function flush() {
            const s = buf.replace(/\s+/g, ' ').trim();
            if (s) parts.push(s);
            buf = '';
        }
        function walkCell(node) {
            for (const child of node.childNodes) {
                if (child.nodeType === 3) { buf += child.nodeValue || ''; continue; }
                if (child.nodeType !== 1) continue;
                const ct = (child.tagName || '').toUpperCase();
                if (ct === 'SCRIPT' || ct === 'STYLE') continue;
                if (ct === 'BR') { flush(); continue; }
                if (BLOCK_TAGS.has(ct)) { flush(); walkCell(child); flush(); continue; }
                walkCell(child);
            }
        }
        walkCell(td);
        flush();
        // An explicit, document-scoped source correction is the only exception
        // for multi-character blocks. Match the entire header cell exactly;
        // body values and changed/extended labels retain their separators.
        const confirmed = isHeader && confirmedLabels.some(label =>
            label.length === parts.length && label.every((s, i) => s === parts[i]));
        return (confirmed ? parts.join('') : joinPieces(parts)).replace(/\|/g, '\\|');
    }
    function collectRows(tbl) {
        const rows = [];
        for (const child of tbl.children) {
            const ct = (child.tagName || '').toUpperCase();
            if (ct === 'TR') {
                rows.push(child);
            } else if (ct === 'THEAD' || ct === 'TBODY' || ct === 'TFOOT') {
                for (const tr of child.children) {
                    if ((tr.tagName || '').toUpperCase() === 'TR') rows.push(tr);
                }
            }
        }
        return rows;
    }
    // Depth of a grouped header band at the top of the table, or 1 when there is
    // none. Fold only when the band is unambiguously a header: every row-0 cell
    // either spans the whole band or is a group (colspan) with labels below it,
    // the rows inside the band hold only non-empty, non-numeric labels under those
    // groups, and nothing in the band spills into the first body row. Anything
    // less certain stays unfolded, so a row-0 label that groups data rows (e.g.
    // 「1학년」 rowspan over course rows) is never swallowed into the header.
    // Known limit: HWP exports use TD only, so text-only data rows grouped under
    // a row-0 label (학부 → 입학원서/사진) are indistinguishable from sub-labels and
    // still fold — diff folded headers by hand when re-parsing.
    function headerDepth(grid) {
        const top = grid[0];
        const depth = Math.max(1, ...top.map(cell => cell.rowSpan));
        if (depth < 2 || depth >= grid.length) return 1;
        if (top.some(cell => cell.rowSpan !== depth && cell.colSpan < 2)) return 1;
        const isGroup = c => top[c] !== undefined && top[c].rowSpan < depth;
        if (!top.some((_, c) => isGroup(c))) return 1;
        for (let r = 1; r < depth; r++) {
            for (let c = 0; c < grid[r].length; c++) {
                const cell = grid[r][c];
                if (cell?.row === 0) continue;
                if (!isGroup(c) || /^[\d\s.,%~+-]*$/.test(cell?.text ?? '')) return 1;
            }
        }
        if (grid[depth].some(cell => cell.row !== depth)) return 1;
        return depth;
    }
    // Expand rowspan/colspan into a grid whose slots point at the cell covering them:
    // {text, row, col, rowSpan, colSpan}, where row/col is the cell's origin slot. Without
    // this, spanned cells shift left. A slot no cell covers stays a hole.
    function cellGrid(rows) {
        const grid = rows.map(() => []);
        rows.forEach((tr, row) => {
            let col = 0;
            for (const el of tr.children) {
                const ct = (el.tagName || '').toUpperCase();
                if (ct !== 'TD' && ct !== 'TH') continue;
                while (grid[row][col] !== undefined) col++;
                const cell = {
                    text: cellText(el, row === 0), row, col,
                    rowSpan: Math.max(1, el.rowSpan || 1),
                    colSpan: Math.max(1, el.colSpan || 1),
                };
                for (const covered of grid.slice(row, row + cell.rowSpan)) {
                    for (let c = col; c < col + cell.colSpan; c++) {
                        // A rowspan from above already owns this slot (malformed
                        // overlap in the source); overwriting it would drop that value.
                        if (covered[c] === undefined) covered[c] = cell;
                    }
                }
                col += cell.colSpan;
            }
        });
        return grid;
    }
    function extractTable(table) {
        const grid = cellGrid(collectRows(table));
        const width = Math.max(0, ...grid.map(row => row.length));
        if (!width) return [];
        const depth = headerDepth(grid);
        const data = [];
        if (depth > 1) {
            // Grouped header (e.g. 「하사관」 over 상사/중사/하사): markdown allows
            // one header row, so fold the band, joining each column's distinct labels.
            const band = grid.slice(0, depth);
            const folded = [];
            for (let c = 0; c < Math.max(...band.map(row => row.length)); c++) {
                const parts = [];
                for (const row of band) {
                    const cell = row[c];
                    // Repeating a group label onto its children is the point of the fold
                    // (하사관 / 상사, 하사관 / 중사). A row-0 cell that covers the whole
                    // band has no children below it, so repeating it just duplicates a
                    // header across the columns it spans (구 분 ×4) — print it at its
                    // origin column only, exactly like the body rows.
                    if (cell?.row === 0 && cell.col !== c && cell.rowSpan === depth) continue;
                    if (cell?.text && !parts.includes(cell.text)) parts.push(cell.text);
                }
                folded.push(parts.join(' / '));
            }
            data.push(folded);
        }
        // Drop rows made only of span leftovers. An all-blank row survives only
        // when every one of its slots starts here — that is the fill-in space of a
        // 서식 table. A blank row that also carries columns spanned from above is
        // an HWP layout spacer, and keeping it duplicates the spanned data row.
        grid.forEach((row, r) => {
            if (depth > 1 && r < depth) return;
            const hasOwnText = row.some(cell => cell.row === r && cell.text);
            const startsHere = Array.from({length: width}, (_, c) => row[c])
                .every(cell => cell?.row === r);
            if (!hasOwnText && !startsHere) return;
            // A 서식 with twenty blank fill-in lines needs one blank row, not twenty.
            const blank = !row.some(cell => cell.text);
            if (blank && data.length && data[data.length - 1].every(v => !v)) return;
            // Print a colspan cell at its origin column only; the columns it covers stay
            // blank, or its text would repeat across the row (조 직 ×5). Rowspan keeps
            // repeating down, so each body row still reads on its own.
            data.push(Array.from(row, (cell, c) => cell?.col === c ? cell.text : ''));
        });
        if (!data.length) return [];
        const cols = Math.max(...data.map(r => r.length));
        const norm = data.map(r => [...r, ...Array(cols - r.length).fill('')]);
        const mdLines = [];
        mdLines.push('| ' + norm[0].join(' | ') + ' |');
        mdLines.push('|' + Array(cols).fill('---').join('|') + '|');
        for (const row of norm.slice(1)) {
            mdLines.push('| ' + row.join(' | ') + ' |');
        }
        return mdLines;
    }
    const blocks = [];
    let text = '';
    function walk(node) {
        if (node.nodeType === 3) { text += node.nodeValue || ''; return; }
        if (node.nodeType !== 1) return;
        const tag = (node.tagName || '').toUpperCase();
        if (tag === 'SCRIPT' || tag === 'STYLE') return;
        if (tag === 'TABLE') {
            const rows = extractTable(node);
            // A table without content does not split the text around it.
            if (rows.length) { blocks.push(text, rows); text = ''; }
            return;
        }
        const isBlock = BLOCK_TAGS.has(tag);
        if (isBlock) text += '\n';
        for (const child of node.childNodes) walk(child);
        if (isBlock) text += '\n';
    }

    walk(root);
    blocks.push(text);
    return blocks;
}
