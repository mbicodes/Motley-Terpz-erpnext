frappe.pages['matt-sales-target'].on_page_load = function (wrapper) {
    var page = frappe.ui.make_app_page({
        parent: wrapper,
        title: 'Sales Target - Matt',
        single_column: true
    });

    $(wrapper).find('.layout-main-section').html(getMattDashboardHTML());
    var rootEl = wrapper.querySelector('.sd-dash');

    var API = 'cannabis_management.api.jamie.';
    var currentPeriod = 'weekly';
    var currentMatrix = 'weekly';
    var currentView   = 'value';
    var matrixCache     = {};
    var arMatrixCache   = {};
    var bankMatrixCache = {};

    var LEGACY_AR_START = '2026-06-01';
    var todayStr = new Date().toISOString().slice(0, 10);
    var showLegacyAR = todayStr >= LEGACY_AR_START;

    var hour = new Date().getHours();
    var ge = rootEl.querySelector('.sd-greeting');
    if (ge) ge.textContent = hour < 12 ? 'good morning' : hour < 17 ? 'good afternoon' : 'good evening';

    window.mattSalesDash = {
        reload:      function () { loadAll(currentPeriod); },
        exportExcel: function () { downloadCSV(); },
    };

    function fmtCurrency(val) {
        return '$ ' + parseFloat(val || 0).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
    }
    function fmtQty(val) {
        return parseFloat(val || 0).toLocaleString(undefined, { maximumFractionDigits: 2 });
    }

    function shimmerKpi(id) {
        var el = rootEl.querySelector('#' + id);
        if (el) { el.classList.remove('loaded', 'error'); el.innerHTML = '<span class="sd-loader"></span>'; }
    }
    function shimmerEl(id) {
        var el = rootEl.querySelector('#' + id);
        if (el) el.innerHTML = '<div class="sd-loading"><div class="sd-spinner"></div></div>';
    }

    function setPeriodUI(period) {
        var labels = { daily: 'Today', weekly: 'This Week', monthly: 'This Month', last_month: 'Last Month' };
        rootEl.querySelectorAll('.sd-period-btn').forEach(function (btn) {
            btn.classList.toggle('active', btn.dataset.period === period);
        });
        var lbl = rootEl.querySelector('#sd-period-label');
        if (lbl) lbl.textContent = labels[period] || period;
        var kl = rootEl.querySelector('#sd-target-label');
        if (kl) kl.textContent = 'Pro-rated Target · ' + (labels[period] || period);
    }

    function setMatrixUI(mtx) {
        currentMatrix = mtx;
        rootEl.querySelectorAll('.sd-mtx-btn').forEach(function (btn) {
            btn.classList.toggle('active', btn.dataset.mtx === mtx);
        });
        var title = rootEl.querySelector('#sd-matrix-title');
        if (title) {
            var labels = { monthly: 'Monthly', weekly: 'Weekly', daily: 'Daily' };
            title.textContent = (labels[mtx] || 'Weekly') + ' Revenue Matrix';
        }
        if (matrixCache[mtx]) renderMatrix('sd-matrix', matrixCache[mtx]);
        loadPeriodMatrices(mtx);
    }

    var BANK_CAPTIONS = {
        monthly: 'YTD monthly + last 4 weeks &middot; bank &amp; cash receipts',
        weekly:  'Last 8 weeks &middot; bank &amp; cash receipts',
        daily:   'This week &middot; bank &amp; cash receipts'
    };

    function loadPeriodMatrices(mtx) {
        var capt = rootEl.querySelector('#sd-bank-caption');
        if (capt) capt.innerHTML = BANK_CAPTIONS[mtx] || BANK_CAPTIONS.monthly;

        if (arMatrixCache[mtx]) {
            renderArMatrix('sd-ar-matrix', arMatrixCache[mtx], arMatrixCache[mtx].columns);
        } else {
            shimmerEl('sd-ar-matrix');
            frappe.call({
                method: API + 'get_ar_matrix',
                args: { mode: mtx, matt: 1 },
                callback: function (r) {
                    if (!r.message) return;
                    arMatrixCache[mtx] = r.message;
                    if (currentMatrix === mtx) renderArMatrix('sd-ar-matrix', r.message, r.message.columns);
                },
                error: function () {
                    var el = rootEl.querySelector('#sd-ar-matrix');
                    if (el) el.innerHTML = '<p class="sd-empty">Error loading AR data.</p>';
                }
            });
        }

        if (bankMatrixCache[mtx]) {
            renderBankMatrix('sd-bank-matrix', bankMatrixCache[mtx]);
        } else {
            shimmerEl('sd-bank-matrix');
            frappe.call({
                method: API + 'get_matt_bank_matrix',
                args: { mode: mtx },
                callback: function (r) {
                    if (!r.message) return;
                    bankMatrixCache[mtx] = r.message;
                    if (currentMatrix === mtx) renderBankMatrix('sd-bank-matrix', r.message);
                },
                error: function () {
                    var el = rootEl.querySelector('#sd-bank-matrix');
                    if (el) el.innerHTML = '<p class="sd-empty">Error loading bank data.</p>';
                }
            });
        }
    }

    function setViewUI(view) {
        currentView = view;
        rootEl.querySelectorAll('.sd-view-btn').forEach(function (btn) {
            btn.classList.toggle('active', btn.dataset.view === view);
        });
        if (matrixCache[currentMatrix]) renderMatrix('sd-matrix', matrixCache[currentMatrix]);
    }

    // ── Revenue matrix ────────────────────────────────────────────────────
    // Targets come from the backend (get_matt_sales_matrix, matt rules):
    // Territory targets are monthly; period_target / cell_targets are the
    // share for that period/column via the Monthly Distribution — the same
    // rule the Pro-rated Target KPI card uses. The screen and the Excel
    // export are both drawn from buildMatrixModel() so they always agree.
    var MATRIX_COMPANIES = [
      { label:'Motley Terpz', cos:['Motley Terpz','MTPZ'],
        tot:'motley_totals', avg:'avg_motley',
        color:'#7c3aed', bg:'#f5f3ff', border:'#7c3aed', xbg:'#ede9fe',
        igs:[
          {d:'Packaged Goods', m:['Packaged goods','Packaged Goods']},
          {d:'Rosin',          m:['Rosins','Rosin','Total Rosin']},
          {d:'Bubble Cured',   m:['Bubble Cured']},
          {d:'Static',         m:['Static']},
          {d:'Pre Rolls',      m:['Pre Rolls','Pre-Rolls','Pre Roll']},
          {d:'Gummies',        m:['Gummies']},
          {d:'Others',         m:null},
        ]},
      { label:'TSBC Ranch', cos:['TSBC Ranch'],
        tot:'tsbc_totals', avg:'avg_tsbc',
        color:'#059669', bg:'#f0fdf4', border:'#059669', xbg:'#dcfce7',
        igs:[
          {d:'Fresh Frozen Main', m:['Fresh Frozen Main','Fresh Frozen - Main',
                                    'Fresh Frozen','Fresh Frozen - SHO','Fresh Frozen - BHO',
                                    'Fresh Frozen Untested','Fresh Frozen - To Be Determined',
                                    'Frozen']},
        ]},
    ];

    function nz(v) { return Math.abs(v || 0) >= 0.005; }

    function buildMatrixModel(matrix) {
        var cols = matrix.columns || [];
        var tp   = matrix.target_period || {};
        var defaultLabels = { monthly: 'Monthly Target', weekly: 'Weekly Target', daily: 'Daily Target' };
        var pByIG = {};
        (matrix.products || []).forEach(function (p) { pByIG[p.item_group] = p; });
        var cig = matrix.company_ig_map || {};

        function getVal(coNames, matchSet, col) {
            var rev = 0, qty = 0;
            coNames.forEach(function (cn) {
                var cd = cig[cn] || {};
                Object.keys(cd).forEach(function (ig) {
                    var inSet = matchSet.some(function (m) { return m.toLowerCase() === ig.toLowerCase(); });
                    if (inSet) {
                        rev += ((cd[ig][col] || {}).rev) || 0;
                        qty += ((cd[ig][col] || {}).qty) || 0;
                    }
                });
            });
            return { rev: rev, qty: qty };
        }
        function getOthersVal(coNames, namedSets, col) {
            var rev = 0, qty = 0, excluded = {};
            namedSets.forEach(function (ms) { ms.forEach(function (m) { excluded[m.toLowerCase()] = 1; }); });
            coNames.forEach(function (cn) {
                var cd = cig[cn] || {};
                Object.keys(cd).forEach(function (ig) {
                    if (!excluded[ig.toLowerCase()]) {
                        rev += ((cd[ig][col] || {}).rev) || 0;
                        qty += ((cd[ig][col] || {}).qty) || 0;
                    }
                });
            });
            return { rev: rev, qty: qty };
        }
        function getTarget(matchList) {
            if (!matchList) return null;
            for (var i = 0; i < matchList.length; i++) {
                var p = pByIG[matchList[i]];
                if (p && p.has_target) return p;
            }
            return null;
        }

        var n = cols.length || 1;
        var rows = [];
        var total = { kind: 'total', label: 'Total', targetUnits: 0, targetRev: 0,
                      cells: cols.map(function () { return { rev: 0 }; }), avgRev: 0 };

        MATRIX_COMPANIES.forEach(function (co) {
            var coTotals  = matrix[co.tot] || {};
            var namedSets = co.igs.filter(function (r) { return r.m !== null; }).map(function (r) { return r.m; });
            var coRow = { kind: 'company', co: co, label: co.label, targetUnits: 0, targetRev: 0,
                          cells: cols.map(function (c) { return { rev: coTotals[c] || 0 }; }),
                          avgRev: matrix[co.avg] || 0 };
            var igRows = co.igs.map(function (igDef) {
                var p = getTarget(igDef.m);
                var cells = cols.map(function (col) {
                    var v = igDef.m === null ? getOthersVal(co.cos, namedSets, col) : getVal(co.cos, igDef.m, col);
                    return {
                        rev: v.rev, qty: v.qty,
                        tRev: (p && p.cell_targets)      ? (p.cell_targets[col] || 0)      : 0,
                        tQty: (p && p.cell_target_units) ? (p.cell_target_units[col] || 0) : 0,
                    };
                });
                var tU = p ? (p.period_target_units || 0) : 0;
                var tR = p ? (p.period_target || 0) : 0;
                coRow.targetUnits += tU;
                coRow.targetRev   += tR;
                return { kind: 'ig', co: co, label: igDef.d, targetUnits: tU, targetRev: tR,
                         avgPrice: (p && p.avg_price) || 0, cells: cells,
                         avgRev: cells.reduce(function (s, c) { return s + c.rev; }, 0) / n,
                         avgQty: cells.reduce(function (s, c) { return s + c.qty; }, 0) / n };
            });
            rows.push(coRow);
            rows = rows.concat(igRows);
            total.targetUnits += coRow.targetUnits;
            total.targetRev   += coRow.targetRev;
            total.avgRev      += coRow.avgRev;
            coRow.cells.forEach(function (c, i) { total.cells[i].rev += c.rev; });
        });
        rows.push(total);

        return {
            cols: cols,
            showAvg: currentMatrix === 'weekly',
            targetLabel: tp.label || defaultLabels[currentMatrix] || 'Weekly Target',
            targetRange: tp.from_date ? (tp.from_date === tp.to_date ? tp.from_date : tp.from_date + ' → ' + tp.to_date) : '',
            rows: rows,
        };
    }

    function cellClass(actual, target, prefix) {
        if (!target || target <= 0 || !nz(actual)) return '';
        var r = actual / target;
        var k = r >= 1 ? 'green' : r >= 0.7 ? 'amber' : 'red';
        return (prefix || '') + k;
    }

    function renderMatrix(containerId, matrix) {
        var el = rootEl.querySelector('#' + containerId);
        if (!el) return;
        if (!matrix || !matrix.columns || !matrix.columns.length) {
            el.innerHTML = '<p class="sd-empty">No data for this period.</p>';
            return;
        }

        var isQty = currentView === 'qty';
        var M     = buildMatrixModel(matrix);
        var esc   = frappe.utils.escape_html;
        var dash  = '—';
        function money(v) { return nz(v) ? fmtCurrency(v) : dash; }
        function units(v) { return nz(v) ? fmtQty(v) : dash; }
        var tgtTitle = esc(M.targetLabel + (M.targetRange ? ' · ' + M.targetRange : '')
                     + ' · monthly Territory target × (Monthly Distribution × 12)');

        var html = '<table class="sd-matrix"><thead><tr>';
        html += '<th class="sd-matrix-th-product">Company / Item Group</th>';
        html += '<th class="sd-matrix-th-static">Target Units</th>';
        html += '<th class="sd-matrix-th-static">Avg Price</th>';
        html += '<th class="sd-matrix-th-static" title="' + tgtTitle + '">' + esc(isQty ? 'Target Units' : M.targetLabel) + '</th>';
        M.cols.forEach(function (c) { html += '<th class="sd-matrix-th-period">' + esc(c) + '</th>'; });
        if (M.showAvg) html += '<th class="sd-matrix-th-avg">Avg (8 Wks)</th>';
        html += '</tr></thead><tbody>';

        M.rows.forEach(function (row) {
            var tgtCell = isQty ? units(row.targetUnits) : money(row.targetRev);
            if (row.kind === 'company') {
                var co = row.co, st = 'font-weight:700;color:' + co.color + ';';
                html += '<tr style="background:' + co.bg + ';border-top:2px solid ' + co.border + ';">';
                html += '<td class="sd-matrix-product" style="font-weight:800;color:' + co.color + ';border-right:1px solid #e2e8f0;">' + esc(row.label) + '</td>';
                html += '<td class="sd-matrix-num" style="' + st + '">' + units(row.targetUnits) + '</td>';
                html += '<td class="sd-matrix-num">' + dash + '</td>';
                html += '<td class="sd-matrix-num" style="' + st + '">' + tgtCell + '</td>';
                row.cells.forEach(function (c) { html += '<td class="sd-matrix-num" style="' + st + '">' + money(c.rev) + '</td>'; });
                if (M.showAvg) html += '<td class="sd-matrix-num sd-matrix-avg" style="color:' + co.color + ';">' + money(row.avgRev) + '</td>';
                html += '</tr>';
            } else if (row.kind === 'ig') {
                html += '<tr>';
                html += '<td class="sd-matrix-product" style="padding-left:24px;font-weight:500;color:#475569;">' + esc(row.label) + '</td>';
                html += '<td class="sd-matrix-num">' + units(row.targetUnits) + '</td>';
                html += '<td class="sd-matrix-num">' + money(row.avgPrice) + '</td>';
                html += '<td class="sd-matrix-num sd-matrix-target-rev">' + tgtCell + '</td>';
                row.cells.forEach(function (c) {
                    var val = isQty ? c.qty : c.rev, tgt = isQty ? c.tQty : c.tRev;
                    var title = tgt > 0 ? ' title="Target ' + esc(isQty ? fmtQty(tgt) : fmtCurrency(tgt)) + '"' : '';
                    html += '<td class="sd-matrix-num ' + cellClass(val, tgt, 'sd-cell-') + '"' + title + '>'
                          + (isQty ? units(val) : money(val)) + '</td>';
                });
                if (M.showAvg) html += '<td class="sd-matrix-num sd-matrix-avg">' + (isQty ? units(row.avgQty) : money(row.avgRev)) + '</td>';
                html += '</tr>';
            } else {
                html += '<tr class="sd-matrix-foot-grand-total"><td class="sd-matrix-product sd-matrix-foot-label">Total</td>';
                html += '<td class="sd-matrix-num sd-matrix-total-cell">' + units(row.targetUnits) + '</td>';
                html += '<td class="sd-matrix-num">' + dash + '</td>';
                html += '<td class="sd-matrix-num sd-matrix-total-cell">' + tgtCell + '</td>';
                row.cells.forEach(function (c) { html += '<td class="sd-matrix-num sd-matrix-total-cell">' + money(c.rev) + '</td>'; });
                if (M.showAvg) html += '<td class="sd-matrix-num sd-matrix-avg sd-matrix-total-cell">' + money(row.avgRev) + '</td>';
                html += '</tr>';
            }
        });

        html += '</tbody></table>';
        el.innerHTML = html;
    }

    function renderArMatrix(containerId, ar, cols) {
        var el = rootEl.querySelector('#' + containerId);
        if (!el) return;
        if (!ar || !cols || !cols.length) {
            el.innerHTML = '<p class="sd-empty">AR data loading…</p>';
            return;
        }

        var bal  = ar.balances   || {};
        var coll = ar.collected  || {};
        var pace = ar.pace_by_col || {};
        var avg  = ar.avg        || {};
        var rowT = ar.row_totals || {};
        var totalCols = ar.total_columns || cols;
        function inTotal(c) { return totalCols.indexOf(c) !== -1; }

        function arTd(v, cls) {
            return '<td class="sd-matrix-num' + (cls ? ' ' + cls : '') + '">'
                 + (v > 0 ? fmtCurrency(v) : '—') + '</td>';
        }

        function naTd() {
            return '<td class="sd-matrix-num" style="color:#94a3b8;font-style:italic;">N/A</td>';
        }

        var html = '<table class="sd-matrix"><thead><tr>';
        html += '<th class="sd-matrix-th-product">AR Category</th>';
        html += '<th class="sd-matrix-th-static">Outstanding Balance</th>';
        html += '<th class="sd-matrix-th-static">Monthly Pace</th>';
        cols.forEach(function(c) { html += '<th class="sd-matrix-th-period">' + frappe.utils.escape_html(c) + '</th>'; });
        html += '<th class="sd-matrix-th-avg">Total Collected</th>';
        html += '</tr></thead><tbody>';

        html += '<tr style="opacity:.5">';
        html += '<td class="sd-matrix-product" style="color:#94a3b8;text-decoration:line-through;">Total AR</td>';
        html += '<td class="sd-matrix-num" style="text-decoration:line-through;">' + fmtCurrency(bal.total||0) + '</td>';
        html += '<td class="sd-matrix-num">—</td>';
        cols.forEach(function(c){ html += arTd((coll.total||{})[c]||0); });
        html += arTd(rowT.total || 0);
        html += '</tr>';

        var colDates = ar.column_dates || [];
        function colIsVisible(idx) {
            var d = colDates[idx];
            return d && d[0] >= LEGACY_AR_START;
        }

        html += '<tr class="sd-ar-legacy">';
        html += '<td class="sd-matrix-product sd-ar-label-legacy">Legacy AR'
              + ' <span class="sd-ar-badge-legacy">pre-Jun 1</span></td>';
        if (showLegacyAR) {
            html += '<td class="sd-matrix-num" style="color:#dc2626;font-weight:800;">' + fmtCurrency(bal.legacy||0) + '</td>';
        } else {
            html += '<td class="sd-matrix-num" style="color:#94a3b8;font-style:italic;">N/A</td>';
        }
        html += '<td class="sd-matrix-num sd-matrix-target-rev">' + fmtCurrency(ar.legacy_monthly_target||400000) + '/mo</td>';
        cols.forEach(function(c, idx){ html += colIsVisible(idx) ? arTd(0) : naTd(); });
        html += naTd();
        html += '</tr>';

        html += '<tr style="background:#fff5f5;">';
        html += '<td class="sd-matrix-product" style="padding-left:20px;color:#dc2626;font-weight:600;">'
              + 'Total Legacy AR Collected</td>';
        html += '<td class="sd-matrix-num">—</td>';
        html += '<td class="sd-matrix-num sd-matrix-target-rev">' + fmtCurrency(ar.legacy_monthly_target||400000) + '/mo</td>';
        var legacyTotal = 0;
        cols.forEach(function(c, idx) {
            if (!colIsVisible(idx)) { html += naTd(); return; }
            var v = (coll.legacy||{})[c] || 0;
            var t = pace[c] || 0;
            var cls = '';
            if (v > 0 && t > 0) { var r = v/t; cls = r>=1 ? 'sd-cell-green' : r>=0.5 ? 'sd-cell-amber' : 'sd-cell-red'; }
            if (inTotal(c)) legacyTotal += v;
            html += '<td class="sd-matrix-num ' + cls + '">' + (v > 0 ? fmtCurrency(v) : '—') + '</td>';
        });
        html += arTd(legacyTotal);
        html += '</tr>';

        html += '<tr class="sd-ar-good">';
        html += '<td class="sd-matrix-product sd-ar-label-good">New AR'
              + ' <span class="sd-ar-badge-good">Jun 1+</span></td>';
        html += '<td class="sd-matrix-num" style="color:#059669;font-weight:700;">' + fmtCurrency(bal.new_ar||0) + '</td>';
        html += '<td class="sd-matrix-num">—</td>';
        var newTotal = 0;
        cols.forEach(function(c) {
            var v = (coll.new_ar||{})[c] || 0;
            if (inTotal(c)) newTotal += v;
            html += '<td class="sd-matrix-num' + (v > 0 ? ' sd-cell-green' : '') + '">'
                  + (v > 0 ? fmtCurrency(v) : '—') + '</td>';
        });
        html += arTd(newTotal);
        html += '</tr>';

        // Money received on Payment Entries but not applied to a Sales Invoice
        // (advances, over-payments, other references). Legacy + New AR +
        // Unallocated = Total Incoming in the Bank Incoming table.
        var unalloc = coll.unallocated;
        if (unalloc) {
            html += '<tr>';
            html += '<td class="sd-matrix-product" style="color:#64748b;font-weight:600;" '
                  + 'title="Received on Payment Entries but not allocated to a Sales Invoice">Unallocated receipts'
                  + ' <span style="font-size:10px;font-weight:500;color:#94a3b8;">not on an invoice</span></td>';
            html += '<td class="sd-matrix-num">—</td>';
            html += '<td class="sd-matrix-num">—</td>';
            var unTotal = 0;
            cols.forEach(function (c) {
                var v = unalloc[c] || 0;
                if (inTotal(c)) unTotal += v;
                html += '<td class="sd-matrix-num">' + (Math.abs(v) >= 0.005 ? fmtCurrency(v) : '—') + '</td>';
            });
            html += '<td class="sd-matrix-num">' + (Math.abs(unTotal) >= 0.005 ? fmtCurrency(unTotal) : '—') + '</td>';
            html += '</tr>';
        }

        html += '</tbody></table>';
        el.innerHTML = html;
    }

    function renderBankMatrix(containerId, data) {
        var el = rootEl.querySelector('#' + containerId);
        if (!el) return;
        if (!data || !data.columns || !data.columns.length) {
            el.innerHTML = '<p class="sd-empty">No bank data available.</p>';
            return;
        }

        var cols       = data.columns;
        var bankTot    = data.bank_totals  || {};
        var cashTot    = data.cash_totals  || {};
        var combined   = data.totals       || {};
        var bankGrand  = data.bank_grand   || 0;
        var cashGrand  = data.cash_grand   || 0;
        var grandTotal = data.grand_total  || 0;

        function row(label, color, totalsObj, grand) {
            var html = '<tr>';
            html += '<td class="sd-matrix-product" style="font-weight:700;color:' + color + ';">' + label + '</td>';
            cols.forEach(function(c) {
                var v = totalsObj[c] || 0;
                html += '<td class="sd-matrix-num' + (v > 0 ? ' sd-cell-green' : '') + '">'
                      + (v > 0 ? fmtCurrency(v) : '—') + '</td>';
            });
            html += '<td class="sd-matrix-num sd-matrix-avg" style="color:' + color + ';font-weight:700;">'
                  + (grand > 0 ? fmtCurrency(grand) : '—') + '</td>';
            html += '</tr>';
            return html;
        }

        var html = '<table class="sd-matrix"><thead><tr>';
        html += '<th class="sd-matrix-th-product">Category</th>';
        cols.forEach(function(c) { html += '<th class="sd-matrix-th-period">' + frappe.utils.escape_html(c) + '</th>'; });
        html += '<th class="sd-matrix-th-avg">' + (currentMatrix === 'monthly' ? 'YTD Total' : 'Total') + '</th>';
        html += '</tr></thead><tbody>';

        html += row('Bank Incoming', '#0891b2', bankTot, bankGrand);
        html += row('Cash Incoming', '#059669', cashTot, cashGrand);

        html += '<tr class="sd-matrix-foot-grand-total">';
        html += '<td class="sd-matrix-product sd-matrix-foot-label">Total Incoming</td>';
        cols.forEach(function(c) {
            var v = combined[c] || 0;
            html += '<td class="sd-matrix-num sd-matrix-total-cell">'
                  + (v > 0 ? fmtCurrency(v) : '—') + '</td>';
        });
        html += '<td class="sd-matrix-num sd-matrix-avg sd-matrix-total-cell">'
              + (grandTotal > 0 ? fmtCurrency(grandTotal) : '—') + '</td>';
        html += '</tr>';

        html += '</tbody></table>';
        el.innerHTML = html;
    }

    function downloadCSV() {
        var matrix = matrixCache[currentMatrix];
        if (!matrix || !matrix.columns || !matrix.products) {
            frappe.msgprint('No data to export yet.'); return;
        }

        // Same rows, targets and totals as the on-screen matrix. The TSBC
        // target is the Fresh Frozen Main Territory row; Master Touch and
        // LA Canna sales are already inside the Motley Terpz row, so the
        // Total row is Motley Terpz + TSBC Ranch with nothing counted twice.
        var isQty = currentView === 'qty';
        var M     = buildMatrixModel(matrix);

        function he(s) {
            return String(s == null ? '' : s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');
        }
        function money(v) {
            return nz(v) ? '$ ' + parseFloat(v).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 }) : '—';
        }
        function units(v) {
            return nz(v) ? parseFloat(v).toLocaleString(undefined, { maximumFractionDigits: 2 }) : '—';
        }
        function td(txt, cls, style) {
            return '<td' + (cls ? ' class="' + cls + '"' : '') + (style ? ' style="' + style + '"' : '') + '>' + he(txt) + '</td>';
        }
        function th(txt, cls) { return '<td class="hdr' + (cls ? ' ' + cls : '') + '">' + he(txt) + '</td>'; }

        var periodLabel = currentMatrix.charAt(0).toUpperCase() + currentMatrix.slice(1);
        var dateStr     = new Date().toLocaleDateString(undefined, { year:'numeric', month:'short', day:'numeric' });
        var tgtColLabel = isQty ? M.targetLabel.replace('Target', 'Target Units') : M.targetLabel;
        var totalCols   = 4 + M.cols.length + (M.showAvg ? 1 : 0);

        var html = [
            '<html xmlns:o="urn:schemas-microsoft-com:office:office"',
            '      xmlns:x="urn:schemas-microsoft-com:office:excel"',
            '      xmlns="http://www.w3.org/TR/REC-html40">',
            '<head><meta charset="UTF-8">',
            '<!--[if gte mso 9]><xml><x:ExcelWorkbook><x:ExcelWorksheets><x:ExcelWorksheet>',
            '<x:Name>Sales Target</x:Name>',
            '<x:WorksheetOptions><x:FreezePanes/><x:FrozenNoSplit/>',
            '<x:SplitHorizontal>4</x:SplitHorizontal><x:TopRowBottomPane>4</x:TopRowBottomPane>',
            '</x:WorksheetOptions></x:ExcelWorksheet></x:ExcelWorksheets></x:ExcelWorkbook></xml><![endif]-->',
            '<style>',
            'body{font-family:Calibri,Arial,sans-serif;font-size:11pt;}',
            'table{border-collapse:collapse;width:100%;}',
            'td,th{border:1px solid #d1d5db;padding:5px 10px;vertical-align:middle;}',
            '.title{background:#1e293b;color:#fff;font-size:14pt;font-weight:700;border:none;padding:10px 14px;}',
            '.sub{background:#334155;color:#94a3b8;font-size:9pt;border:none;padding:4px 14px;}',
            '.hdr{background:#1e293b;color:#fff;font-weight:700;font-size:10pt;text-align:center;white-space:nowrap;}',
            '.hdr-left{text-align:left;}',
            '.num{text-align:right;font-family:"Courier New",monospace;font-size:10pt;white-space:nowrap;}',
            '.tgt{background:#f5f0ff;font-weight:600;}',
            '.green{color:#065f46;background:#d1fae5;}',
            '.red{color:#991b1b;background:#fee2e2;}',
            '.amber{color:#92400e;background:#fef3c7;}',
            '.lbl{font-weight:600;white-space:nowrap;}',
            '.dim{color:#94a3b8;}',
            '.total td{background:#1e293b;color:#fff;font-weight:700;}',
            '</style></head><body>',
        ].join('\n');

        html += '<table>';
        html += '<tr><td class="title" colspan="' + totalCols + '">Sales Target - Matt &mdash; ' + he(periodLabel) + ' View</td></tr>';
        html += '<tr><td class="sub" colspan="' + totalCols + '">Exported ' + he(dateStr) + ' &nbsp;&bull;&nbsp; '
              + he(isQty ? 'Quantity View' : 'Revenue View') + ' &nbsp;&bull;&nbsp; '
              + he(M.targetLabel + (M.targetRange ? ' = ' + M.targetRange : '')) + ' &nbsp;&bull;&nbsp; '
              + 'Targets: monthly Territory targets &times; (Monthly Distribution &times; 12) &nbsp;&bull;&nbsp; returns deducted &nbsp;&bull;&nbsp; weeks Mon&ndash;Sun</td></tr>';
        html += '<tr><td colspan="' + totalCols + '" style="border:none;height:4px;background:#fff;"></td></tr>';

        html += '<tr>';
        html += th('Company / Item Group', 'hdr-left');
        html += th('Target Units');
        html += th('Avg Price');
        html += th(tgtColLabel);
        M.cols.forEach(function (c) { html += th(c); });
        if (M.showAvg) html += th('Avg (8 Wks)');
        html += '</tr>';

        M.rows.forEach(function (row) {
            var tgtCell = isQty ? units(row.targetUnits) : money(row.targetRev);
            if (row.kind === 'company') {
                var st = 'background:' + row.co.xbg + ';color:' + row.co.color + ';font-weight:700;border-top:2px solid ' + row.co.border + ';';
                html += '<tr>';
                html += td(row.label, 'lbl', st);
                html += td(units(row.targetUnits), 'num', st);
                html += td('—', 'num', st);
                html += td(tgtCell, 'num', st);
                row.cells.forEach(function (c) { html += td(money(c.rev), 'num', st); });
                if (M.showAvg) html += td(money(row.avgRev), 'num', st);
                html += '</tr>';
            } else if (row.kind === 'ig') {
                html += '<tr>';
                html += td(row.label, 'lbl', 'padding-left:22px;');
                html += td(units(row.targetUnits), 'num dim');
                html += td(money(row.avgPrice), 'num dim');
                html += td(tgtCell, 'num tgt');
                row.cells.forEach(function (c) {
                    var val = isQty ? c.qty : c.rev, tgt = isQty ? c.tQty : c.tRev;
                    var cls = cellClass(val, tgt, '');
                    html += td(isQty ? units(val) : money(val), 'num' + (cls ? ' ' + cls : ''));
                });
                if (M.showAvg) html += td(isQty ? units(row.avgQty) : money(row.avgRev), 'num');
                html += '</tr>';
            } else {
                html += '<tr class="total">';
                html += td('Total', 'lbl');
                html += td(units(row.targetUnits), 'num');
                html += td('', 'num');
                html += td(tgtCell, 'num');
                row.cells.forEach(function (c) { html += td(money(c.rev), 'num'); });
                if (M.showAvg) html += td(money(row.avgRev), 'num');
                html += '</tr>';
            }
        });

        html += '</table></body></html>';

        var blob = new Blob([html], { type: 'application/vnd.ms-excel;charset=utf-8;' });
        var url  = URL.createObjectURL(blob);
        var a    = document.createElement('a');
        a.href   = url;
        a.download = 'Sales_Target_Matt_' + periodLabel + '_' + new Date().toISOString().slice(0,10) + '.xls';
        document.body.appendChild(a);
        a.click();
        document.body.removeChild(a);
        URL.revokeObjectURL(url);
    }

    function loadAll(period) {
        setPeriodUI(period);
        var territory = (rootEl.querySelector('#sd-territory') || {}).value || '';

        ['sd-kpi-target','sd-kpi-actual','sd-kpi-variance','sd-kpi-pending'].forEach(shimmerKpi);
        shimmerEl('sd-matrix');

        frappe.call({
            method: API + 'get_sales_dashboard_data',
            args: { period: period, territory: territory || null, matt: 1 },
            callback: function (r) {
                if (!r.message) return;
                var d = r.message, k;
                k = rootEl.querySelector('#sd-kpi-target');
                if (k) { k.textContent = fmtCurrency(d.total_target_rev); k.classList.add('loaded'); }
                k = rootEl.querySelector('#sd-kpi-target-sub');
                if (k) k.textContent = (d.products.length || 0) + ' product line' + (d.products.length !== 1 ? 's' : '') + ' · FY ' + (d.fiscal_year || '—');
                k = rootEl.querySelector('#sd-kpi-actual');
                if (k) { k.textContent = fmtCurrency(d.total_actual_rev); k.classList.add('loaded'); }
                k = rootEl.querySelector('#sd-kpi-actual-sub');
                if (k) k.textContent = d.from_date + ' → ' + d.to_date;
                k = rootEl.querySelector('#sd-kpi-variance');
                if (k) { k.textContent = (d.total_variance >= 0 ? '+' : '') + fmtCurrency(d.total_variance); k.classList.add('loaded'); }
                var vc = rootEl.querySelector('#sd-variance-card');
                if (vc) vc.style.setProperty('--kc', d.on_target ? 'var(--sd-emerald)' : 'var(--sd-rose)');
                k = rootEl.querySelector('#sd-kpi-variance-sub');
                if (k) k.textContent = (d.total_variance_pct >= 0 ? '+' : '') + (d.total_variance_pct || 0).toFixed(1) + '% vs pro-rated target';
                k = rootEl.querySelector('#sd-kpi-pending');
                if (k) { k.textContent = d.pending_invoices || 0; k.classList.add('loaded'); }
            }
        });

        frappe.call({
            method: API + 'get_matt_sales_matrix',
            args: { territory: territory || null },
            callback: function (r) {
                if (!r.message) return;
                matrixCache = {
                    monthly: r.message.monthly,
                    weekly:  r.message.weekly,
                    daily:   r.message.daily,
                };
                renderMatrix('sd-matrix', matrixCache[currentMatrix]);
            },
            error: function () {
                var el = rootEl.querySelector('#sd-matrix');
                if (el) el.innerHTML = '<p class="sd-empty">Error loading data.</p>';
            }
        });

        arMatrixCache = {};
        bankMatrixCache = {};
        loadPeriodMatrices(currentMatrix);
    }

    function loadTerritories() {
        frappe.call({
            method: API + 'get_sales_territories',
            callback: function (r) {
                var sel = rootEl.querySelector('#sd-territory');
                if (!sel || !r.message || !r.message.length) return;
                r.message.forEach(function (t) {
                    var opt = document.createElement('option');
                    opt.value = opt.textContent = t.name;
                    sel.appendChild(opt);
                });
                sel.value = r.message[0].name;
                loadAll(currentPeriod);
            }
        });
    }

    rootEl.querySelectorAll('.sd-mtx-btn').forEach(function (btn) {
        btn.addEventListener('click', function () { setMatrixUI(btn.dataset.mtx); });
    });
    rootEl.querySelectorAll('.sd-view-btn').forEach(function (btn) {
        btn.addEventListener('click', function () { setViewUI(btn.dataset.view); });
    });
    rootEl.querySelectorAll('.sd-period-btn').forEach(function (btn) {
        btn.addEventListener('click', function () { currentPeriod = btn.dataset.period; loadAll(currentPeriod); });
    });
    var terrSel = rootEl.querySelector('#sd-territory');
    if (terrSel) terrSel.addEventListener('change', function () { loadAll(currentPeriod); });

    setMatrixUI(currentMatrix);
    setPeriodUI(currentPeriod);
    loadTerritories();

    frappe.require([
        '/assets/cannabis_management/css/sales_overview_section.css',
        '/assets/cannabis_management/js/sales_overview_section.js'
    ], function () {
        cannabis_management.sales_overview.render(
            rootEl.querySelector('#sd-sales-overview'),
            { show_title: false }
        );
    });

    page.set_primary_action('Refresh', function () { loadAll(currentPeriod); }, 'refresh');
};

function getMattDashboardHTML() {
    return `
    <div class="sd-dash">
      <div class="sd-header">
        <div class="sd-header-left">
          <div class="sd-label">Motley Terpz</div>
          <h1>Sales Dashboard <span style="font-size:16px;font-weight:500;color:#64748b;">— Matt</span></h1>
          <p class="sd-subtitle">Targets vs actuals — <span class="sd-greeting"></span></p>
        </div>
        <div class="sd-header-right">
          <div class="sd-territory-wrap">
            <label class="sd-territory-label">Territory</label>
            <select id="sd-territory" class="sd-territory-select">
              <option value="">Select territory…</option>
            </select>
          </div>
          <button class="sd-refresh-btn" onclick="window.mattSalesDash && window.mattSalesDash.reload()">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M4 4v5h.582m15.356 2A8.001 8.001 0 004.582 9m0 0H9m11 11v-5h-.581m0 0a8.003 8.003 0 01-15.357-2m15.357 2H15"/></svg>
            Refresh
          </button>
        </div>
      </div>

      <div class="sd-period-bar">
        <div class="sd-period-toggle">
          <button class="sd-period-btn" data-period="daily">Today</button>
          <button class="sd-period-btn active" data-period="weekly">This Week</button>
          <button class="sd-period-btn" data-period="monthly">This Month</button>
          <button class="sd-period-btn" data-period="last_month">Last Month</button>
        </div>
        <div class="sd-period-label" id="sd-period-label">This Week</div>
      </div>

      <div class="sd-section-title">
        <span class="sd-section-icon"><svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M9 19v-6a2 2 0 00-2-2H5a2 2 0 00-2 2v6a2 2 0 002 2h2a2 2 0 002-2zm0 0V9a2 2 0 012-2h2a2 2 0 012 2v10m-6 0a2 2 0 002 2h2a2 2 0 002-2m0 0V5a2 2 0 012-2h2a2 2 0 012 2v14a2 2 0 01-2 2h-2a2 2 0 01-2-2z"/></svg></span>
        At a Glance
      </div>
      <div class="sd-kpi-grid">
        <div class="sd-kpi-card" style="--kc:var(--sd-violet)">
          <div class="sd-kpi-accent"></div>
          <div class="sd-kpi-label" id="sd-target-label">Pro-rated Target</div>
          <div class="sd-kpi-value" id="sd-kpi-target"><span class="sd-loader"></span></div>
          <div class="sd-kpi-sub" id="sd-kpi-target-sub">loading…</div>
        </div>
        <div class="sd-kpi-card" style="--kc:var(--sd-emerald)">
          <div class="sd-kpi-accent"></div>
          <div class="sd-kpi-label">Actual Revenue</div>
          <div class="sd-kpi-value" id="sd-kpi-actual"><span class="sd-loader"></span></div>
          <div class="sd-kpi-sub" id="sd-kpi-actual-sub">loading…</div>
        </div>
        <div class="sd-kpi-card" id="sd-variance-card" style="--kc:var(--sd-emerald)">
          <div class="sd-kpi-accent"></div>
          <div class="sd-kpi-label">Variance</div>
          <div class="sd-kpi-value" id="sd-kpi-variance"><span class="sd-loader"></span></div>
          <div class="sd-kpi-sub" id="sd-kpi-variance-sub">vs pro-rated target</div>
        </div>
        <div class="sd-kpi-card" style="--kc:var(--sd-amber)">
          <div class="sd-kpi-accent"></div>
          <div class="sd-kpi-label">Draft Invoices</div>
          <div class="sd-kpi-value" id="sd-kpi-pending"><span class="sd-loader"></span></div>
          <div class="sd-kpi-sub">open drafts · target: 0</div>
        </div>
      </div>

      <div class="sd-matrix-bar">
        <div class="sd-section-title" style="margin:0">
          <span class="sd-section-icon"><svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="4" width="18" height="18" rx="2" ry="2"/><line x1="16" y1="2" x2="16" y2="6"/><line x1="8" y1="2" x2="8" y2="6"/><line x1="3" y1="10" x2="21" y2="10"/></svg></span>
          <span id="sd-matrix-title">Weekly Revenue Matrix</span>
        </div>
        <div class="sd-matrix-controls">
          <div class="sd-view-toggle">
            <button class="sd-view-btn active" data-view="value">$ Value</button>
            <button class="sd-view-btn" data-view="qty">Qty</button>
          </div>
          <button class="sd-export-btn" onclick="window.mattSalesDash && window.mattSalesDash.exportExcel()" title="Export to Excel">
            <svg viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 15v4a2 2 0 01-2 2H5a2 2 0 01-2-2v-4"/><polyline points="7 10 12 15 17 10"/><line x1="12" y1="15" x2="12" y2="3"/></svg>
            Export
          </button>
          <div class="sd-mtx-toggle">
            <button class="sd-mtx-btn" data-mtx="monthly">Monthly</button>
            <button class="sd-mtx-btn active" data-mtx="weekly">Weekly</button>
            <button class="sd-mtx-btn" data-mtx="daily">Daily</button>
          </div>
        </div>
      </div>
      <div class="sd-matrix-card">
        <div id="sd-matrix" class="sd-matrix-wrap"><div class="sd-loading"><div class="sd-spinner"></div></div></div>
      </div>

      <div class="sd-matrix-bar" style="margin-top:28px;">
        <div class="sd-section-title" style="margin:0">
          <span class="sd-section-icon"><svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="2" y="5" width="20" height="14" rx="2"/><line x1="2" y1="10" x2="22" y2="10"/></svg></span>
          <span>Bank Incoming</span>
        </div>
        <div class="sd-matrix-controls">
          <span id="sd-bank-caption" style="font-size:11px;color:var(--sd-text-muted);padding:4px 8px;background:#f8fafc;border-radius:6px;">YTD monthly + last 4 weeks &middot; bank &amp; cash receipts</span>
        </div>
      </div>
      <div class="sd-matrix-card">
        <div id="sd-bank-matrix" class="sd-matrix-wrap"><div class="sd-loading"><div class="sd-spinner"></div></div></div>
      </div>

      <div class="sd-matrix-bar" style="margin-top:28px;">
        <div class="sd-section-title" style="margin:0">
          <span class="sd-section-icon"><svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M12 2C6.48 2 2 6.48 2 12s4.48 10 10 10 10-4.48 10-10S17.52 2 12 2zm1 15h-2v-6h2v6zm0-8h-2V7h2v2z"/></svg></span>
          <span>AR Tracking Matrix</span>
        </div>
        <div class="sd-matrix-controls">
          <span style="font-size:11px;color:var(--sd-text-muted);padding:4px 8px;background:#f8fafc;border-radius:6px;">Legacy target: $400k/month</span>
        </div>
      </div>
      <div class="sd-matrix-card">
        <div id="sd-ar-matrix" class="sd-matrix-wrap"><div class="sd-loading"><div class="sd-spinner"></div></div></div>
      </div>

      <div class="sd-matrix-bar" style="margin-top:28px;">
        <div class="sd-section-title" style="margin:0">
          <span class="sd-section-icon"><svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><line x1="12" y1="1" x2="12" y2="23"/><path d="M17 5H9.5a3.5 3.5 0 000 7h5a3.5 3.5 0 010 7H6"/></svg></span>
          <span>Sales Overview</span>
        </div>
        <div class="sd-matrix-controls">
          <span style="font-size:11px;color:var(--sd-text-muted);padding:4px 8px;background:#f8fafc;border-radius:6px;">Invoices, orders, delivery notes &amp; payments &middot; excl. intercompany</span>
        </div>
      </div>
      <div id="sd-sales-overview"><div class="sd-loading"><div class="sd-spinner"></div></div></div>

    </div>
    `;
}
