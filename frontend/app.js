/* Echo Core Application (Auth, RBAC, Employee Master, Direct Purchase, Accounting) */
(function () {
  "use strict";

  const metaApiBase = document.querySelector('meta[name="api-base-url"]');
  const API_BASE = window.API_BASE_URL || (metaApiBase && metaApiBase.content) || localStorage.getItem("echo_api_base") || "";
  let currentUser = null;
  let csrfToken = "";
  let activeModule = "employees";
  let activePurchaseSubtab = "po";
  let cachedDirectPOs = [];

  function escapeHtml(str) {
    if (str === null || str === undefined) return "";
    return String(str)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function formatINR(value) {
    const num = Number(value || 0);
    if (!Number.isFinite(num)) return "₹0.00";
    const sign = num < 0 ? "-" : "";
    const abs = Math.abs(num).toFixed(2);
    const [intPart, decPart] = abs.split(".");
    if (intPart.length <= 3) {
      return `${sign}₹${intPart}.${decPart}`;
    }
    const lastThree = intPart.slice(-3);
    const rest = intPart.slice(0, -3);
    const formattedRest = rest.replace(/\B(?=(\d{2})+(?!\d))/g, ",");
    return `${sign}₹${formattedRest},${lastThree}.${decPart}`;
  }

  function getCookie(name) {
    const match = document.cookie.match(new RegExp("(^| )" + name + "=([^;]+)"));
    return match ? decodeURIComponent(match[2]) : "";
  }

  async function api(path, options = {}) {
    const method = (options.method || "GET").toUpperCase();
    const headers = Object.assign({}, options.headers || {});
    const isFormData = options.body instanceof FormData;
    if (!isFormData && options.body && typeof options.body === "object") {
      headers["Content-Type"] = "application/json";
      options.body = JSON.stringify(options.body);
    }
    if (!["GET", "HEAD", "OPTIONS"].includes(method)) {
      const token = getCookie("csrftoken") || csrfToken;
      if (token) headers["X-CSRFToken"] = token;
    }

    const res = await fetch(`${API_BASE}${path}`, {
      ...options,
      method,
      headers,
      credentials: "include",
    });

    if (options.rawResponse) {
      if (!res.ok) {
        const errText = await res.text();
        throw new Error(errText || `HTTP ${res.status}`);
      }
      return res;
    }

    const contentType = res.headers.get("content-type") || "";
    const data = contentType.includes("application/json") ? await res.json() : await res.text();
    if (!res.ok) {
      const msg = (data && data.detail) || (typeof data === "string" ? data : JSON.stringify(data));
      const err = new Error(msg || `Request failed (${res.status})`);
      err.status = res.status;
      throw err;
    }
    return data;
  }

  function toast(message, type = "info") {
    const container = document.getElementById("toast-container");
    const el = document.createElement("div");
    el.className = `toast toast-${type}`;
    el.textContent = message;
    container.appendChild(el);
    setTimeout(() => el.remove(), 3800);
  }

  function openModal(title, htmlContent) {
    document.getElementById("modal-title").textContent = title;
    document.getElementById("modal-body").innerHTML = htmlContent;
    document.getElementById("modal-backdrop").classList.remove("hidden");
  }

  function closeModal() {
    document.getElementById("modal-backdrop").classList.add("hidden");
    document.getElementById("modal-body").innerHTML = "";
  }

  function statusBadge(text) {
    const t = String(text || "");
    const lower = t.toLowerCase();
    let cls = "badge-neutral";
    if (["approved", "settled", "matched", "3-way matched", "process complete", "technically accepted", "final hod approved", "fully received", "received", "resolved"].some(k => lower.includes(k))) {
      cls = "badge-success";
    } else if (["rejected", "exception", "disputed", "damaged", "technically rejected", "variance"].some(k => lower.includes(k))) {
      cls = "badge-danger";
    } else if (["pending", "clarification", "revised", "partially", "unpaid", "hold"].some(k => lower.includes(k))) {
      cls = "badge-warning";
    } else if (["issued", "assigned", "dispatched", "evaluation", "statement", "verified"].some(k => lower.includes(k))) {
      cls = "badge-primary";
    }
    return `<span class="badge ${cls}">${escapeHtml(t)}</span>`;
  }

  // ---- AUTH & SESSION ----
  async function checkSession() {
    try {
      const res = await api("/api/auth/user/");
      if (res.csrfToken) csrfToken = res.csrfToken;
      if (res.authenticated && res.user) {
        onAuthenticated(res.user);
      } else {
        showLogin();
      }
    } catch (_) {
      try {
        const c = await api("/api/auth/csrf/");
        if (c.csrfToken) csrfToken = c.csrfToken;
      } catch (__) {}
      showLogin();
    }
  }

  function showLogin() {
    currentUser = null;
    document.getElementById("app-shell").classList.add("hidden");
    document.getElementById("login-view").classList.remove("hidden");
  }

  function onAuthenticated(user) {
    currentUser = user;
    document.getElementById("login-view").classList.add("hidden");
    document.getElementById("app-shell").classList.remove("hidden");
    document.getElementById("header-username").textContent = user.username;
    document.getElementById("header-role").textContent = user.role;
    const deptChip = document.getElementById("header-dept");
    if (user.department) {
      deptChip.textContent = user.department;
      deptChip.classList.remove("hidden");
    } else {
      deptChip.classList.add("hidden");
    }

    configureNavForRole(user.role);
    if (user.role === "ADMIN_LITE") {
      document.getElementById("notif-wrapper").classList.add("hidden");
      switchModule("employees");
    } else {
      document.getElementById("notif-wrapper").classList.remove("hidden");
      loadNotifications();
      if (["REQUESTER", "HOD", "PROCUREMENT_HEAD", "PROCUREMENT_OFFICER", "STORE_USER"].includes(user.role)) {
        switchModule("procurement");
      } else {
        switchModule("employees");
      }
    }
  }

  function configureNavForRole(role) {
    const navEmp = document.getElementById("nav-employees");
    const navPurch = document.getElementById("nav-purchase");
    const navAcc = document.getElementById("nav-accounting");
    const navProc = document.getElementById("nav-procurement");
    const lockIcon = document.getElementById("nav-proc-lock");
    const empAdminBtns = document.getElementById("emp-admin-actions");

    // Reset visibility
    [navEmp, navPurch, navAcc, navProc].forEach(el => {
      el.classList.remove("hidden", "locked");
    });
    lockIcon.classList.add("hidden");

    if (role === "ADMIN_LITE") {
      navProc.classList.add("locked");
      lockIcon.classList.remove("hidden");
      empAdminBtns.classList.remove("hidden");
    } else if (role === "ADMIN") {
      empAdminBtns.classList.remove("hidden");
    } else {
      empAdminBtns.classList.add("hidden");
      if (!["ACCOUNTANT", "STORE_USER"].includes(role)) {
        navPurch.classList.add("hidden");
      }
      if (role !== "ACCOUNTANT") {
        navAcc.classList.add("hidden");
      }
    }
  }

  function switchModule(moduleName) {
    activeModule = moduleName;
    document.querySelectorAll(".nav-tab").forEach(btn => {
      btn.classList.toggle("active", btn.dataset.module === moduleName);
    });
    document.querySelectorAll(".module-section").forEach(sec => sec.classList.add("hidden"));
    const target = document.getElementById(`module-${moduleName}`);
    if (target) target.classList.remove("hidden");

    if (moduleName === "employees") loadEmployees();
    if (moduleName === "purchase") loadPurchaseModule();
    if (moduleName === "accounting") loadAccountingLedger();
    if (moduleName === "procurement") {
      if (currentUser && currentUser.role === "ADMIN_LITE") {
        document.getElementById("procurement-locked-banner").classList.remove("hidden");
        document.getElementById("procurement-workspace").classList.add("hidden");
      } else {
        document.getElementById("procurement-locked-banner").classList.add("hidden");
        document.getElementById("procurement-workspace").classList.remove("hidden");
        if (window.ProcurementApp) window.ProcurementApp.init();
      }
    }
  }

  // ---- NOTIFICATIONS ----
  async function loadNotifications() {
    if (!currentUser || currentUser.role === "ADMIN_LITE") return;
    try {
      const data = await api("/api/procurement/notifications/");
      const badge = document.getElementById("notif-badge");
      if (data.unread_count > 0) {
        badge.textContent = data.unread_count;
        badge.classList.remove("hidden");
      } else {
        badge.classList.add("hidden");
      }
      const list = document.getElementById("notif-list");
      if (!data.notifications.length) {
        list.innerHTML = `<div class="empty-state">No notifications</div>`;
        return;
      }
      list.innerHTML = data.notifications.map(n => `
        <div class="notif-item ${n.is_read ? "" : "unread"}" data-notif-id="${n.id}">
          <div class="notif-item-title">${escapeHtml(n.title)}</div>
          <div class="notif-item-msg">${escapeHtml(n.message)}</div>
          <div class="notif-item-time">${new Date(n.created_at).toLocaleString("en-IN")}</div>
        </div>
      `).join("");
      list.querySelectorAll(".notif-item").forEach(item => {
        item.addEventListener("click", async () => {
          await api(`/api/procurement/notifications/${item.dataset.notifId}/read/`, { method: "POST" });
          loadNotifications();
        });
      });
    } catch (_) {}
  }

  // ---- MODULE 1: EMPLOYEE MASTER ----
  async function loadEmployees() {
    const search = document.getElementById("emp-search").value.trim();
    const dept = document.getElementById("emp-dept-filter").value;
    const params = new URLSearchParams();
    if (search) params.set("search", search);
    if (dept) params.set("department", dept);

    try {
      const rows = await api(`/api/employees/?${params.toString()}`);
      const canEdit = currentUser && ["ADMIN", "ADMIN_LITE"].includes(currentUser.role);
      const tbody = document.getElementById("emp-table-body");
      if (!rows.length) {
        tbody.innerHTML = `<tr><td colspan="6" class="empty-state">No employees found</td></tr>`;
        return;
      }
      tbody.innerHTML = rows.map(e => `
        <tr>
          <td><code>${escapeHtml(e.emp_id)}</code></td>
          <td><strong>${escapeHtml(e.name)}</strong></td>
          <td>${escapeHtml(e.email)}</td>
          <td><span class="badge badge-primary">${escapeHtml(e.department)}</span></td>
          <td>${escapeHtml(e.designation)}</td>
          <td class="text-right">
            ${canEdit ? `
              <button class="btn btn-outline btn-sm" onclick="window.ERP.editEmployee(${e.id})">Edit</button>
              <button class="btn btn-danger btn-sm" onclick="window.ERP.deleteEmployee(${e.id})">Delete</button>
            ` : `<span class="muted-text">Read-only</span>`}
          </td>
        </tr>
      `).join("");
    } catch (err) {
      toast(err.message, "error");
    }
  }

  function openEmployeeModal(emp = null) {
    openModal(emp ? `Edit Employee ${emp.emp_id}` : "Add New Employee", `
      <form id="emp-modal-form" class="stack-form">
        <div class="form-row-2">
          <div class="form-group">
            <label>Employee ID</label>
            <input id="m-emp-id" required value="${escapeHtml(emp ? emp.emp_id : "")}" placeholder="e.g. EMP-009" />
          </div>
          <div class="form-group">
            <label>Full Name</label>
            <input id="m-emp-name" required value="${escapeHtml(emp ? emp.name : "")}" />
          </div>
        </div>
        <div class="form-group">
          <label>Email</label>
          <input id="m-emp-email" type="email" required value="${escapeHtml(emp ? emp.email : "")}" />
        </div>
        <div class="form-row-2">
          <div class="form-group">
            <label>Department</label>
            <select id="m-emp-dept" required>
              ${["IT", "Finance", "Procurement", "Operations", "Warehouse", "HR"].map(d =>
                `<option value="${d}" ${emp && emp.department === d ? "selected" : ""}>${d}</option>`
              ).join("")}
            </select>
          </div>
          <div class="form-group">
            <label>Designation</label>
            <input id="m-emp-desig" required value="${escapeHtml(emp ? emp.designation : "")}" />
          </div>
        </div>
        <button type="submit" class="btn btn-primary">${emp ? "Update Employee" : "Create Employee"}</button>
      </form>
    `);

    document.getElementById("emp-modal-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const payload = {
        emp_id: document.getElementById("m-emp-id").value.trim(),
        name: document.getElementById("m-emp-name").value.trim(),
        email: document.getElementById("m-emp-email").value.trim(),
        department: document.getElementById("m-emp-dept").value,
        designation: document.getElementById("m-emp-desig").value.trim(),
      };
      try {
        if (emp) {
          await api(`/api/employees/${emp.id}/`, { method: "PUT", body: payload });
          toast("Employee updated", "success");
        } else {
          await api("/api/employees/", { method: "POST", body: payload });
          toast("Employee created", "success");
        }
        closeModal();
        loadEmployees();
      } catch (err) {
        toast(err.message, "error");
      }
    });
  }

  async function editEmployee(id) {
    try {
      const emp = await api(`/api/employees/${id}/`);
      openEmployeeModal(emp);
    } catch (err) {
      toast(err.message, "error");
    }
  }

  async function deleteEmployee(id) {
    if (!confirm("Delete this employee record?")) return;
    try {
      await api(`/api/employees/${id}/`, { method: "DELETE" });
      toast("Employee deleted", "success");
      loadEmployees();
    } catch (err) {
      toast(err.message, "error");
    }
  }

  // ---- MODULE 2: DIRECT PURCHASE MODULE ----
  function switchPurchaseSubtab(sub) {
    activePurchaseSubtab = sub;
    document.querySelectorAll("#module-purchase .subtab-btn").forEach(b => {
      b.classList.toggle("active", b.dataset.subtab === sub);
    });
    document.querySelectorAll(".purchase-subtab").forEach(el => el.classList.add("hidden"));
    document.getElementById(`purchase-subtab-${sub}`).classList.remove("hidden");
    loadPurchaseModule();
  }

  async function loadPurchaseModule() {
    try {
      const search = document.getElementById("dpo-search").value.trim();
      cachedDirectPOs = await api(`/api/purchase-orders/${search ? "?search=" + encodeURIComponent(search) : ""}`);
      if (activePurchaseSubtab === "po") renderDirectPOs(cachedDirectPOs);
      if (activePurchaseSubtab === "grn") await loadDirectGRNs();
      if (activePurchaseSubtab === "invoice") await loadDirectInvoices();
    } catch (err) {
      toast(err.message, "error");
    }
  }

  function renderDirectPOs(pos) {
    const tbody = document.getElementById("dpo-table-body");
    if (!pos.length) {
      tbody.innerHTML = `<tr><td colspan="9" class="empty-state">No direct purchase orders yet</td></tr>`;
      return;
    }
    tbody.innerHTML = pos.map(po => `
      <tr>
        <td><code>${escapeHtml(po.po_number)}</code></td>
        <td><strong>${escapeHtml(po.vendor_name)}</strong></td>
        <td>${escapeHtml(po.department)}</td>
        <td>${escapeHtml(po.order_date)}</td>
        <td class="text-right num">${formatINR(po.subtotal)}</td>
        <td class="text-right num">${formatINR(po.discount_amount)}</td>
        <td class="text-right num">${formatINR(po.tax_amount)} (${po.tax_percent}%)</td>
        <td class="text-right num"><strong>${formatINR(po.grand_total)}</strong></td>
        <td>${statusBadge(po.status)}</td>
      </tr>
    `).join("");
  }

  function openCreateDirectPOModal() {
    openModal("Create Direct Purchase Order", `
      <form id="dpo-form" class="stack-form">
        <div class="form-row-2">
          <div class="form-group"><label>Vendor Name</label><input id="dpo-vendor" required /></div>
          <div class="form-group"><label>Vendor GSTIN</label><input id="dpo-gstin" placeholder="27AABCU9603R1ZM" /></div>
        </div>
        <div class="form-row-3">
          <div class="form-group"><label>Department</label><input id="dpo-dept" value="IT" required /></div>
          <div class="form-group"><label>Tax %</label><input id="dpo-tax" type="number" step="0.01" value="18" /></div>
          <div class="form-group">
            <label>Discount</label>
            <div style="display:flex;gap:6px;">
              <select id="dpo-disc-type"><option value="fixed">Fixed INR</option><option value="percent">Percent %</option></select>
              <input id="dpo-disc-val" type="number" step="0.01" value="0" style="width:90px;" />
            </div>
          </div>
        </div>
        <div class="card" style="padding:12px;margin-bottom:0;">
          <div class="toolbar" style="margin-bottom:8px;">
            <strong>Line Items</strong>
            <button type="button" class="btn btn-secondary btn-sm" id="dpo-add-item-btn">Add Item</button>
          </div>
          <div id="dpo-items-container" class="stack-form"></div>
        </div>
        <button type="submit" class="btn btn-primary">Issue Purchase Order</button>
      </form>
    `);

    const container = document.getElementById("dpo-items-container");
    function addRow() {
      const row = document.createElement("div");
      row.className = "form-row-3";
      row.innerHTML = `
        <input type="text" class="dpo-item-name" placeholder="Item name" required />
        <input type="number" step="0.01" class="dpo-item-qty" placeholder="Qty" value="1" required />
        <input type="number" step="0.01" class="dpo-item-price" placeholder="Unit Price (INR)" value="1000" required />
      `;
      container.appendChild(row);
    }
    addRow();
    document.getElementById("dpo-add-item-btn").addEventListener("click", addRow);

    document.getElementById("dpo-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const items = Array.from(container.children).map(row => ({
        item_name: row.querySelector(".dpo-item-name").value.trim(),
        quantity: row.querySelector(".dpo-item-qty").value,
        unit_price: row.querySelector(".dpo-item-price").value,
        unit: "Nos",
      }));
      try {
        await api("/api/purchase-orders/", {
          method: "POST",
          body: {
            vendor_name: document.getElementById("dpo-vendor").value.trim(),
            vendor_gstin: document.getElementById("dpo-gstin").value.trim(),
            department: document.getElementById("dpo-dept").value.trim(),
            tax_percent: document.getElementById("dpo-tax").value,
            discount_type: document.getElementById("dpo-disc-type").value,
            discount_value: document.getElementById("dpo-disc-val").value,
            status: "Issued",
            items,
          },
        });
        toast("Direct Purchase Order issued", "success");
        closeModal();
        loadPurchaseModule();
      } catch (err) {
        toast(err.message, "error");
      }
    });
  }

  async function loadDirectGRNs() {
    const grns = await api("/api/goods-receipts/");
    const tbody = document.getElementById("dgrn-table-body");
    if (!grns.length) {
      tbody.innerHTML = `<tr><td colspan="7" class="empty-state">No Goods Receipts recorded</td></tr>`;
      return;
    }
    tbody.innerHTML = grns.map(g => `
      <tr>
        <td><code>${escapeHtml(g.grn_number)}</code></td>
        <td><code>${escapeHtml(g.po_number)}</code></td>
        <td>${escapeHtml(g.vendor_name)}</td>
        <td>${escapeHtml(g.received_date)}</td>
        <td>${escapeHtml(g.challan_number || "-")}</td>
        <td>${statusBadge(g.status)}</td>
        <td>${g.items.map(i => `${escapeHtml(i.item_name)} (Acc: ${i.accepted_qty}, Rej: ${i.rejected_qty})`).join("<br/>")}</td>
      </tr>
    `).join("");
  }

  function openCreateDirectGRNModal() {
    if (!cachedDirectPOs.length) {
      toast("Create a Purchase Order first", "warning");
      return;
    }
    openModal("Record Goods Receipt (Direct Purchase)", `
      <form id="dgrn-form" class="stack-form">
        <div class="form-row-2">
          <div class="form-group">
            <label>Purchase Order</label>
            <select id="dgrn-po-select" required>
              ${cachedDirectPOs.map(p => `<option value="${p.id}">${escapeHtml(p.po_number)} - ${escapeHtml(p.vendor_name)}</option>`).join("")}
            </select>
          </div>
          <div class="form-group"><label>Challan / Delivery Ref</label><input id="dgrn-challan" placeholder="CHN-001" /></div>
        </div>
        <div id="dgrn-items-box" class="stack-form"></div>
        <button type="submit" class="btn btn-primary">Save Goods Receipt</button>
      </form>
    `);

    function populateItems() {
      const poId = Number(document.getElementById("dgrn-po-select").value);
      const po = cachedDirectPOs.find(p => p.id === poId);
      const box = document.getElementById("dgrn-items-box");
      if (!po) return;
      box.innerHTML = po.items.map(it => `
        <div class="card" style="padding:10px;margin-bottom:0;" data-po-item-id="${it.id}" data-item-name="${escapeHtml(it.item_name)}" data-ordered="${it.quantity}">
          <div><strong>${escapeHtml(it.item_name)}</strong> (Ordered: ${it.quantity})</div>
          <div class="form-row-3" style="margin-top:6px;">
            <div class="form-group"><label>Received</label><input type="number" step="0.01" class="grn-rec" value="${it.quantity}" /></div>
            <div class="form-group"><label>Accepted</label><input type="number" step="0.01" class="grn-acc" value="${it.quantity}" /></div>
            <div class="form-group"><label>Rejected</label><input type="number" step="0.01" class="grn-rej" value="0" /></div>
          </div>
        </div>
      `).join("");
    }
    populateItems();
    document.getElementById("dgrn-po-select").addEventListener("change", populateItems);

    document.getElementById("dgrn-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const poId = Number(document.getElementById("dgrn-po-select").value);
      const items = Array.from(document.getElementById("dgrn-items-box").children).map(card => ({
        po_item: Number(card.dataset.poItemId),
        item_name: card.dataset.itemName,
        ordered_qty: card.dataset.ordered,
        received_qty: card.querySelector(".grn-rec").value,
        accepted_qty: card.querySelector(".grn-acc").value,
        rejected_qty: card.querySelector(".grn-rej").value,
      }));
      try {
        await api("/api/goods-receipts/", {
          method: "POST",
          body: {
            purchase_order: poId,
            challan_number: document.getElementById("dgrn-challan").value.trim(),
            items,
          },
        });
        toast("Goods Receipt recorded", "success");
        closeModal();
        loadPurchaseModule();
      } catch (err) {
        toast(err.message, "error");
      }
    });
  }

  async function loadDirectInvoices() {
    const poSelect = document.getElementById("dinv-po-select");
    poSelect.innerHTML = `<option value="">-- Select PO --</option>` + cachedDirectPOs.map(p =>
      `<option value="${p.id}">${escapeHtml(p.po_number)} - ${escapeHtml(p.vendor_name)} (${formatINR(p.grand_total)})</option>`
    ).join("");
    if (!document.getElementById("dinv-date").value) {
      document.getElementById("dinv-date").value = new Date().toISOString().slice(0, 10);
    }

    const invoices = await api("/api/supplier-invoices/");
    const tbody = document.getElementById("dinv-table-body");
    if (!invoices.length) {
      tbody.innerHTML = `<tr><td colspan="6" class="empty-state">No invoices recorded</td></tr>`;
      return;
    }
    tbody.innerHTML = invoices.map(inv => `
      <tr>
        <td><code>${escapeHtml(inv.invoice_number)}</code></td>
        <td><code>${escapeHtml(inv.po_number || "-")}</code></td>
        <td>${escapeHtml(inv.vendor_name)}</td>
        <td class="text-right num">${formatINR(inv.grand_total)}</td>
        <td>${statusBadge(inv.match_status)}</td>
        <td>${statusBadge(inv.settlement_status)}</td>
      </tr>
    `).join("");
  }

  async function handleDirectInvoiceParse() {
    const fileInput = document.getElementById("dinv-pdf-file");
    if (!fileInput.files.length) {
      toast("Select a PDF file first", "warning");
      return;
    }
    const fd = new FormData();
    fd.append("file", fileInput.files[0]);
    try {
      const res = await api("/api/supplier-invoices/parse-invoice/", { method: "POST", body: fd });
      const ext = res.extracted || {};
      if (ext.invoice_number) document.getElementById("dinv-number").value = ext.invoice_number;
      if (ext.vendor_name) document.getElementById("dinv-vendor").value = ext.vendor_name;
      if (ext.vendor_gstin) document.getElementById("dinv-gstin").value = ext.vendor_gstin;
      if (ext.invoice_date) document.getElementById("dinv-date").value = ext.invoice_date;
      if (ext.subtotal) document.getElementById("dinv-subtotal").value = ext.subtotal;
      if (ext.tax_amount) document.getElementById("dinv-tax").value = ext.tax_amount;
      if (ext.grand_total) document.getElementById("dinv-total").value = ext.grand_total;
      if (res.matched_po) {
        document.getElementById("dinv-po-select").value = res.matched_po.id;
      }
      const statusBox = document.getElementById("dinv-parse-status");
      statusBox.textContent = res.matched_po
        ? `PDF parsed & matched to PO ${res.matched_po.po_number} (${formatINR(res.matched_po.grand_total)})`
        : "PDF parsed. Review extracted fields and link a PO if applicable.";
      statusBox.classList.remove("hidden");
      toast("Invoice PDF parsed", "success");
    } catch (err) {
      toast(err.message, "error");
    }
  }

  // ---- MODULE 3: ACCOUNTING & 3-WAY LEDGER ----
  async function loadAccountingLedger() {
    try {
      const data = await api("/api/accounting/ledger/");
      const s = data.summary || {};
      document.getElementById("acc-kpi-grid").innerHTML = `
        <div class="kpi-card"><div class="kpi-label">Total Invoiced</div><div class="kpi-value">${formatINR(s.total_invoiced)}</div><div class="kpi-sub">${s.total_invoices || 0} Supplier Invoices</div></div>
        <div class="kpi-card"><div class="kpi-label">Total Paid</div><div class="kpi-value" style="color:var(--success)">${formatINR(s.total_paid)}</div><div class="kpi-sub">${s.settled_count || 0} Settled</div></div>
        <div class="kpi-card"><div class="kpi-label">Balance Outstanding</div><div class="kpi-value" style="color:var(--danger)">${formatINR(s.total_outstanding)}</div><div class="kpi-sub">Payables due</div></div>
        <div class="kpi-card"><div class="kpi-label">3-Way Matched</div><div class="kpi-value">${s.matched_count || 0}</div><div class="kpi-sub">PO + GRN + Invoice aligned</div></div>
      `;

      const tbody = document.getElementById("acc-ledger-body");
      if (!data.ledger.length) {
        tbody.innerHTML = `<tr><td colspan="11" class="empty-state">No invoices in accounting ledger yet</td></tr>`;
        return;
      }
      tbody.innerHTML = data.ledger.map(row => `
        <tr>
          <td><code>${escapeHtml(row.invoice_number)}</code></td>
          <td><code>${escapeHtml(row.po_number)}</code></td>
          <td>${escapeHtml(row.vendor_name)}</td>
          <td class="num">${row.grn_accepted_qty} / ${row.grn_rejected_qty} (${row.grn_count} GRN)</td>
          <td class="text-right num">${formatINR(row.po_total)}</td>
          <td class="text-right num">${formatINR(row.invoice_total)}</td>
          <td class="text-right num">${formatINR(row.total_paid)}</td>
          <td class="text-right num"><strong>${formatINR(row.balance_due)}</strong></td>
          <td>${statusBadge(row.reconciliation_status)}</td>
          <td>${statusBadge(row.settlement_status)}</td>
          <td class="text-right">
            ${Number(row.balance_due) > 0
              ? `<button class="btn btn-primary btn-sm" onclick="window.ERP.openPaymentModal(${row.invoice_id}, '${escapeHtml(row.invoice_number)}', '${row.invoice_total}', '${row.balance_due}')">Pay</button>`
              : `<span class="badge badge-success">Settled</span>`
            }
          </td>
        </tr>
      `).join("");
    } catch (err) {
      toast(err.message, "error");
    }
  }

  function openPaymentModal(invoiceId, invoiceNumber, invoiceTotal, balanceDue) {
    openModal(`Record Vendor Payment: ${invoiceNumber}`, `
      <form id="pay-modal-form" class="stack-form">
        <div class="alert alert-info">
          Invoice Total: <strong>${formatINR(invoiceTotal)}</strong> | Remaining Balance Due: <strong>${formatINR(balanceDue)}</strong>
        </div>
        <div class="form-group">
          <label>Payment Mode</label>
          <select id="pay-mode">
            <option value="FULL">Full Settlement (100% of Remaining: ${formatINR(balanceDue)})</option>
            <option value="HALF">Half Payment (50% of Invoice: ${formatINR(Number(invoiceTotal) * 0.5)})</option>
            <option value="CUSTOM">Custom Partial Payment</option>
          </select>
        </div>
        <div class="form-group hidden" id="pay-custom-group">
          <label>Custom Payment Amount (INR)</label>
          <input type="number" step="0.01" id="pay-custom-amount" max="${balanceDue}" value="${balanceDue}" />
        </div>
        <div class="form-row-2">
          <div class="form-group">
            <label>Payment Method</label>
            <select id="pay-method">
              <option value="NEFT/RTGS">NEFT / RTGS</option>
              <option value="IMPS">IMPS</option>
              <option value="Cheque">Cheque</option>
              <option value="UPI Corporate">UPI Corporate</option>
            </select>
          </div>
          <div class="form-group">
            <label>Remarks / UTR Reference</label>
            <input id="pay-remarks" placeholder="UTR number or note" />
          </div>
        </div>
        <button type="submit" class="btn btn-success">Confirm Payment</button>
      </form>
    `);

    const modeSelect = document.getElementById("pay-mode");
    const customGroup = document.getElementById("pay-custom-group");
    modeSelect.addEventListener("change", () => {
      customGroup.classList.toggle("hidden", modeSelect.value !== "CUSTOM");
    });

    document.getElementById("pay-modal-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const mode = modeSelect.value;
      const body = {
        supplier_invoice: invoiceId,
        payment_mode: mode,
        payment_method: document.getElementById("pay-method").value,
        remarks: document.getElementById("pay-remarks").value.trim(),
      };
      if (mode === "CUSTOM") {
        body.amount_paid = document.getElementById("pay-custom-amount").value;
      }
      try {
        await api("/api/payments/", { method: "POST", body });
        toast("Payment recorded in accounting ledger", "success");
        closeModal();
        loadAccountingLedger();
      } catch (err) {
        toast(err.message, "error");
      }
    });
  }

  // ---- EVENT LISTENERS ----
  document.addEventListener("DOMContentLoaded", () => {
    document.getElementById("login-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const errBox = document.getElementById("login-error");
      errBox.classList.add("hidden");
      try {
        const res = await api("/api/auth/login/", {
          method: "POST",
          body: {
            username: document.getElementById("login-username").value.trim(),
            password: document.getElementById("login-password").value,
          },
        });
        if (res.csrfToken) csrfToken = res.csrfToken;
        onAuthenticated(res.user);
      } catch (err) {
        errBox.textContent = err.message;
        errBox.classList.remove("hidden");
      }
    });

    document.getElementById("logout-btn").addEventListener("click", async () => {
      await api("/api/auth/logout/", { method: "POST" });
      showLogin();
    });

    document.querySelectorAll(".nav-tab").forEach(btn => {
      btn.addEventListener("click", () => switchModule(btn.dataset.module));
    });

    document.getElementById("modal-close-btn").addEventListener("click", closeModal);
    document.getElementById("modal-backdrop").addEventListener("click", (e) => {
      if (e.target.id === "modal-backdrop") closeModal();
    });

    document.getElementById("notif-toggle-btn").addEventListener("click", () => {
      document.getElementById("notif-dropdown").classList.toggle("hidden");
    });
    document.getElementById("mark-all-read-btn").addEventListener("click", async () => {
      await api("/api/procurement/notifications/mark-all-read/", { method: "POST" });
      loadNotifications();
    });

    // Employee listeners
    document.getElementById("new-employee-btn").addEventListener("click", () => openEmployeeModal());
    document.getElementById("emp-refresh-btn").addEventListener("click", loadEmployees);
    document.getElementById("emp-search").addEventListener("input", loadEmployees);
    document.getElementById("emp-dept-filter").addEventListener("change", loadEmployees);

    // Purchase listeners
    document.querySelectorAll("#module-purchase .subtab-btn").forEach(b => {
      b.addEventListener("click", () => switchPurchaseSubtab(b.dataset.subtab));
    });
    document.getElementById("new-dpo-btn").addEventListener("click", openCreateDirectPOModal);
    document.getElementById("dpo-search").addEventListener("input", loadPurchaseModule);
    document.getElementById("new-dgrn-btn").addEventListener("click", openCreateDirectGRNModal);
    document.getElementById("dinv-parse-btn").addEventListener("click", handleDirectInvoiceParse);
    document.getElementById("direct-invoice-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const fd = new FormData();
      fd.append("invoice_number", document.getElementById("dinv-number").value.trim());
      const poId = document.getElementById("dinv-po-select").value;
      if (poId) fd.append("purchase_order", poId);
      fd.append("vendor_name", document.getElementById("dinv-vendor").value.trim());
      fd.append("vendor_gstin", document.getElementById("dinv-gstin").value.trim());
      fd.append("invoice_date", document.getElementById("dinv-date").value);
      fd.append("subtotal", document.getElementById("dinv-subtotal").value);
      fd.append("tax_amount", document.getElementById("dinv-tax").value);
      fd.append("grand_total", document.getElementById("dinv-total").value);
      const pdfFile = document.getElementById("dinv-pdf-file").files[0];
      if (pdfFile) fd.append("invoice_pdf", pdfFile);
      try {
        await api("/api/supplier-invoices/", { method: "POST", body: fd });
        toast("Supplier Invoice saved", "success");
        document.getElementById("direct-invoice-form").reset();
        document.getElementById("dinv-parse-status").classList.add("hidden");
        loadPurchaseModule();
      } catch (err) {
        toast(err.message, "error");
      }
    });

    document.getElementById("acc-refresh-btn").addEventListener("click", loadAccountingLedger);

    checkSession();
  });

  window.ERP = {
    apiBase: API_BASE,
    api,
    escapeHtml,
    formatINR,
    toast,
    openModal,
    closeModal,
    statusBadge,
    loadNotifications,
    editEmployee,
    deleteEmployee,
    openPaymentModal,
    get currentUser() {
      return currentUser;
    },
  };
})();
