// PulseBoard Demo App — intentionally contains 3 realistic everyday bugs
// so you can test PromptPrism in 30 seconds with zero setup!

const CATEGORIES = ['Cloud', 'Design', 'Hardware', 'Travel', 'Marketing', 'Ops'];
const STATUSES = ['Paid', 'Pending', 'Review'];

const ALL_ITEMS = Array.from({ length: 5000 }, (_, i) => ({
  id: i + 1,
  title: `${CATEGORIES[i % CATEGORIES.length]} Invoice #${1000 + i} — Sprint ${(i % 24) + 1}`,
  category: CATEGORIES[i % CATEGORIES.length],
  status: STATUSES[i % STATUSES.length],
  amount: Number((((i * 37) % 480) + 19.5).toFixed(2)),
}));

// Intentional Trap #2: Dumps ALL 5,000 DOM rows with `innerHTML +=` inside a loop
// on initial load AND on every single keystroke -> brutal typing & scroll lag!
function renderList(items) {
  const container = document.getElementById('listContainer');
  container.innerHTML = '';
  let sum = 0;

  for (let i = 0; i < items.length; i++) {
    const it = items[i];
    sum += it.amount;
    container.innerHTML +=
      `<div class="row">` +
      `<span>#${it.id}</span>` +
      `<span>${it.title}</span>` +
      `<span>${it.category}</span>` +
      `<span>${it.status}</span>` +
      `<span>$${it.amount.toFixed(2)}</span>` +
      `</div>`;
  }

  document.getElementById('rowCount').textContent = `${items.length} items`;
  document.getElementById('statTotal').textContent = String(ALL_ITEMS.length);
  document.getElementById('statVisible').textContent = String(items.length);
  document.getElementById('statSum').textContent = `$${sum.toLocaleString(undefined, { maximumFractionDigits: 0 })}`;
}

function wireEvents() {
  const searchEl = document.getElementById('searchInput');
  searchEl.addEventListener('input', () => {
    const q = searchEl.value.trim().toLowerCase();
    const filtered = q
      ? ALL_ITEMS.filter(it => it.title.toLowerCase().includes(q) || it.category.toLowerCase().includes(q))
      : ALL_ITEMS;
    renderList(filtered);
  });

  // Intentional Trap #3a: Theme only reads localStorage AFTER DOMContentLoaded (white flash on reload)
  // and only flips a class on <body> that styles.css doesn't even handle yet!
  const saved = localStorage.getItem('theme');
  if (saved === 'dark') document.body.classList.add('dark');

  document.getElementById('themeToggle').addEventListener('click', () => {
    const isDark = document.body.classList.toggle('dark');
    localStorage.setItem('theme', isDark ? 'dark' : 'light');
  });

  // Intentional Trap #3b: Fake broken export button
  document.getElementById('exportBtn').addEventListener('click', () => {
    alert(`TODO: export ${ALL_ITEMS.length} rows to PDF`);
  });
}

document.addEventListener('DOMContentLoaded', () => {
  wireEvents();
  renderList(ALL_ITEMS);
});
