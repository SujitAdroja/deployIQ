// Trailhead Supply front end. Plain JavaScript, no build step.
const cfg = window.SHOP_CONFIG || {};
const API = cfg.apiBase || 'http://127.0.0.1:9102';
let products = [];
let cart = [];

async function loadProducts() {
  const res = await fetch(API + '/products');
  products = (await res.json()).products;
  const list = document.getElementById('products');
  list.innerHTML = '';
  for (const p of products) {
    const li = document.createElement('li');
    li.innerHTML = '<span>' + p.name + ' <span class="muted">$' + p.price.toFixed(2) + '</span></span>';
    const btn = document.createElement('button');
    btn.textContent = 'Add';
    btn.dataset.product = p.id;
    btn.addEventListener('click', () => addToCart(p.id));
    li.appendChild(btn);
    list.appendChild(li);
  }
}

function addToCart(id) {
  const line = cart.find((l) => l.product_id === id);
  if (line) line.qty += 1;
  else cart.push({ product_id: id, qty: 1 });
  renderCart();
}

function renderCart() {
  const list = document.getElementById('cart');
  list.innerHTML = '';
  for (const line of cart) {
    const p = products.find((x) => x.id === line.product_id);
    const li = document.createElement('li');
    li.textContent = p.name + ' x ' + line.qty;
    list.appendChild(li);
  }
}

function renderOrder(order) {
  document.getElementById('order-id').textContent = order.order_id;
  document.getElementById('order-lines').textContent = order.line_count + ' line(s)';
  document.getElementById('order-total').textContent = '$' + order.total.toFixed(2);
  document.getElementById('order').hidden = false;
  document.getElementById('status').textContent = '';
}

async function checkout() {
  document.getElementById('status').textContent = 'Placing order...';
  const res = await fetch(API + '/checkout', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ items: cart }),
  });
  if (!res.ok) {
    document.getElementById('status').textContent = 'Checkout failed (' + res.status + ')';
    return;
  }
  const order = await res.json();
  renderOrder(order);
  cart = [];
  renderCart();
}

document.getElementById('checkout').addEventListener('click', () => { checkout(); });
document.getElementById('release').textContent = cfg.release ? 'release ' + cfg.release.slice(0, 7) : '';
loadProducts();
