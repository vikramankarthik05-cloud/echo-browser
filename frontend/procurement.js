/* Echo 14-Stage End-to-End Procurement Management Module */
(function () {
  "use strict";

  let activeProcTab = "dashboard";
  let prFilters = { search: "", status: "", department: "", stage: "", page: 1 };
  let selectedPrId = null;
  let cachedVendors = [];
  let cachedOfficers = [];
  let cachedStock = [];

  const STAGE_NAMES = {
    1: "1. Purchase Requisition",
    2: "2. HOD PR Approval",
    3: "3. Procurement Queue",
    4: "4. Officer Assignment",
    5: "5. RFQ & Quotations",
    6: "6. Technical Evaluation",
    7: "7. Commercial Evaluation",
    8: "8. Comparative Statement",
    9: "9. Procurement Approval",
    10: "10. Final HOD Approval",
    11: "11. PO Creation",
    12: "12. Goods Receipt & Stock",
    13: "13. Invoice & 3-Way Match",
    14: "14. Process Complete",
  };

  function role() {
    return window.ERP.currentUser ? window.ERP.currentUser.role : "";
  }

  function init() {
    const usersBtn = document.getElementById("proc-tab-users-btn");
    if (role() === "ADMIN") {
      usersBtn.classList.remove("hidden");
    } else {
      usersBtn.classList.add("hidden");
    }
    bindSubtabs();
    switchProcTab(activeProcTab);
  }

  function bindSubtabs() {
    const bar = document.getElementById("proc-subtab-bar");
    if (bar.dataset.bound) return;
    bar.dataset.bound = "1";
    bar.querySelectorAll(".subtab-btn").forEach(btn => {
      btn.addEventListener("click", () => switchProcTab(btn.dataset.procTab));
    });
  }

  function switchProcTab(tab) {
    activeProcTab = tab;
    document.querySelectorAll("#proc-subtab-bar .subtab-btn").forEach(b => {
      b.classList.toggle("active", b.dataset.procTab === tab);
    });
    document.querySelectorAll(".proc-tab").forEach(el => el.classList.add("hidden"));
    document.getElementById(`proc-tab-${tab}`).classList.remove("hidden");

    if (tab === "dashboard") loadDashboard();
    if (tab === "prs") loadPRWorkspace();
    if (tab === "vendors") loadVendorsAndStock();
    if (tab === "reports") loadReportsAndAudit();
    if (tab === "users") loadUsersAdmin();
  }

  // ---- 1. BPM FLOWCHART & KPI DASHBOARD ----
  async function loadDashboard() {
    const container = document.getElementById("proc-tab-dashboard");
    try {
      const data = await window.ERP.api("/api/procurement/dashboard/");
      const k = data.kpis;
      container.innerHTML = `
        <div class="kpi-grid">
          <div class="kpi-card"><div class="kpi-label">Total Requisitions</div><div class="kpi-value">${k.total_prs}</div><div class="kpi-sub">${k.active_prs} Active | ${k.completed_prs} Complete</div></div>
          <div class="kpi-card"><div class="kpi-label">Pending HOD Queue</div><div class="kpi-value">${k.pending_hod_queue}</div><div class="kpi-sub">Stage 2 sign-off</div></div>
          <div class="kpi-card"><div class="kpi-label">Procurement Queue</div><div class="kpi-value">${k.proc_queue}</div><div class="kpi-sub">Stage 3 awaiting officer</div></div>
          <div class="kpi-card"><div class="kpi-label">Invoice Exceptions</div><div class="kpi-value" style="color:${k.invoice_exceptions > 0 ? "var(--danger)" : "var(--success)"}">${k.invoice_exceptions}</div><div class="kpi-sub">Stage 13 3-way holds</div></div>
          <div class="kpi-card"><div class="kpi-label">Estimated PR Spend</div><div class="kpi-value">${window.ERP.formatINR(k.total_estimated_spend)}</div><div class="kpi-sub">Across visible PRs</div></div>
          <div class="kpi-card"><div class="kpi-label">Issued PO Value</div><div class="kpi-value">${window.ERP.formatINR(k.total_po_spend)}</div><div class="kpi-sub">Stock Value: ${window.ERP.formatINR(k.total_stock_value)}</div></div>
        </div>

        <div class="card">
          <div class="toolbar">
            <div>
              <h3 class="card-title" style="margin-bottom:2px;">Live 14-Stage BPM Process Flowchart</h3>
              <p class="muted-text" style="margin:0;">Click any stage node to filter Requisitions in that stage</p>
            </div>
            <button type="button" class="btn btn-outline btn-sm" id="bpm-refresh-btn">Refresh Live Metrics</button>
          </div>
          <div class="bpm-grid">
            ${data.bpm_stages.map(s => `
              <div class="bpm-node ${s.stage === 14 ? "done-stage" : (s.count > 0 ? "active-stage" : "")}" data-stage="${s.stage}">
                <div class="bpm-stage-num">STAGE ${s.stage}</div>
                <div class="bpm-stage-name">${window.ERP.escapeHtml(s.name)}</div>
                <div class="bpm-stage-count">${s.count}</div>
              </div>
            `).join("")}
          </div>

          <h4 style="margin:18px 0 6px;font-size:13px;color:var(--text-secondary);">8 Decision &amp; Exception Branches</h4>
          <div class="branch-grid">
            ${data.bpm_branches.map(b => `
              <div class="branch-pill">
                <span>${window.ERP.escapeHtml(b.label)}</span>
                <span class="badge badge-${b.severity === "error" ? "danger" : (b.severity === "warning" ? "warning" : "info")}">${b.count}</span>
              </div>
            `).join("")}
          </div>
        </div>
      `;

      document.getElementById("bpm-refresh-btn").addEventListener("click", loadDashboard);
      container.querySelectorAll(".bpm-node").forEach(node => {
        node.addEventListener("click", () => {
          prFilters.stage = node.dataset.stage;
          prFilters.page = 1;
          selectedPrId = null;
          switchProcTab("prs");
        });
      });
    } catch (err) {
      container.innerHTML = `<div class="alert alert-error">${window.ERP.escapeHtml(err.message)}</div>`;
    }
  }

  // ---- 2. REQUISITIONS & 14-STAGE WORKBENCH ----
  async function loadPRWorkspace() {
    const container = document.getElementById("proc-tab-prs");
    if (selectedPrId) {
      await renderPRDetail(selectedPrId);
      return;
    }

    const canCreatePR = ["ADMIN", "REQUESTER"].includes(role());
    container.innerHTML = `
      <div class="card">
        <div class="toolbar">
          <div class="toolbar-left">
            <input type="text" id="pr-search" class="input-search" placeholder="Search PR#, title, requester..." value="${window.ERP.escapeHtml(prFilters.search)}" />
            <select id="pr-stage-filter">
              <option value="">All 14 Stages</option>
              ${Object.entries(STAGE_NAMES).map(([num, name]) => `<option value="${num}" ${String(prFilters.stage) === String(num) ? "selected" : ""}>${name}</option>`).join("")}
            </select>
            <select id="pr-dept-filter">
              <option value="">All Depts</option>
              ${["IT", "Finance", "Procurement", "Operations", "Warehouse", "HR"].map(d => `<option value="${d}" ${prFilters.department === d ? "selected" : ""}>${d}</option>`).join("")}
            </select>
            <button type="button" class="btn btn-outline btn-sm" id="pr-clear-filters">Clear</button>
          </div>
          ${canCreatePR ? `<button type="button" class="btn btn-primary" id="new-pr-btn">New Purchase Requisition</button>` : ""}
        </div>

        <div class="table-responsive">
          <table class="data-table">
            <thead>
              <tr>
                <th>PR Number</th>
                <th>Title</th>
                <th>Dept</th>
                <th>Requester</th>
                <th>Priority</th>
                <th>Stage</th>
                <th>Status</th>
                <th>Assigned Officer</th>
                <th class="text-right">Est. Total</th>
                <th class="text-right">Action</th>
              </tr>
            </thead>
            <tbody id="pr-list-body"><tr><td colspan="10" class="empty-state">Loading requisitions...</td></tr></tbody>
          </table>
        </div>
        <div class="pagination-bar" id="pr-pagination"></div>
      </div>
    `;

    const fetchList = async () => {
      const params = new URLSearchParams({ page: prFilters.page, page_size: 10 });
      if (prFilters.search) params.set("search", prFilters.search);
      if (prFilters.stage) params.set("stage", prFilters.stage);
      if (prFilters.department) params.set("department", prFilters.department);
      try {
        const res = await window.ERP.api(`/api/procurement/prs/?${params.toString()}`);
        const rows = res.results || [];
        const tbody = document.getElementById("pr-list-body");
        if (!rows.length) {
          tbody.innerHTML = `<tr><td colspan="10" class="empty-state">No Purchase Requisitions match your filter or role scope.</td></tr>`;
        } else {
          tbody.innerHTML = rows.map(pr => `
            <tr>
              <td><code>${window.ERP.escapeHtml(pr.pr_number)}</code></td>
              <td><strong>${window.ERP.escapeHtml(pr.title)}</strong></td>
              <td>${window.ERP.escapeHtml(pr.department)}</td>
              <td>${window.ERP.escapeHtml(pr.requester_name)}</td>
              <td><span class="badge badge-${pr.priority === "Urgent" ? "danger" : (pr.priority === "High" ? "warning" : "neutral")}">${window.ERP.escapeHtml(pr.priority)}</span></td>
              <td><strong>Stage ${pr.current_stage}/14</strong></td>
              <td>${window.ERP.statusBadge(pr.status)}</td>
              <td>${window.ERP.escapeHtml(pr.assigned_officer_name || "Unassigned")}</td>
              <td class="text-right num">${window.ERP.formatINR(pr.estimated_total)}</td>
              <td class="text-right">
                <button class="btn btn-primary btn-sm" onclick="window.ProcurementApp.openPR(${pr.id})">Open Workbench</button>
              </td>
            </tr>
          `).join("");
        }
        document.getElementById("pr-pagination").innerHTML = `
          <span>Showing page ${res.page} of ${res.total_pages} (${res.count} total PRs)</span>
          <div style="display:flex;gap:6px;">
            <button class="btn btn-outline btn-sm" ${res.page <= 1 ? "disabled" : ""} id="pr-prev-page">Previous</button>
            <button class="btn btn-outline btn-sm" ${res.page >= res.total_pages ? "disabled" : ""} id="pr-next-page">Next</button>
          </div>
        `;
        const prev = document.getElementById("pr-prev-page");
        const next = document.getElementById("pr-next-page");
        if (prev) prev.addEventListener("click", () => { prFilters.page--; fetchList(); });
        if (next) next.addEventListener("click", () => { prFilters.page++; fetchList(); });
      } catch (err) {
        window.ERP.toast(err.message, "error");
      }
    };

    document.getElementById("pr-search").addEventListener("input", (e) => { prFilters.search = e.target.value.trim(); prFilters.page = 1; fetchList(); });
    document.getElementById("pr-stage-filter").addEventListener("change", (e) => { prFilters.stage = e.target.value; prFilters.page = 1; fetchList(); });
    document.getElementById("pr-dept-filter").addEventListener("change", (e) => { prFilters.department = e.target.value; prFilters.page = 1; fetchList(); });
    document.getElementById("pr-clear-filters").addEventListener("click", () => {
      prFilters = { search: "", status: "", department: "", stage: "", page: 1 };
      loadPRWorkspace();
    });
    const newBtn = document.getElementById("new-pr-btn");
    if (newBtn) newBtn.addEventListener("click", () => openPRFormModal());

    fetchList();
  }

  async function openPRFormModal(existingPr = null) {
    if (!cachedStock.length) {
      try { cachedStock = await window.ERP.api("/api/procurement/stock/"); } catch (_) {}
    }
    const defaultDept = (window.ERP.currentUser && window.ERP.currentUser.department) || "IT";
    window.ERP.openModal(existingPr ? `Edit PR ${existingPr.pr_number}` : "Create Purchase Requisition (Stage 1)", `
      <form id="pr-create-form" class="stack-form">
        <div class="form-row-2">
          <div class="form-group"><label>PR Title</label><input id="prf-title" required value="${window.ERP.escapeHtml(existingPr ? existingPr.title : "")}" placeholder="e.g. Enterprise Network Switches" /></div>
          <div class="form-group"><label>Department</label>
            <select id="prf-dept">
              ${["IT", "Finance", "Procurement", "Operations", "Warehouse", "HR"].map(d =>
                `<option value="${d}" ${(existingPr ? existingPr.department : defaultDept) === d ? "selected" : ""}>${d}</option>`
              ).join("")}
            </select>
          </div>
        </div>
        <div class="form-row-3">
          <div class="form-group"><label>Priority</label>
            <select id="prf-priority">
              ${["Low", "Medium", "High", "Urgent"].map(p => `<option value="${p}" ${existingPr && existingPr.priority === p ? "selected" : ""}>${p}</option>`).join("")}
            </select>
          </div>
          <div class="form-group"><label>Required By</label><input type="date" id="prf-date" value="${existingPr && existingPr.required_by_date ? existingPr.required_by_date : ""}" /></div>
          <div class="form-group"><label>Budget Code</label><input id="prf-budget" value="${window.ERP.escapeHtml(existingPr ? existingPr.budget_code : "CAPEX-2026")}" /></div>
        </div>
        <div class="form-group"><label>Business Justification</label><textarea id="prf-just" rows="2">${window.ERP.escapeHtml(existingPr ? existingPr.justification : "")}</textarea></div>
        <div class="card" style="padding:12px;margin-bottom:0;">
          <div class="toolbar" style="margin-bottom:8px;">
            <strong>PR Line Items</strong>
            <button type="button" class="btn btn-secondary btn-sm" id="prf-add-line">Add Line Item</button>
          </div>
          <div id="prf-lines" class="stack-form"></div>
        </div>
        <div style="display:flex;gap:10px;justify-content:flex-end;">
          <button type="submit" data-submit="false" class="btn btn-secondary">Save as Draft</button>
          <button type="submit" data-submit="true" class="btn btn-primary">Submit to HOD (Stage 2)</button>
        </div>
      </form>
    `);

    const linesBox = document.getElementById("prf-lines");
    function addLine(item = null) {
      const div = document.createElement("div");
      div.className = "form-row-3";
      div.innerHTML = `
        <input type="text" class="prl-name" placeholder="Item Name" required value="${window.ERP.escapeHtml(item ? item.item_name : "")}" />
        <input type="number" step="0.01" class="prl-qty" placeholder="Qty" required value="${item ? item.quantity : "1"}" />
        <input type="number" step="0.01" class="prl-price" placeholder="Est. Unit Price (INR)" required value="${item ? item.estimated_unit_price : "5000"}" />
      `;
      linesBox.appendChild(div);
    }
    if (existingPr && existingPr.line_items && existingPr.line_items.length) {
      existingPr.line_items.forEach(addLine);
    } else {
      addLine();
    }
    document.getElementById("prf-add-line").addEventListener("click", () => addLine());

    let submitFlag = false;
    document.querySelectorAll("#pr-create-form button[type=submit]").forEach(btn => {
      btn.addEventListener("click", () => { submitFlag = btn.dataset.submit === "true"; });
    });

    document.getElementById("pr-create-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const line_items = Array.from(linesBox.children).map((row, idx) => ({
        item_code: `ITM-${idx + 1}`,
        item_name: row.querySelector(".prl-name").value.trim(),
        quantity: row.querySelector(".prl-qty").value,
        estimated_unit_price: row.querySelector(".prl-price").value,
        unit: "Nos",
      }));
      const body = {
        title: document.getElementById("prf-title").value.trim(),
        department: document.getElementById("prf-dept").value,
        priority: document.getElementById("prf-priority").value,
        required_by_date: document.getElementById("prf-date").value || null,
        budget_code: document.getElementById("prf-budget").value.trim(),
        justification: document.getElementById("prf-just").value.trim(),
        line_items,
        submit: submitFlag,
      };
      try {
        const res = existingPr
          ? await window.ERP.api(`/api/procurement/prs/${existingPr.id}/`, { method: "PUT", body })
          : await window.ERP.api("/api/procurement/prs/", { method: "POST", body });
        window.ERP.toast(submitFlag ? "PR submitted to HOD" : "PR saved as Draft", "success");
        window.ERP.closeModal();
        selectedPrId = res.id;
        window.ERP.loadNotifications();
        loadPRWorkspace();
      } catch (err) {
        window.ERP.toast(err.message, "error");
      }
    });
  }

  async function renderPRDetail(prId) {
    const container = document.getElementById("proc-tab-prs");
    try {
      const pr = await window.ERP.api(`/api/procurement/prs/${prId}/`);
      const r = role();

      if (!cachedVendors.length) {
        try { cachedVendors = await window.ERP.api("/api/procurement/vendors/"); } catch (_) {}
      }
      if (["ADMIN", "PROCUREMENT_HEAD"].includes(r) && !cachedOfficers.length) {
        try { cachedOfficers = await window.ERP.api("/api/procurement/officers/"); } catch (_) {}
      }

      const stepperHtml = Object.entries(STAGE_NAMES).map(([num, label]) => {
        const n = Number(num);
        const cls = n < pr.current_stage || pr.status === "Process Complete" ? "step-done" : (n === pr.current_stage ? "step-current" : "");
        return `<div class="step-chip ${cls}">${label}</div>`;
      }).join("");

      container.innerHTML = `
        <div class="card">
          <div class="toolbar">
            <div style="display:flex;align-items:center;gap:12px;flex-wrap:wrap;">
              <button type="button" class="btn btn-outline btn-sm" id="back-to-pr-list">Back to List</button>
              <h3 style="margin:0;">${window.ERP.escapeHtml(pr.pr_number)} - ${window.ERP.escapeHtml(pr.title)}</h3>
              ${window.ERP.statusBadge(pr.status)}
              <span class="badge badge-primary">Stage ${pr.current_stage} / 14</span>
            </div>
            <div style="display:flex;gap:8px;flex-wrap:wrap;">
              <a class="btn btn-outline btn-sm" href="${window.ERP.apiBase}/api/procurement/prs/${pr.id}/pdf/" target="_blank">PR PDF</a>
              ${pr.rfqs.map(rfq => `<a class="btn btn-outline btn-sm" href="${window.ERP.apiBase}/api/procurement/rfqs/${rfq.id}/pdf/" target="_blank">RFQ PDF (${rfq.rfq_number})</a>`).join("")}
              ${pr.comparative_statements.map(cs => `<a class="btn btn-outline btn-sm" href="${window.ERP.apiBase}/api/procurement/comparative-statements/${cs.id}/pdf/" target="_blank">CS PDF (${cs.cs_number})</a>`).join("")}
              ${pr.purchase_orders.map(po => `<a class="btn btn-outline btn-sm" href="${window.ERP.apiBase}/api/procurement/pos/${po.id}/pdf/" target="_blank">PO PDF (${po.po_number})</a>`).join("")}
            </div>
          </div>

          <div class="stepper-bar">${stepperHtml}</div>

          <div class="form-row-3" style="margin-bottom:14px;">
            <div><strong>Department:</strong> ${window.ERP.escapeHtml(pr.department)}</div>
            <div><strong>Requester:</strong> ${window.ERP.escapeHtml(pr.requester_name)}</div>
            <div><strong>Estimated Total:</strong> <span class="num">${window.ERP.formatINR(pr.estimated_total)}</span></div>
            <div><strong>Assigned Officer:</strong> ${window.ERP.escapeHtml(pr.assigned_officer_name || "Unassigned")}</div>
            <div><strong>Final HOD Sign-Off:</strong> ${window.ERP.statusBadge(pr.final_hod_approval_status)}</div>
            <div><strong>Priority / Budget:</strong> ${window.ERP.escapeHtml(pr.priority)} / ${window.ERP.escapeHtml(pr.budget_code || "-")}</div>
          </div>

          <div class="table-responsive">
            <table class="data-table">
              <thead><tr><th>Code</th><th>Item Name</th><th>Unit</th><th class="text-right">Qty</th><th class="text-right">Est. Unit Price</th><th class="text-right">Est. Total</th></tr></thead>
              <tbody>
                ${pr.line_items.map(it => `
                  <tr>
                    <td><code>${window.ERP.escapeHtml(it.item_code || "-")}</code></td>
                    <td>${window.ERP.escapeHtml(it.item_name)}</td>
                    <td>${window.ERP.escapeHtml(it.unit)}</td>
                    <td class="text-right num">${it.quantity}</td>
                    <td class="text-right num">${window.ERP.formatINR(it.estimated_unit_price)}</td>
                    <td class="text-right num">${window.ERP.formatINR(it.estimated_total)}</td>
                  </tr>
                `).join("")}
              </tbody>
            </table>
          </div>
        </div>

        <div id="pr-stage-actions"></div>
        <div id="pr-artifacts-section"></div>
      `;

      document.getElementById("back-to-pr-list").addEventListener("click", () => {
        selectedPrId = null;
        loadPRWorkspace();
      });

      renderStageActions(pr, r);
      renderPRArtifacts(pr);
    } catch (err) {
      container.innerHTML = `<div class="card"><div class="alert alert-error">${window.ERP.escapeHtml(err.message)}</div><button class="btn btn-outline" onclick="window.ProcurementApp.backToList()">Back</button></div>`;
    }
  }

  function renderStageActions(pr, r) {
    const box = document.getElementById("pr-stage-actions");
    const panels = [];

    // STAGE 1: Draft / Clarification Edit & Submit
    if (["Draft", "Clarification Requested"].includes(pr.status) && ["ADMIN", "REQUESTER"].includes(r)) {
      panels.push(`
        <div class="card">
          <h3 class="card-title">Stage 1: Purchase Requisition Action (${window.ERP.escapeHtml(pr.status)})</h3>
          ${pr.hod_remarks ? `<div class="alert alert-warning" style="margin-bottom:10px;">Remarks: ${window.ERP.escapeHtml(pr.hod_remarks)}</div>` : ""}
          <div style="display:flex;gap:10px;">
            <button class="btn btn-secondary" id="act-edit-pr">Edit PR &amp; Items</button>
            <button class="btn btn-primary" id="act-submit-pr">Submit PR to HOD (Stage 2)</button>
          </div>
        </div>
      `);
    }

    // STAGE 2: HOD PR Approval
    if (pr.current_stage === 2 && pr.status === "Pending HOD Approval" && ["ADMIN", "HOD"].includes(r)) {
      panels.push(`
        <div class="card">
          <h3 class="card-title">Stage 2: HOD PR Approval (${window.ERP.escapeHtml(pr.department)})</h3>
          <div class="form-group" style="margin-bottom:12px;">
            <label>HOD Remarks (Mandatory for Reject / Clarification)</label>
            <textarea id="hod-s2-remarks" rows="2" placeholder="Enter approval notes, rejection reason, or clarification instructions"></textarea>
          </div>
          <div style="display:flex;gap:10px;">
            <button class="btn btn-success" id="act-hod-approve">Approve PR (Move to Stage 3)</button>
            <button class="btn btn-warning" id="act-hod-clarify">Request Clarification (Return to Stage 1)</button>
            <button class="btn btn-danger" id="act-hod-reject">Reject PR</button>
          </div>
        </div>
      `);
    }

    // STAGE 3 & 4: Officer Assignment / Reassignment
    if (pr.current_stage >= 3 && !["Rejected", "Process Complete"].includes(pr.status) && ["ADMIN", "PROCUREMENT_HEAD"].includes(r)) {
      panels.push(`
        <div class="card">
          <h3 class="card-title">Stage 3 &amp; 4: ${pr.assigned_officer ? "Reassign Procurement Officer" : "Assign Procurement Officer"}</h3>
          <form id="assign-officer-form" class="form-row-3">
            <div class="form-group">
              <label>Procurement Officer</label>
              <select id="assign-officer-select" required>
                <option value="">-- Select Officer --</option>
                ${cachedOfficers.map(o => `<option value="${o.id}" ${pr.assigned_officer === o.id ? "selected" : ""}>${window.ERP.escapeHtml(o.full_name)} (${window.ERP.escapeHtml(o.username)})</option>`).join("")}
              </select>
            </div>
            <div class="form-group">
              <label>Priority</label>
              <select id="assign-priority">
                ${["Low", "Medium", "High", "Urgent"].map(p => `<option value="${p}" ${pr.priority === p ? "selected" : ""}>${p}</option>`).join("")}
              </select>
            </div>
            <div class="form-group"><label>Target Date</label><input type="date" id="assign-target-date" /></div>
            <div class="form-group" style="grid-column:span 2;"><label>Instructions</label><input id="assign-instructions" placeholder="Procurement instructions and vendor sourcing notes" /></div>
            <div class="form-group" style="justify-content:flex-end;"><button type="submit" class="btn btn-primary">${pr.assigned_officer ? "Reassign Officer" : "Assign Officer"}</button></div>
          </form>
        </div>
      `);
    }

    // STAGE 5: RFQ & Quotations
    if ((pr.current_stage >= 4 && pr.current_stage <= 6 || pr.status === "Technical Clarification") && ["ADMIN", "PROCUREMENT_OFFICER"].includes(r)) {
      const defaultDeadline = new Date(Date.now() + 7 * 86400000).toISOString().slice(0, 16);
      panels.push(`
        <div class="card">
          <h3 class="card-title">Stage 5: RFQ Dispatch &amp; Vendor Quotation Management</h3>
          <div class="grid-2col">
            <form id="create-rfq-form" class="stack-form">
              <strong>Create &amp; Dispatch Multi-Vendor RFQ</strong>
              <div class="form-group"><label>RFQ Title</label><input id="rfq-title" value="RFQ for ${window.ERP.escapeHtml(pr.pr_number)}" required /></div>
              <div class="form-group"><label>Submission Deadline</label><input type="datetime-local" id="rfq-deadline" value="${defaultDeadline}" required /></div>
              <div class="form-group">
                <label>Invite Vendors (Hold Ctrl/Cmd to select multiple)</label>
                <select id="rfq-vendors" multiple size="4" required>
                  ${cachedVendors.map(v => `<option value="${v.id}">${window.ERP.escapeHtml(v.name)} (${window.ERP.escapeHtml(v.vendor_code)})</option>`).join("")}
                </select>
              </div>
              <button type="submit" class="btn btn-primary">Dispatch RFQ</button>
            </form>

            <form id="upload-quote-form" class="stack-form">
              <strong>Upload Vendor Quotation</strong>
              ${pr.rfqs.length ? `
                <div class="form-row-2">
                  <div class="form-group"><label>RFQ</label>
                    <select id="q-rfq" required>${pr.rfqs.map(rfq => `<option value="${rfq.id}">${window.ERP.escapeHtml(rfq.rfq_number)}</option>`).join("")}</select>
                  </div>
                  <div class="form-group"><label>Vendor</label>
                    <select id="q-vendor" required>${cachedVendors.map(v => `<option value="${v.id}">${window.ERP.escapeHtml(v.name)}</option>`).join("")}</select>
                  </div>
                </div>
                <div class="form-row-3">
                  <div class="form-group"><label>Gross (INR)</label><input type="number" step="0.01" id="q-gross" required value="50000" /></div>
                  <div class="form-group"><label>Discount (INR)</label><input type="number" step="0.01" id="q-disc" value="0" /></div>
                  <div class="form-group"><label>GST (INR)</label><input type="number" step="0.01" id="q-gst" value="9000" /></div>
                </div>
                <div class="form-row-3">
                  <div class="form-group"><label>Freight (INR)</label><input type="number" step="0.01" id="q-freight" value="1000" /></div>
                  <div class="form-group"><label>Install (INR)</label><input type="number" step="0.01" id="q-install" value="0" /></div>
                  <div class="form-group"><label>Quote PDF</label><input type="file" id="q-pdf" accept=".pdf" /></div>
                </div>
                <div style="display:flex;gap:8px;flex-wrap:wrap;">
                  <button type="submit" class="btn btn-secondary">Upload Quotation</button>
                  ${pr.quotations.length > 0 && (pr.current_stage === 5 || pr.status === "Technical Clarification") ? `<button type="button" class="btn btn-primary" id="act-advance-tech">Send to Stage 6 Technical Eval</button>` : ""}
                </div>
              ` : `<div class="alert alert-info">Dispatch an RFQ first to upload vendor quotations.</div>`}
            </form>
          </div>
        </div>
      `);
    }

    // STAGE 5 Exception: Proc Head permit late RFQ submission
    if (pr.rfqs.length && ["ADMIN", "PROCUREMENT_HEAD"].includes(r)) {
      const nonLateRfqs = pr.rfqs.filter(rfq => !rfq.allow_late_submission);
      if (nonLateRfqs.length) {
        panels.push(`
          <div class="card">
            <h3 class="card-title">Stage 5 Exception: Permit Late RFQ Submission (Procurement Head)</h3>
            <div style="display:flex;gap:10px;align-items:center;flex-wrap:wrap;">
              <select id="late-rfq-select">${nonLateRfqs.map(x => `<option value="${x.id}">${x.rfq_number} (Deadline: ${new Date(x.submission_deadline).toLocaleString("en-IN")})</option>`).join("")}</select>
              <input id="late-rfq-reason" placeholder="Reason for permitting late submission" style="min-width:260px;" />
              <button type="button" class="btn btn-warning" id="act-allow-late">Permit Late Submission</button>
            </div>
          </div>
        `);
      }
    }

    // STAGE 6: Technical Evaluation (Requester)
    if (pr.quotations.length && (pr.current_stage === 6 || pr.status === "Technical Clarification") && ["ADMIN", "REQUESTER"].includes(r)) {
      panels.push(`
        <div class="card">
          <h3 class="card-title">Stage 6: 7-Criteria Technical Evaluation (Requester)</h3>
          ${pr.status === "Technical Clarification" ? `<div class="alert alert-warning" style="margin-bottom:10px;">No quotations passed Technical Evaluation. PR is in Technical Clarification.</div>` : ""}
          <div class="table-responsive">
            <table class="data-table">
              <thead><tr><th>Quote #</th><th>Vendor</th><th>Delivery Days</th><th>Tech Status</th><th>Remarks</th><th class="text-right">Action</th></tr></thead>
              <tbody>
                ${pr.quotations.map(q => `
                  <tr>
                    <td><code>${window.ERP.escapeHtml(q.quotation_number)}</code></td>
                    <td><strong>${window.ERP.escapeHtml(q.vendor_name)}</strong></td>
                    <td>${q.delivery_days} days</td>
                    <td>${window.ERP.statusBadge(q.technical_status)}</td>
                    <td>${window.ERP.escapeHtml(q.technical_remarks || "-")}</td>
                    <td class="text-right"><button class="btn btn-primary btn-sm" onclick="window.ProcurementApp.openTechEvalModal(${q.id})">Evaluate 7 Criteria</button></td>
                  </tr>
                `).join("")}
              </tbody>
            </table>
          </div>
        </div>
      `);
    }

    // STAGE 7: Commercial Evaluation (Accountant)
    const techAccepted = pr.quotations.filter(q => q.technical_status === "Technically Accepted");
    if (techAccepted.length && pr.current_stage === 7 && ["ADMIN", "ACCOUNTANT"].includes(r)) {
      const allEvaluated = techAccepted.every(q => q.commercial_status !== "Pending");
      panels.push(`
        <div class="card">
          <div class="toolbar">
            <h3 class="card-title" style="margin:0;">Stage 7: Commercial Evaluation &amp; Audited Corrections (Accountant)</h3>
            ${allEvaluated ? `<button type="button" class="btn btn-primary" id="act-advance-cs">Complete Commercial Eval (Move to Stage 8)</button>` : ""}
          </div>
          <div class="table-responsive">
            <table class="data-table">
              <thead><tr><th>Quote #</th><th>Vendor</th><th class="text-right">Gross</th><th class="text-right">Discount</th><th class="text-right">GST</th><th class="text-right">Freight/Inst/Other</th><th class="text-right">Total Landed Cost</th><th>Status</th><th class="text-right">Action</th></tr></thead>
              <tbody>
                ${techAccepted.map(q => {
                  const extras = Number(q.other_taxes) + Number(q.freight_charges) + Number(q.installation_charges) + Number(q.other_charges);
                  return `
                    <tr>
                      <td><code>${window.ERP.escapeHtml(q.quotation_number)}</code></td>
                      <td><strong>${window.ERP.escapeHtml(q.vendor_name)}</strong></td>
                      <td class="text-right num">${window.ERP.formatINR(q.gross_amount)}</td>
                      <td class="text-right num">${window.ERP.formatINR(q.discount_amount)}</td>
                      <td class="text-right num">${window.ERP.formatINR(q.gst_amount)}</td>
                      <td class="text-right num">${window.ERP.formatINR(extras)}</td>
                      <td class="text-right num"><strong>${window.ERP.formatINR(q.total_landed_cost)}</strong></td>
                      <td>${window.ERP.statusBadge(q.commercial_status)}</td>
                      <td class="text-right"><button class="btn btn-secondary btn-sm" onclick="window.ProcurementApp.openCommEvalModal(${q.id})">Verify / Correct</button></td>
                    </tr>
                  `;
                }).join("")}
              </tbody>
            </table>
          </div>
        </div>
      `);
    }

    // STAGE 8: Comparative Statement (Proc Officer)
    if (techAccepted.length && (pr.current_stage === 8 || pr.status === "Revised CS Requested") && ["ADMIN", "PROCUREMENT_OFFICER"].includes(r)) {
      const sorted = [...techAccepted].sort((a, b) => Number(a.total_landed_cost) - Number(b.total_landed_cost));
      const l1Id = sorted.length ? sorted[0].id : null;
      panels.push(`
        <div class="card">
          <h3 class="card-title">Stage 8: Comparative Statement (L1 Highlighted, Manual Selection Required)</h3>
          <form id="cs-create-form" class="stack-form">
            <div class="table-responsive">
              <table class="data-table">
                <thead><tr><th>Select</th><th>Quote #</th><th>Vendor</th><th>L1</th><th class="text-right">Gross</th><th class="text-right">GST</th><th class="text-right">Landed Cost</th><th>Delivery</th></tr></thead>
                <tbody>
                  ${sorted.map(q => `
                    <tr class="${q.id === l1Id ? "l1-highlight" : ""}">
                      <td><input type="radio" name="cs-rec-quote" value="${q.id}" required /></td>
                      <td><code>${window.ERP.escapeHtml(q.quotation_number)}</code></td>
                      <td><strong>${window.ERP.escapeHtml(q.vendor_name)}</strong></td>
                      <td>${q.id === l1Id ? `<span class="badge badge-success">L1 Lowest</span>` : "-"}</td>
                      <td class="text-right num">${window.ERP.formatINR(q.gross_amount)}</td>
                      <td class="text-right num">${window.ERP.formatINR(q.gst_amount)}</td>
                      <td class="text-right num"><strong>${window.ERP.formatINR(q.total_landed_cost)}</strong></td>
                      <td>${q.delivery_days} days</td>
                    </tr>
                  `).join("")}
                </tbody>
              </table>
            </div>
            <div class="form-group">
              <label>Selection Justification (Mandatory)</label>
              <textarea id="cs-justification" rows="2" required placeholder="Explain technical/commercial rationale for selecting this vendor"></textarea>
            </div>
            <button type="submit" class="btn btn-primary">Submit Comparative Statement (Stage 9)</button>
          </form>
        </div>
      `);
    }

    // STAGE 9: Procurement Head Decision on CS
    const submittedCs = pr.comparative_statements.find(c => c.status === "Submitted");
    if (submittedCs && pr.current_stage === 9 && ["ADMIN", "PROCUREMENT_HEAD"].includes(r)) {
      panels.push(`
        <div class="card">
          <h3 class="card-title">Stage 9: Procurement Head Approval on ${window.ERP.escapeHtml(submittedCs.cs_number)}</h3>
          <p><strong>L1 Vendor:</strong> ${window.ERP.escapeHtml(submittedCs.lowest_landed_vendor_name)} | <strong>Recommended:</strong> ${window.ERP.escapeHtml(submittedCs.recommended_vendor_name)}</p>
          <p><strong>Justification:</strong> ${window.ERP.escapeHtml(submittedCs.selection_justification)}</p>
          <div class="form-group" style="margin-bottom:12px;">
            <label>Decision Remarks (Mandatory for Reject / Clarify / Revise CS)</label>
            <textarea id="cs-head-remarks" rows="2"></textarea>
          </div>
          <div style="display:flex;gap:10px;flex-wrap:wrap;">
            <button class="btn btn-success" data-cs-decision="approve" data-cs-id="${submittedCs.id}">Approve CS (Move to Stage 10)</button>
            <button class="btn btn-warning" data-cs-decision="revise_cs" data-cs-id="${submittedCs.id}">Request Revised CS (Return to Stage 8)</button>
            <button class="btn btn-secondary" data-cs-decision="clarify" data-cs-id="${submittedCs.id}">Request Clarification</button>
            <button class="btn btn-danger" data-cs-decision="reject" data-cs-id="${submittedCs.id}">Reject</button>
          </div>
        </div>
      `);
    }

    // STAGE 10: Final HOD Vendor Approval
    if (pr.current_stage === 10 && pr.status === "Pending Final HOD Approval" && ["ADMIN", "HOD"].includes(r)) {
      panels.push(`
        <div class="card">
          <h3 class="card-title">Stage 10: Final HOD Vendor Approval (Unlocks Stage 11 PO)</h3>
          <div class="form-group" style="margin-bottom:12px;">
            <label>Final HOD Remarks</label>
            <textarea id="final-hod-remarks" rows="2"></textarea>
          </div>
          <div style="display:flex;gap:10px;">
            <button class="btn btn-success" id="act-final-hod-approve">Grant Final Vendor Approval (Unlock PO)</button>
            <button class="btn btn-warning" id="act-final-hod-clarify">Request Clarification</button>
            <button class="btn btn-danger" id="act-final-hod-reject">Reject</button>
          </div>
        </div>
      `);
    }

    // STAGE 11: PO Creation (Unlocked only when final_hod_approval_status == "Approved")
    if (pr.current_stage >= 10 && pr.current_stage <= 11 && pr.purchase_orders.length === 0 && ["ADMIN", "PROCUREMENT_OFFICER"].includes(r)) {
      const unlocked = pr.final_hod_approval_status === "Approved";
      panels.push(`
        <div class="card">
          <h3 class="card-title">Stage 11: Purchase Order Creation</h3>
          ${unlocked ? `
            <form id="proc-create-po-form" class="form-row-3">
              <div class="form-group"><label>Delivery Date</label><input type="date" id="ppo-delivery-date" /></div>
              <div class="form-group"><label>Delivery Address</label><input id="ppo-address" value="Central Warehouse, Enterprise Campus" /></div>
              <div class="form-group" style="justify-content:flex-end;"><button type="submit" class="btn btn-primary">Auto-Generate &amp; Issue PO</button></div>
            </form>
          ` : `<div class="alert alert-warning">Purchase Order creation is blocked until Stage 10 Final HOD Vendor Approval is Granted.</div>`}
        </div>
      `);
    }

    // STAGE 12: Goods Receipt & Stock Update (Store User)
    const activePo = pr.purchase_orders[0];
    if (activePo && pr.current_stage >= 12 && pr.current_stage <= 13 && activePo.status !== "Fully Received" && activePo.status !== "Closed" && ["ADMIN", "STORE_USER"].includes(r)) {
      panels.push(`
        <div class="card">
          <h3 class="card-title">Stage 12: Goods Receipt &amp; Atomic Stock Update (${window.ERP.escapeHtml(activePo.po_number)})</h3>
          <form id="proc-grn-form" class="stack-form">
            <div class="form-row-3">
              <div class="form-group"><label>Delivery Status</label>
                <select id="pgrn-status">
                  <option value="Full">Full Delivery</option>
                  <option value="Partial">Partial Delivery</option>
                  <option value="Disputed">Disputed</option>
                  <option value="Damaged">Damaged</option>
                </select>
              </div>
              <div class="form-group"><label>Challan Number</label><input id="pgrn-challan" placeholder="DC-2026-01" /></div>
              <div class="form-group"><label>Remarks</label><input id="pgrn-remarks" placeholder="Store inspection notes" /></div>
            </div>
            <div class="table-responsive">
              <table class="data-table">
                <thead><tr><th>Item</th><th>Ordered</th><th>Received</th><th>Accepted (Updates Stock)</th><th>Rejected</th><th>Damaged</th></tr></thead>
                <tbody id="pgrn-items-body">
                  ${activePo.items.map(pi => `
                    <tr data-po-item-id="${pi.id}">
                      <td>${window.ERP.escapeHtml(pi.item_name)}</td>
                      <td class="num">${pi.quantity}</td>
                      <td><input type="number" step="0.01" class="pgrn-rec" value="${pi.quantity}" style="width:90px;" /></td>
                      <td><input type="number" step="0.01" class="pgrn-acc" value="${pi.quantity}" style="width:90px;" /></td>
                      <td><input type="number" step="0.01" class="pgrn-rej" value="0" style="width:80px;" /></td>
                      <td><input type="number" step="0.01" class="pgrn-dmg" value="0" style="width:80px;" /></td>
                    </tr>
                  `).join("")}
                </tbody>
              </table>
            </div>
            <div style="display:flex;gap:10px;">
              <button type="submit" data-confirm="false" class="btn btn-secondary">Save Draft GRN</button>
              <button type="submit" data-confirm="true" class="btn btn-success">Record GRN &amp; Confirm Stock Update (IN_GR)</button>
            </div>
          </form>
        </div>
      `);
    }

    // Unconfirmed GRNs confirm button
    const unconfirmedGrns = pr.grns.filter(g => !g.is_confirmed);
    if (unconfirmedGrns.length && ["ADMIN", "STORE_USER"].includes(r)) {
      panels.push(`
        <div class="card">
          <h3 class="card-title">Pending GRN Stock Confirmations</h3>
          ${unconfirmedGrns.map(g => `
            <div style="display:flex;justify-content:space-between;align-items:center;padding:8px 0;border-bottom:1px solid var(--border);">
              <span><code>${window.ERP.escapeHtml(g.grn_number)}</code> (${g.delivery_status})</span>
              <button class="btn btn-success btn-sm" onclick="window.ProcurementApp.confirmGRN(${g.id})">Confirm &amp; Update Stock</button>
            </div>
          `).join("")}
        </div>
      `);
    }

    // STAGE 13: Supplier Invoice & 3-Way Match (Accountant)
    if (activePo && pr.current_stage === 13 && pr.status !== "Invoice Matched" && ["ADMIN", "ACCOUNTANT"].includes(r)) {
      const exceptionInv = pr.invoices.find(i => i.match_status === "Exception / On Hold");
      if (exceptionInv) {
        panels.push(`
          <div class="card">
            <h3 class="card-title" style="color:var(--danger);">Stage 13: Invoice Exception / On Hold (${window.ERP.escapeHtml(exceptionInv.invoice_number)})</h3>
            <div class="alert alert-error" style="margin-bottom:12px;">${window.ERP.escapeHtml(exceptionInv.exception_reason)}</div>
            <form id="resolve-inv-form" class="stack-form">
              <div class="form-row-3">
                <div class="form-group"><label>Net Basic (INR)</label><input type="number" step="0.01" id="res-net" value="${exceptionInv.net_basic_price}" /></div>
                <div class="form-group"><label>GST (INR)</label><input type="number" step="0.01" id="res-gst" value="${exceptionInv.gst_amount}" /></div>
                <div class="form-group"><label>Grand Total (INR)</label><input type="number" step="0.01" id="res-total" value="${exceptionInv.grand_total}" /></div>
              </div>
              <div class="form-row-2">
                <div class="form-group"><label>Resolution Action</label>
                  <select id="res-action">
                    <option value="Invoice Revised">Invoice Revised</option>
                    <option value="Credit Note Received">Credit Note Received</option>
                    <option value="Approved Override">Approved Override</option>
                    <option value="Vendor Clarification">Vendor Clarification</option>
                  </select>
                </div>
                <div class="form-group"><label>Investigation Notes (Mandatory)</label><input id="res-notes" required placeholder="Audit explanation for resolving variance" /></div>
              </div>
              <button type="submit" class="btn btn-primary">Resolve Exception &amp; Re-Run 3-Way Match</button>
            </form>
          </div>
        `);
      } else {
        panels.push(`
          <div class="card">
            <h3 class="card-title">Stage 13: Supplier Invoice &amp; Automated 3-Way Match (${window.ERP.escapeHtml(activePo.po_number)})</h3>
            <form id="proc-inv-form" class="stack-form">
              <div class="form-row-2">
                <div class="form-group"><label>Invoice Number</label><input id="pinv-num" required value="INV-${activePo.po_number}" /></div>
                <div class="form-group"><label>Invoice PDF</label><input type="file" id="pinv-pdf" accept=".pdf" /></div>
              </div>
              <div class="form-row-4" style="display:grid;grid-template-columns:repeat(4,1fr);gap:10px;">
                <div class="form-group"><label>Net Basic (PO: ${window.ERP.formatINR(activePo.net_basic_price)})</label><input type="number" step="0.01" id="pinv-net" value="${activePo.net_basic_price}" required /></div>
                <div class="form-group"><label>GST (PO: ${window.ERP.formatINR(activePo.gst_amount)})</label><input type="number" step="0.01" id="pinv-gst" value="${activePo.gst_amount}" required /></div>
                <div class="form-group"><label>Other (PO: ${window.ERP.formatINR(activePo.other_charges)})</label><input type="number" step="0.01" id="pinv-other" value="${activePo.other_charges}" required /></div>
                <div class="form-group"><label>Grand Total (PO: ${window.ERP.formatINR(activePo.grand_total)})</label><input type="number" step="0.01" id="pinv-total" value="${activePo.grand_total}" required /></div>
              </div>
              <button type="submit" class="btn btn-primary">Submit Invoice &amp; Run 3-Way Match (INR 2 Tolerance)</button>
            </form>
          </div>
        `);
      }
    }

    // STAGE 14: Complete Process
    if (pr.status === "Invoice Matched" && ["ADMIN", "PROCUREMENT_HEAD", "ACCOUNTANT"].includes(r)) {
      panels.push(`
        <div class="card">
          <h3 class="card-title">Stage 14: Finalize &amp; Complete Procurement Lifecycle</h3>
          <p class="muted-text">All 3-way invoice checks have passed. Mark this PR as Process Complete to close assignments and PO.</p>
          <button type="button" class="btn btn-success" id="act-complete-pr">Mark Process Complete (Stage 14)</button>
        </div>
      `);
    }

    box.innerHTML = panels.join("");
    wireStageActionHandlers(pr);
  }

  function wireStageActionHandlers(pr) {
    const editBtn = document.getElementById("act-edit-pr");
    if (editBtn) editBtn.addEventListener("click", () => openPRFormModal(pr));

    const submitBtn = document.getElementById("act-submit-pr");
    if (submitBtn) submitBtn.addEventListener("click", async () => {
      try {
        await window.ERP.api(`/api/procurement/prs/${pr.id}/submit/`, { method: "POST" });
        window.ERP.toast("PR submitted to HOD", "success");
        window.ERP.loadNotifications();
        renderPRDetail(pr.id);
      } catch (err) { window.ERP.toast(err.message, "error"); }
    });

    const hodDecision = async (decision) => {
      const remarks = document.getElementById("hod-s2-remarks").value.trim();
      try {
        await window.ERP.api(`/api/procurement/prs/${pr.id}/hod-decision/`, { method: "POST", body: { decision, remarks } });
        window.ERP.toast(`PR ${decision} processed`, "success");
        window.ERP.loadNotifications();
        renderPRDetail(pr.id);
      } catch (err) { window.ERP.toast(err.message, "error"); }
    };
    const hodApp = document.getElementById("act-hod-approve");
    const hodCla = document.getElementById("act-hod-clarify");
    const hodRej = document.getElementById("act-hod-reject");
    if (hodApp) hodApp.addEventListener("click", () => hodDecision("approve"));
    if (hodCla) hodCla.addEventListener("click", () => hodDecision("clarify"));
    if (hodRej) hodRej.addEventListener("click", () => hodDecision("reject"));

    const assignForm = document.getElementById("assign-officer-form");
    if (assignForm) assignForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      try {
        await window.ERP.api(`/api/procurement/prs/${pr.id}/assign-officer/`, {
          method: "POST",
          body: {
            officer_id: document.getElementById("assign-officer-select").value,
            priority: document.getElementById("assign-priority").value,
            target_date: document.getElementById("assign-target-date").value || null,
            instructions: document.getElementById("assign-instructions").value.trim(),
          },
        });
        window.ERP.toast("Procurement Officer assigned", "success");
        window.ERP.loadNotifications();
        renderPRDetail(pr.id);
      } catch (err) { window.ERP.toast(err.message, "error"); }
    });

    const rfqForm = document.getElementById("create-rfq-form");
    if (rfqForm) rfqForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      const vendorIds = Array.from(document.getElementById("rfq-vendors").selectedOptions).map(o => Number(o.value));
      try {
        await window.ERP.api("/api/procurement/rfqs/", {
          method: "POST",
          body: {
            purchase_requisition: pr.id,
            title: document.getElementById("rfq-title").value.trim(),
            submission_deadline: document.getElementById("rfq-deadline").value,
            vendor_ids: vendorIds,
          },
        });
        window.ERP.toast("RFQ dispatched to selected vendors", "success");
        renderPRDetail(pr.id);
      } catch (err) { window.ERP.toast(err.message, "error"); }
    });

    const quoteForm = document.getElementById("upload-quote-form");
    if (quoteForm && document.getElementById("q-rfq")) quoteForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      const fd = new FormData();
      fd.append("rfq", document.getElementById("q-rfq").value);
      fd.append("vendor", document.getElementById("q-vendor").value);
      fd.append("gross_amount", document.getElementById("q-gross").value);
      fd.append("discount_amount", document.getElementById("q-disc").value);
      fd.append("gst_amount", document.getElementById("q-gst").value);
      fd.append("freight_charges", document.getElementById("q-freight").value);
      fd.append("installation_charges", document.getElementById("q-install").value);
      const pdf = document.getElementById("q-pdf").files[0];
      if (pdf) fd.append("quote_pdf", pdf);
      try {
        await window.ERP.api("/api/procurement/quotations/", { method: "POST", body: fd });
        window.ERP.toast("Vendor quotation uploaded", "success");
        renderPRDetail(pr.id);
      } catch (err) { window.ERP.toast(err.message, "error"); }
    });

    const advTech = document.getElementById("act-advance-tech");
    if (advTech) advTech.addEventListener("click", async () => {
      try {
        await window.ERP.api(`/api/procurement/prs/${pr.id}/advance-to-tech-eval/`, { method: "POST" });
        window.ERP.toast("Moved to Stage 6 Technical Evaluation", "success");
        window.ERP.loadNotifications();
        renderPRDetail(pr.id);
      } catch (err) { window.ERP.toast(err.message, "error"); }
    });

    const lateBtn = document.getElementById("act-allow-late");
    if (lateBtn) lateBtn.addEventListener("click", async () => {
      const rfqId = document.getElementById("late-rfq-select").value;
      const reason = document.getElementById("late-rfq-reason").value.trim();
      try {
        await window.ERP.api(`/api/procurement/rfqs/${rfqId}/allow-late/`, { method: "POST", body: { reason } });
        window.ERP.toast("Late RFQ submission permitted", "success");
        renderPRDetail(pr.id);
      } catch (err) { window.ERP.toast(err.message, "error"); }
    });

    const advCs = document.getElementById("act-advance-cs");
    if (advCs) advCs.addEventListener("click", async () => {
      try {
        await window.ERP.api(`/api/procurement/prs/${pr.id}/advance-to-cs/`, { method: "POST" });
        window.ERP.toast("Moved to Stage 8 Comparative Statement", "success");
        renderPRDetail(pr.id);
      } catch (err) { window.ERP.toast(err.message, "error"); }
    });

    const csForm = document.getElementById("cs-create-form");
    if (csForm) csForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      const selected = csForm.querySelector("input[name='cs-rec-quote']:checked");
      if (!selected) { window.ERP.toast("Select a recommended vendor", "warning"); return; }
      try {
        await window.ERP.api(`/api/procurement/prs/${pr.id}/comparative-statement/`, {
          method: "POST",
          body: {
            recommended_quotation_id: Number(selected.value),
            selection_justification: document.getElementById("cs-justification").value.trim(),
          },
        });
        window.ERP.toast("Comparative Statement submitted to Procurement Head", "success");
        window.ERP.loadNotifications();
        renderPRDetail(pr.id);
      } catch (err) { window.ERP.toast(err.message, "error"); }
    });

    document.querySelectorAll("[data-cs-decision]").forEach(btn => {
      btn.addEventListener("click", async () => {
        const decision = btn.dataset.csDecision;
        const csId = btn.dataset.csId;
        const remarks = document.getElementById("cs-head-remarks").value.trim();
        try {
          await window.ERP.api(`/api/procurement/comparative-statements/${csId}/proc-head-decision/`, {
            method: "POST",
            body: { decision, remarks },
          });
          window.ERP.toast("Procurement Head decision recorded", "success");
          window.ERP.loadNotifications();
          renderPRDetail(pr.id);
        } catch (err) { window.ERP.toast(err.message, "error"); }
      });
    });

    const finalDecision = async (decision) => {
      const remarks = document.getElementById("final-hod-remarks").value.trim();
      try {
        await window.ERP.api(`/api/procurement/prs/${pr.id}/final-hod-decision/`, { method: "POST", body: { decision, remarks } });
        window.ERP.toast(`Final HOD decision: ${decision}`, "success");
        window.ERP.loadNotifications();
        renderPRDetail(pr.id);
      } catch (err) { window.ERP.toast(err.message, "error"); }
    };
    const fApp = document.getElementById("act-final-hod-approve");
    const fCla = document.getElementById("act-final-hod-clarify");
    const fRej = document.getElementById("act-final-hod-reject");
    if (fApp) fApp.addEventListener("click", () => finalDecision("approve"));
    if (fCla) fCla.addEventListener("click", () => finalDecision("clarify"));
    if (fRej) fRej.addEventListener("click", () => finalDecision("reject"));

    const poForm = document.getElementById("proc-create-po-form");
    if (poForm) poForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      try {
        await window.ERP.api(`/api/procurement/prs/${pr.id}/create-po/`, {
          method: "POST",
          body: {
            delivery_date: document.getElementById("ppo-delivery-date").value || null,
            delivery_address: document.getElementById("ppo-address").value.trim(),
          },
        });
        window.ERP.toast("Purchase Order created & issued", "success");
        window.ERP.loadNotifications();
        renderPRDetail(pr.id);
      } catch (err) { window.ERP.toast(err.message, "error"); }
    });

    const grnForm = document.getElementById("proc-grn-form");
    if (grnForm) {
      let confirmNow = false;
      grnForm.querySelectorAll("button[type=submit]").forEach(b => {
        b.addEventListener("click", () => { confirmNow = b.dataset.confirm === "true"; });
      });
      grnForm.addEventListener("submit", async (e) => {
        e.preventDefault();
        const activePo = pr.purchase_orders[0];
        const items = Array.from(document.getElementById("pgrn-items-body").children).map(tr => ({
          po_item_id: Number(tr.dataset.poItemId),
          received_qty: tr.querySelector(".pgrn-rec").value,
          accepted_qty: tr.querySelector(".pgrn-acc").value,
          rejected_qty: tr.querySelector(".pgrn-rej").value,
          damaged_qty: tr.querySelector(".pgrn-dmg").value,
        }));
        try {
          await window.ERP.api(`/api/procurement/pos/${activePo.id}/grn/`, {
            method: "POST",
            body: {
              delivery_status: document.getElementById("pgrn-status").value,
              challan_number: document.getElementById("pgrn-challan").value.trim(),
              remarks: document.getElementById("pgrn-remarks").value.trim(),
              confirm_immediately: confirmNow,
              items,
            },
          });
          window.ERP.toast(confirmNow ? "GRN confirmed & stock updated" : "Draft GRN saved", "success");
          window.ERP.loadNotifications();
          renderPRDetail(pr.id);
        } catch (err) { window.ERP.toast(err.message, "error"); }
      });
    }

    const invForm = document.getElementById("proc-inv-form");
    if (invForm) invForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      const activePo = pr.purchase_orders[0];
      const fd = new FormData();
      fd.append("invoice_number", document.getElementById("pinv-num").value.trim());
      fd.append("net_basic_price", document.getElementById("pinv-net").value);
      fd.append("gst_amount", document.getElementById("pinv-gst").value);
      fd.append("other_charges", document.getElementById("pinv-other").value);
      fd.append("grand_total", document.getElementById("pinv-total").value);
      const pdf = document.getElementById("pinv-pdf").files[0];
      if (pdf) fd.append("invoice_pdf", pdf);
      try {
        const inv = await window.ERP.api(`/api/procurement/pos/${activePo.id}/invoices/`, { method: "POST", body: fd });
        window.ERP.toast(`3-Way Match Result: ${inv.match_status}`, inv.match_status === "Matched" ? "success" : "error");
        window.ERP.loadNotifications();
        renderPRDetail(pr.id);
      } catch (err) { window.ERP.toast(err.message, "error"); }
    });

    const resForm = document.getElementById("resolve-inv-form");
    if (resForm) resForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      const exceptionInv = pr.invoices.find(i => i.match_status === "Exception / On Hold");
      try {
        await window.ERP.api(`/api/procurement/invoices/${exceptionInv.id}/resolve-exception/`, {
          method: "POST",
          body: {
            net_basic_price: document.getElementById("res-net").value,
            gst_amount: document.getElementById("res-gst").value,
            grand_total: document.getElementById("res-total").value,
            resolution_action: document.getElementById("res-action").value,
            investigation_notes: document.getElementById("res-notes").value.trim(),
          },
        });
        window.ERP.toast("Invoice exception resolved", "success");
        renderPRDetail(pr.id);
      } catch (err) { window.ERP.toast(err.message, "error"); }
    });

    const compBtn = document.getElementById("act-complete-pr");
    if (compBtn) compBtn.addEventListener("click", async () => {
      try {
        await window.ERP.api(`/api/procurement/prs/${pr.id}/complete/`, { method: "POST" });
        window.ERP.toast("Procurement Process Completed (Stage 14)", "success");
        window.ERP.loadNotifications();
        renderPRDetail(pr.id);
      } catch (err) { window.ERP.toast(err.message, "error"); }
    });
  }

  function renderPRArtifacts(pr) {
    const box = document.getElementById("pr-artifacts-section");
    const invHtml = pr.invoices.map(inv => {
      const checks = inv.match_details || {};
      return `
        <div style="border:1px solid var(--border);border-radius:8px;padding:12px;margin-bottom:10px;">
          <div style="display:flex;justify-content:space-between;align-items:center;">
            <strong>Invoice ${window.ERP.escapeHtml(inv.invoice_number)}</strong>
            ${window.ERP.statusBadge(inv.match_status)}
          </div>
          <div class="muted-text" style="margin-top:4px;">Net Basic: ${window.ERP.formatINR(inv.net_basic_price)} | GST: ${window.ERP.formatINR(inv.gst_amount)} | Grand Total: ${window.ERP.formatINR(inv.grand_total)}</div>
          ${inv.exception_reason ? `<div class="alert alert-error" style="margin-top:8px;">${window.ERP.escapeHtml(inv.exception_reason)}</div>` : ""}
          ${Object.keys(checks).length ? `
            <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:6px;margin-top:8px;">
              ${Object.entries(checks).map(([k, v]) => `
                <div class="branch-pill">
                  <span>${window.ERP.escapeHtml(k.replace(/_/g, " "))}</span>
                  <span class="badge ${v.passed ? "badge-success" : "badge-danger"}">${v.passed ? "PASS" : "FAIL"}</span>
                </div>
              `).join("")}
            </div>
          ` : ""}
        </div>
      `;
    }).join("");

    box.innerHTML = `
      ${pr.quotations.length ? `
        <div class="card">
          <h3 class="card-title">Quotations &amp; Audited Correction History</h3>
          <div class="table-responsive">
            <table class="data-table">
              <thead><tr><th>Quote #</th><th>Vendor</th><th>Late?</th><th class="text-right">Landed Cost</th><th>Tech Status</th><th>Comm Status</th><th>Corrections</th></tr></thead>
              <tbody>
                ${pr.quotations.map(q => `
                  <tr>
                    <td><code>${window.ERP.escapeHtml(q.quotation_number)}</code></td>
                    <td>${window.ERP.escapeHtml(q.vendor_name)}</td>
                    <td>${q.is_late_submission ? `<span class="badge badge-warning">Late Approved</span>` : "On Time"}</td>
                    <td class="text-right num">${window.ERP.formatINR(q.total_landed_cost)}</td>
                    <td>${window.ERP.statusBadge(q.technical_status)}</td>
                    <td>${window.ERP.statusBadge(q.commercial_status)}</td>
                    <td>${q.corrections.length ? q.corrections.map(c => `${c.field_name}: ${c.old_value} -> ${c.new_value} (${window.ERP.escapeHtml(c.reason)})`).join("<br/>") : "-"}</td>
                  </tr>
                `).join("")}
              </tbody>
            </table>
          </div>
        </div>
      ` : ""}

      ${pr.invoices.length ? `<div class="card"><h3 class="card-title">Supplier Invoices &amp; 3-Way Match Verification</h3>${invHtml}</div>` : ""}

      <div class="grid-2col">
        <div class="card">
          <h3 class="card-title">Workflow History</h3>
          <div class="table-responsive">
            <table class="data-table">
              <thead><tr><th>Transition</th><th>Action</th><th>Actor</th><th>Remarks</th></tr></thead>
              <tbody>
                ${pr.workflow_history.length ? pr.workflow_history.map(w => `
                  <tr>
                    <td>Stage ${w.from_stage} to ${w.to_stage}</td>
                    <td><strong>${window.ERP.escapeHtml(w.action)}</strong><br/><span class="muted-text">${window.ERP.escapeHtml(w.to_status)}</span></td>
                    <td>${window.ERP.escapeHtml(w.actor_name || "-")} (${window.ERP.escapeHtml(w.actor_role)})</td>
                    <td>${window.ERP.escapeHtml(w.remarks || "-")}</td>
                  </tr>
                `).join("") : `<tr><td colspan="4" class="empty-state">No transitions yet</td></tr>`}
              </tbody>
            </table>
          </div>
        </div>

        <div class="card">
          <h3 class="card-title">PR Audit Log</h3>
          <div class="table-responsive">
            <table class="data-table">
              <thead><tr><th>Time</th><th>Action</th><th>Actor</th><th>Remarks</th></tr></thead>
              <tbody>
                ${pr.audit_logs.length ? pr.audit_logs.map(a => `
                  <tr>
                    <td class="muted-text">${new Date(a.created_at).toLocaleString("en-IN")}</td>
                    <td><strong>${window.ERP.escapeHtml(a.action)}</strong></td>
                    <td>${window.ERP.escapeHtml(a.actor_name || "-")}</td>
                    <td>${window.ERP.escapeHtml(a.remarks || "-")}</td>
                  </tr>
                `).join("") : `<tr><td colspan="4" class="empty-state">No audit logs</td></tr>`}
              </tbody>
            </table>
          </div>
        </div>
      </div>
    `;
  }

  function openTechEvalModal(quotationId) {
    const criteria = [
      ["spec_compliance", "1. Technical Specification Compliance"],
      ["quality_standards", "2. Quality & Standards Certification"],
      ["delivery_feasibility", "3. Delivery Timeline Feasibility"],
      ["warranty_support", "4. Warranty & After-Sales Support"],
      ["vendor_capability", "5. Vendor Technical Capability"],
      ["compatibility", "6. Compatibility / Integration Readiness"],
      ["safety_regulatory", "7. Safety / Regulatory Compliance"],
    ];
    window.ERP.openModal("Stage 6: 7-Criteria Technical Evaluation", `
      <form id="tech-eval-form" class="stack-form">
        ${criteria.map(([key, label]) => `
          <div class="form-row-2" style="align-items:center;">
            <div class="form-group"><label>${label}</label>
              <select id="te-${key}-status">
                <option value="Pass">Pass</option>
                <option value="Conditional">Conditional</option>
                <option value="Fail">Fail</option>
              </select>
            </div>
            <div class="form-group"><label>Mandatory Remarks</label><input id="te-${key}-remarks" required value="Meets technical requirements" /></div>
          </div>
        `).join("")}
        <div class="form-row-2">
          <div class="form-group"><label>Overall Technical Decision</label>
            <select id="te-overall-status">
              <option value="Technically Accepted">Technically Accepted</option>
              <option value="Technically Rejected">Technically Rejected</option>
              <option value="Clarification Needed">Clarification Needed</option>
            </select>
          </div>
          <div class="form-group"><label>Overall Remarks (Mandatory)</label><input id="te-overall-remarks" required value="Technically compliant across all 7 criteria" /></div>
        </div>
        <button type="submit" class="btn btn-primary">Submit Technical Evaluation</button>
      </form>
    `);

    document.getElementById("tech-eval-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const body = {
        overall_status: document.getElementById("te-overall-status").value,
        overall_remarks: document.getElementById("te-overall-remarks").value.trim(),
      };
      criteria.forEach(([key]) => {
        body[`${key}_status`] = document.getElementById(`te-${key}-status`).value;
        body[`${key}_remarks`] = document.getElementById(`te-${key}-remarks`).value.trim();
      });
      try {
        await window.ERP.api(`/api/procurement/quotations/${quotationId}/technical-evaluate/`, { method: "POST", body });
        window.ERP.toast("Technical Evaluation recorded", "success");
        window.ERP.closeModal();
        window.ERP.loadNotifications();
        renderPRDetail(selectedPrId);
      } catch (err) { window.ERP.toast(err.message, "error"); }
    });
  }

  async function openCommEvalModal(quotationId) {
    const q = await window.ERP.api(`/api/procurement/quotations/${quotationId}/`);
    window.ERP.openModal(`Stage 7: Commercial Evaluation (${q.vendor_name})`, `
      <form id="comm-eval-form" class="stack-form">
        <div class="form-row-3">
          <div class="form-group"><label>Gross Amount</label><input type="number" step="0.01" id="ce-gross" value="${q.gross_amount}" /></div>
          <div class="form-group"><label>Discount</label><input type="number" step="0.01" id="ce-disc" value="${q.discount_amount}" /></div>
          <div class="form-group"><label>GST Amount</label><input type="number" step="0.01" id="ce-gst" value="${q.gst_amount}" /></div>
          <div class="form-group"><label>Other Taxes</label><input type="number" step="0.01" id="ce-other-tax" value="${q.other_taxes}" /></div>
          <div class="form-group"><label>Freight</label><input type="number" step="0.01" id="ce-freight" value="${q.freight_charges}" /></div>
          <div class="form-group"><label>Installation</label><input type="number" step="0.01" id="ce-install" value="${q.installation_charges}" /></div>
        </div>
        <div class="form-row-2">
          <div class="form-group"><label>Other Charges</label><input type="number" step="0.01" id="ce-other" value="${q.other_charges}" /></div>
          <div class="form-group"><label>Correction Reason (Mandatory if amounts modified)</label><input id="ce-reason" placeholder="Audit reason for commercial adjustment" /></div>
        </div>
        <div class="form-group"><label>Commercial Remarks</label><input id="ce-remarks" value="${window.ERP.escapeHtml(q.commercial_remarks || "Commercial terms verified")}" /></div>
        <button type="submit" class="btn btn-primary">Save Commercial Evaluation</button>
      </form>
    `);

    document.getElementById("comm-eval-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      try {
        await window.ERP.api(`/api/procurement/quotations/${quotationId}/commercial-evaluate/`, {
          method: "POST",
          body: {
            gross_amount: document.getElementById("ce-gross").value,
            discount_amount: document.getElementById("ce-disc").value,
            gst_amount: document.getElementById("ce-gst").value,
            other_taxes: document.getElementById("ce-other-tax").value,
            freight_charges: document.getElementById("ce-freight").value,
            installation_charges: document.getElementById("ce-install").value,
            other_charges: document.getElementById("ce-other").value,
            correction_reason: document.getElementById("ce-reason").value.trim(),
            commercial_remarks: document.getElementById("ce-remarks").value.trim(),
          },
        });
        window.ERP.toast("Commercial Evaluation updated", "success");
        window.ERP.closeModal();
        renderPRDetail(selectedPrId);
      } catch (err) { window.ERP.toast(err.message, "error"); }
    });
  }

  async function confirmGRN(grnId) {
    try {
      await window.ERP.api(`/api/procurement/grns/${grnId}/confirm/`, { method: "POST" });
      window.ERP.toast("GRN confirmed & StockItem updated (IN_GR)", "success");
      renderPRDetail(selectedPrId);
    } catch (err) { window.ERP.toast(err.message, "error"); }
  }

  // ---- 3. VENDORS & STOCK ----
  async function loadVendorsAndStock() {
    const container = document.getElementById("proc-tab-vendors");
    try {
      const [vendors, stock, txs] = await Promise.all([
        window.ERP.api("/api/procurement/vendors/"),
        window.ERP.api("/api/procurement/stock/"),
        window.ERP.api("/api/procurement/stock/transactions/"),
      ]);
      cachedVendors = vendors;
      cachedStock = stock;
      const canAddVendor = ["ADMIN", "PROCUREMENT_HEAD", "PROCUREMENT_OFFICER"].includes(role());
      container.innerHTML = `
        <div class="grid-2col">
          <div class="card">
            <div class="toolbar">
              <h3 class="card-title" style="margin:0;">Approved Vendor Master</h3>
              ${canAddVendor ? `<button class="btn btn-primary btn-sm" id="add-vendor-btn">Add Vendor</button>` : ""}
            </div>
            <div class="table-responsive">
              <table class="data-table">
                <thead><tr><th>Code</th><th>Name</th><th>GSTIN</th><th>Category</th><th>Rating</th></tr></thead>
                <tbody>
                  ${vendors.map(v => `
                    <tr>
                      <td><code>${window.ERP.escapeHtml(v.vendor_code)}</code></td>
                      <td><strong>${window.ERP.escapeHtml(v.name)}</strong><br/><span class="muted-text">${window.ERP.escapeHtml(v.email)}</span></td>
                      <td>${window.ERP.escapeHtml(v.gstin || "-")}</td>
                      <td>${window.ERP.escapeHtml(v.category)}</td>
                      <td>${v.rating} / 5.0</td>
                    </tr>
                  `).join("")}
                </tbody>
              </table>
            </div>
          </div>

          <div class="card">
            <h3 class="card-title">Warehouse Stock Inventory</h3>
            <div class="table-responsive">
              <table class="data-table">
                <thead><tr><th>Code</th><th>Item Name</th><th class="text-right">Current Stock</th><th class="text-right">Unit Cost</th><th>Location</th></tr></thead>
                <tbody>
                  ${stock.map(s => `
                    <tr>
                      <td><code>${window.ERP.escapeHtml(s.item_code)}</code></td>
                      <td><strong>${window.ERP.escapeHtml(s.item_name)}</strong></td>
                      <td class="text-right num"><strong>${s.current_stock}</strong> ${window.ERP.escapeHtml(s.unit)}</td>
                      <td class="text-right num">${window.ERP.formatINR(s.unit_cost)}</td>
                      <td>${window.ERP.escapeHtml(s.warehouse_location)}</td>
                    </tr>
                  `).join("")}
                </tbody>
              </table>
            </div>
          </div>
        </div>

        <div class="card">
          <h3 class="card-title">Stock Ledger Transactions (IN_GR Inward History)</h3>
          <div class="table-responsive">
            <table class="data-table">
              <thead><tr><th>Date</th><th>Item</th><th>Type</th><th class="text-right">Qty</th><th>Reference</th><th>Performed By</th><th>Remarks</th></tr></thead>
              <tbody>
                ${txs.length ? txs.map(t => `
                  <tr>
                    <td class="muted-text">${new Date(t.created_at).toLocaleString("en-IN")}</td>
                    <td>${window.ERP.escapeHtml(t.stock_item_code)} - ${window.ERP.escapeHtml(t.stock_item_name)}</td>
                    <td><span class="badge badge-success">${window.ERP.escapeHtml(t.transaction_type)}</span></td>
                    <td class="text-right num">+${t.quantity}</td>
                    <td><code>${window.ERP.escapeHtml(t.reference_number)}</code></td>
                    <td>${window.ERP.escapeHtml(t.performed_by_name || "-")}</td>
                    <td>${window.ERP.escapeHtml(t.remarks)}</td>
                  </tr>
                `).join("") : `<tr><td colspan="7" class="empty-state">No stock transactions yet</td></tr>`}
              </tbody>
            </table>
          </div>
        </div>
      `;

      const addVBtn = document.getElementById("add-vendor-btn");
      if (addVBtn) addVBtn.addEventListener("click", openAddVendorModal);
    } catch (err) {
      container.innerHTML = `<div class="alert alert-error">${window.ERP.escapeHtml(err.message)}</div>`;
    }
  }

  function openAddVendorModal() {
    window.ERP.openModal("Add Approved Vendor", `
      <form id="add-vendor-form" class="stack-form">
        <div class="form-row-2">
          <div class="form-group"><label>Vendor Name</label><input id="vnd-name" required /></div>
          <div class="form-group"><label>Email</label><input type="email" id="vnd-email" required /></div>
        </div>
        <div class="form-row-3">
          <div class="form-group"><label>Phone</label><input id="vnd-phone" /></div>
          <div class="form-group"><label>GSTIN</label><input id="vnd-gstin" /></div>
          <div class="form-group"><label>Category</label><input id="vnd-cat" value="IT Hardware" /></div>
        </div>
        <button type="submit" class="btn btn-primary">Save Vendor</button>
      </form>
    `);
    document.getElementById("add-vendor-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      try {
        await window.ERP.api("/api/procurement/vendors/", {
          method: "POST",
          body: {
            name: document.getElementById("vnd-name").value.trim(),
            email: document.getElementById("vnd-email").value.trim(),
            phone: document.getElementById("vnd-phone").value.trim(),
            gstin: document.getElementById("vnd-gstin").value.trim(),
            category: document.getElementById("vnd-cat").value.trim(),
          },
        });
        window.ERP.toast("Vendor created", "success");
        window.ERP.closeModal();
        loadVendorsAndStock();
      } catch (err) { window.ERP.toast(err.message, "error"); }
    });
  }

  // ---- 4. REPORTS & AUDIT LOGS ----
  async function loadReportsAndAudit() {
    const container = document.getElementById("proc-tab-reports");
    try {
      const [rep, logs] = await Promise.all([
        window.ERP.api("/api/procurement/reports/"),
        window.ERP.api("/api/procurement/audit-logs/"),
      ]);
      container.innerHTML = `
        <div class="kpi-grid">
          <div class="kpi-card"><div class="kpi-label">Completed Lifecycles</div><div class="kpi-value">${rep.completed_count}</div><div class="kpi-sub">Stage 14 complete</div></div>
          <div class="kpi-card"><div class="kpi-label">Avg Cycle Time</div><div class="kpi-value">${rep.avg_cycle_days} days</div><div class="kpi-sub">PR Creation to Stage 14</div></div>
          <div class="kpi-card"><div class="kpi-label">Invoice Exceptions</div><div class="kpi-value">${rep.invoice_exceptions.length}</div><div class="kpi-sub">3-Way Match holds &amp; resolved</div></div>
        </div>

        <div class="grid-2col">
          <div class="card">
            <h3 class="card-title">Estimated Spend by Department</h3>
            <table class="data-table">
              <thead><tr><th>Department</th><th class="text-right">PR Count</th><th class="text-right">Estimated Spend</th></tr></thead>
              <tbody>
                ${rep.spend_by_department.map(d => `
                  <tr><td>${window.ERP.escapeHtml(d.department)}</td><td class="text-right num">${d.pr_count}</td><td class="text-right num">${window.ERP.formatINR(d.estimated_spend)}</td></tr>
                `).join("")}
              </tbody>
            </table>
          </div>

          <div class="card">
            <h3 class="card-title">Vendor Spend Performance</h3>
            <table class="data-table">
              <thead><tr><th>Vendor</th><th class="text-right">PO Count</th><th class="text-right">PO Value</th></tr></thead>
              <tbody>
                ${rep.vendor_performance.length ? rep.vendor_performance.map(v => `
                  <tr><td>${window.ERP.escapeHtml(v.vendor__name)}</td><td class="text-right num">${v.po_count}</td><td class="text-right num">${window.ERP.formatINR(v.total_value)}</td></tr>
                `).join("") : `<tr><td colspan="3" class="empty-state">No POs issued yet</td></tr>`}
              </tbody>
            </table>
          </div>
        </div>

        <div class="card">
          <h3 class="card-title">Enterprise Procurement Audit Trail</h3>
          <div class="table-responsive">
            <table class="data-table">
              <thead><tr><th>Timestamp</th><th>PR #</th><th>Stage</th><th>Action</th><th>Actor (Role)</th><th>Remarks</th></tr></thead>
              <tbody>
                ${logs.map(l => `
                  <tr>
                    <td class="muted-text">${new Date(l.created_at).toLocaleString("en-IN")}</td>
                    <td><code>${window.ERP.escapeHtml(l.pr_number || "-")}</code></td>
                    <td>${l.stage ? `Stage ${l.stage}` : "-"}</td>
                    <td><strong>${window.ERP.escapeHtml(l.action)}</strong></td>
                    <td>${window.ERP.escapeHtml(l.actor_name || "-")} (${window.ERP.escapeHtml(l.actor_role)})</td>
                    <td>${window.ERP.escapeHtml(l.remarks || "-")}</td>
                  </tr>
                `).join("")}
              </tbody>
            </table>
          </div>
        </div>
      `;
    } catch (err) {
      container.innerHTML = `<div class="alert alert-error">${window.ERP.escapeHtml(err.message)}</div>`;
    }
  }

  // ---- 5. ADMIN USER & ROLE MANAGEMENT ----
  async function loadUsersAdmin() {
    const container = document.getElementById("proc-tab-users");
    try {
      const users = await window.ERP.api("/api/procurement/users/");
      container.innerHTML = `
        <div class="card">
          <div class="toolbar">
            <h3 class="card-title" style="margin:0;">Enterprise User &amp; Role Management (RBAC)</h3>
            <button type="button" class="btn btn-primary btn-sm" id="add-rbac-user-btn">Create User</button>
          </div>
          <div class="table-responsive">
            <table class="data-table">
              <thead><tr><th>Username</th><th>Email</th><th>Role</th><th>Department</th><th>Status</th><th class="text-right">Action</th></tr></thead>
              <tbody>
                ${users.map(u => `
                  <tr>
                    <td><strong>${window.ERP.escapeHtml(u.username)}</strong></td>
                    <td>${window.ERP.escapeHtml(u.email)}</td>
                    <td><span class="badge badge-primary">${window.ERP.escapeHtml(u.role)}</span></td>
                    <td>${window.ERP.escapeHtml(u.department || "-")}</td>
                    <td>${u.is_active ? `<span class="badge badge-success">Active</span>` : `<span class="badge badge-danger">Inactive</span>`}</td>
                    <td class="text-right"><button class="btn btn-outline btn-sm" onclick="window.ProcurementApp.editUser(${u.id})">Edit Role</button></td>
                  </tr>
                `).join("")}
              </tbody>
            </table>
          </div>
        </div>
      `;
      document.getElementById("add-rbac-user-btn").addEventListener("click", () => openUserModal());
    } catch (err) {
      container.innerHTML = `<div class="alert alert-error">${window.ERP.escapeHtml(err.message)}</div>`;
    }
  }

  function openUserModal(u = null) {
    const roles = ["ADMIN", "ADMIN_LITE", "REQUESTER", "HOD", "PROCUREMENT_HEAD", "PROCUREMENT_OFFICER", "ACCOUNTANT", "STORE_USER"];
    window.ERP.openModal(u ? `Edit Role: ${u.username}` : "Create RBAC User", `
      <form id="rbac-user-form" class="stack-form">
        <div class="form-row-2">
          <div class="form-group"><label>Username</label><input id="ru-username" required value="${window.ERP.escapeHtml(u ? u.username : "")}" ${u ? "readonly" : ""} /></div>
          <div class="form-group"><label>Email</label><input type="email" id="ru-email" value="${window.ERP.escapeHtml(u ? u.email : "")}" /></div>
        </div>
        <div class="form-row-2">
          <div class="form-group"><label>Role</label>
            <select id="ru-role">${roles.map(r => `<option value="${r}" ${u && u.role === r ? "selected" : ""}>${r}</option>`).join("")}</select>
          </div>
          <div class="form-group"><label>Department</label><input id="ru-dept" value="${window.ERP.escapeHtml(u ? u.department : "IT")}" /></div>
        </div>
        <div class="form-group"><label>Password ${u ? "(Leave blank to keep existing)" : ""}</label><input type="password" id="ru-pass" ${u ? "" : "required"} placeholder="Set a password (minimum 8 characters)" /></div>
        <button type="submit" class="btn btn-primary">${u ? "Update User Role" : "Create User"}</button>
      </form>
    `);
    document.getElementById("rbac-user-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const body = {
        username: document.getElementById("ru-username").value.trim(),
        email: document.getElementById("ru-email").value.trim(),
        role: document.getElementById("ru-role").value,
        department: document.getElementById("ru-dept").value.trim(),
      };
      const pwd = document.getElementById("ru-pass").value;
      if (pwd) body.password = pwd;
      try {
        if (u) {
          await window.ERP.api(`/api/procurement/users/${u.id}/`, { method: "PATCH", body });
        } else {
          await window.ERP.api("/api/procurement/users/", { method: "POST", body });
        }
        window.ERP.toast("User saved", "success");
        window.ERP.closeModal();
        loadUsersAdmin();
      } catch (err) { window.ERP.toast(err.message, "error"); }
    });
  }

  async function editUser(id) {
    const u = await window.ERP.api(`/api/procurement/users/${id}/`);
    openUserModal(u);
  }

  window.ProcurementApp = {
    init,
    openPR: (id) => { selectedPrId = id; renderPRDetail(id); },
    backToList: () => { selectedPrId = null; loadPRWorkspace(); },
    openTechEvalModal,
    openCommEvalModal,
    confirmGRN,
    editUser,
  };
})();
