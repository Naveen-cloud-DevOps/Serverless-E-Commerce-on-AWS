(() => {
  const cfg = window.APP_CONFIG;
  const $ = (s) => document.querySelector(s);
  const money = (c) => "$" + (Number(c) / 100).toFixed(2);

  function el(tag, props = {}, ...kids) {
    const n = Object.assign(document.createElement(tag), props);
    kids.flat().forEach((k) => n.append(k));
    return n;
  }
  function notice(msg) {
    const n = $("#notice");
    n.textContent = msg || "";
    n.hidden = !msg;
  }

  // ---- auth (Cognito hosted UI, implicit flow) ----
  let token = sessionStorage.getItem("idToken");
  if (location.hash.includes("id_token=")) {
    token = new URLSearchParams(location.hash.slice(1)).get("id_token");
    sessionStorage.setItem("idToken", token);
    history.replaceState(null, "", location.pathname);
  }
  const redirect = encodeURIComponent(location.origin + "/");
  function login() {
    location.href = `${cfg.cognitoDomain}/login?client_id=${cfg.clientId}&response_type=token&scope=openid+email&redirect_uri=${redirect}`;
  }
  function logout() {
    sessionStorage.removeItem("idToken");
    location.href = `${cfg.cognitoDomain}/logout?client_id=${cfg.clientId}&logout_uri=${redirect}`;
  }

  async function api(path, opts = {}) {
    const headers = { "Content-Type": "application/json" };
    if (token) headers.Authorization = `Bearer ${token}`;
    const r = await fetch(`/api${path}`, { ...opts, headers });
    const body = await r.json().catch(() => ({}));
    if (r.status === 401) {
      sessionStorage.removeItem("idToken");
      token = null;
      renderAuth();
      throw new Error("Session expired - please sign in again.");
    }
    if (!r.ok) throw Object.assign(new Error(body.error || r.statusText), { status: r.status });
    return body;
  }

  // ---- products ----
  async function loadProducts(q) {
    const data = await api(q ? `/search?q=${encodeURIComponent(q)}` : "/products");
    const box = $("#products");
    box.replaceChildren();
    if (!data.items.length) box.append(el("p", { className: "muted", textContent: "No products found." }));
    for (const p of data.items) {
      const btn = el("button", { textContent: "Add to cart", disabled: !p.stock });
      btn.onclick = () => addToCart(p.productId);
      box.append(
        el("div", { className: "card" },
          el("img", { src: p.imageUrl || "/assets/placeholder.svg", alt: p.name, loading: "lazy" }),
          el("strong", { textContent: p.name }),
          el("span", { className: "muted", textContent: p.description || "" }),
          el("span", { className: "price", textContent: money(p.priceCents) }),
          el("span", { className: "muted", textContent: p.stock ? `${p.stock} in stock` : "Out of stock" }),
          btn)
      );
    }
  }

  // ---- cart ----
  async function addToCart(productId) {
    if (!token) return login();
    try {
      notice("");
      await api("/cart/items", { method: "POST", body: JSON.stringify({ productId, quantity: 1 + (cartQty[productId] || 0) }) });
      await loadCart();
    } catch (e) { notice(e.message); }
  }
  let cartQty = {};
  async function loadCart() {
    const box = $("#cart");
    if (!token) return;
    const cart = await api("/cart");
    cartQty = Object.fromEntries(cart.items.map((i) => [i.productId, Number(i.quantity)]));
    box.replaceChildren();
    if (!cart.items.length) box.append(el("p", { className: "muted", textContent: "Cart is empty." }));
    for (const i of cart.items) {
      const rm = el("button", { className: "link", textContent: "remove" });
      rm.onclick = async () => { await api(`/cart/items/${encodeURIComponent(i.productId)}`, { method: "DELETE" }); loadCart(); };
      box.append(el("div", { className: "line" },
        el("span", { textContent: `${i.name} × ${i.quantity}` }),
        el("span", {}, money(i.priceCents * i.quantity), " ", rm)));
    }
    if (cart.items.length) box.append(el("p", { className: "price", textContent: `Total ${money(cart.totalCents)}` }));
    $("#checkout").hidden = !cart.items.length;
  }

  $("#checkout").onclick = async () => {
    const btn = $("#checkout");
    btn.disabled = true;
    try {
      notice("");
      const { orderId } = await api("/cart/checkout", { method: "POST" });
      notice("Order submitted - processing…");
      for (let n = 0; n < 20; n++) {            // checkout is async (EventBridge): poll for the order
        await new Promise((r) => setTimeout(r, 1500));
        try { await api(`/orders/${orderId}`); notice("Order confirmed 🎉"); break; }
        catch (e) { if (e.status !== 404) throw e; if (n === 19) notice("Still processing - check Orders shortly."); }
      }
      await Promise.all([loadCart(), loadOrders(), loadProducts($("#q").value.trim())]);
    } catch (e) { notice(e.message); }
    btn.disabled = false;
  };

  async function loadOrders() {
    if (!token) return;
    const { items } = await api("/orders");
    const box = $("#orders");
    box.replaceChildren();
    if (!items.length) box.append(el("p", { className: "muted", textContent: "No orders yet." }));
    for (const o of items) {
      box.append(el("div", { className: "line" },
        el("span", { textContent: new Date(o.created_at.replace(" ", "T") + "Z").toLocaleString() }),
        el("span", { textContent: `${money(o.total_cents)} · ${o.status}` })));
    }
  }

  function renderAuth() {
    const b = $("#auth-btn");
    b.textContent = token ? "Sign out" : "Sign in";
    b.onclick = token ? logout : login;
  }

  $("#search-form").onsubmit = (e) => { e.preventDefault(); loadProducts($("#q").value.trim()).catch((x) => notice(x.message)); };

  renderAuth();
  loadProducts().catch((e) => notice(e.message));
  if (token) Promise.all([loadCart(), loadOrders()]).catch((e) => notice(e.message));
})();
