#!/usr/bin/env node
/**
 * Bundle plugins/prism-telemetry-ui/ui_src/app.js (+ @modelcontextprotocol/ext-apps)
 * into a single CSP-clean HTML document at plugins/prism-telemetry-ui/ui/dashboard.html.
 *
 * Usage (from a directory where @modelcontextprotocol/ext-apps and esbuild are installed):
 *   NODE_PATH=/path/to/node_modules node plugins/prism-telemetry-ui/ui_src/build.mjs
 */

import fs from 'node:fs';
import path from 'node:path';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const pluginRoot = path.resolve(__dirname, '..');
const templatePath = path.join(__dirname, 'template.html');
const entryPath = path.join(__dirname, 'app.js');
const outPath = path.join(pluginRoot, 'ui', 'dashboard.html');

const searchPaths = [__dirname];
if (process.env.NODE_PATH) {
  for (const p of process.env.NODE_PATH.split(path.delimiter)) {
    if (p) searchPaths.push(p);
  }
}

const require = createRequire(import.meta.url);
const esbuildPath = require.resolve('esbuild', { paths: searchPaths });
const esbuild = require(esbuildPath);

const result = await esbuild.build({
  entryPoints: [entryPath],
  bundle: true,
  minify: true,
  format: 'esm',
  target: ['es2020'],
  write: false,
  nodePaths: searchPaths,
  logLevel: 'silent',
});

const bundledJs = result.outputFiles[0].text;
const template = fs.readFileSync(templatePath, 'utf8');
const marker = '/* __PRISM_APP_BUNDLE__ */';
if (!template.includes(marker)) {
  throw new Error(`Missing marker ${marker} in ${templatePath}`);
}

// Escape </script> if present inside minified strings so inline script never terminates early.
// Use a function replacer so `$` sequences (e.g. $` / $& inside bundled regexes) are never expanded.
const safeJs = bundledJs.replace(/<\/script>/gi, '<\\/script>');
const html = template.replace(marker, () => safeJs);

fs.mkdirSync(path.dirname(outPath), { recursive: true });
fs.writeFileSync(outPath, html, 'utf8');
console.log(`Built ${outPath} (${Buffer.byteLength(html, 'utf8')} bytes)`);
