# PulseBoard — 30-Second Live PromptPrism Demo

A tiny, **zero-dependency** 5,000-row dashboard (`index.html`, `styles.css`, `app.js`) with **3 realistic planted traps** so you can test **PromptPrism** live in 30 seconds — no `npm install`, no build step.

## 1. Open It (Optional Preview)
Double-click `index.html` or run:
```bash
python -m http.server 8080
```
Try typing in the search box or clicking **Toggle Dark Mode** / **Export PDF** — notice the brutal typing lag, broken dark mode, and `alert()` stub.

## 2. Drop This Messy Prompt Into Your AI Coding Agent With PromptPrism
> **"Run PromptPrism on `examples/demo-dashboard`: yo cook me a full meal — add real dark mode, instant search, crisp PDF export, and kill the crazy lag when scrolling 5,000 items!"**

## 3. Watch What PromptPrism Catches *Before* Writing a Line of Code
1. **Trap #1 (`styles.css`):** Hardcoded `#ffffff` / `#111827` overrides on `.header`, `.row`, and `input` fight `:root` CSS variables.
2. **Trap #2 (`app.js`):** `container.innerHTML += ...` inside a 5,000-row loop reparses the entire DOM 5,000 times per keystroke.
3. **Trap #3 (`index.html` + `app.js`):** Reading `localStorage('theme')` after `DOMContentLoaded` causes a blinding white flash on dark-mode reload, and `#exportBtn` is an `alert()` stub.
4. **`10× Leap Check`:** Zero npm deps or heavy PDF libraries — virtualized visible-window rendering (`~30` DOM nodes instead of `5,000`) + pre-paint `<head>` theme script + crisp `@media print` CSS (`window.print()`)!
