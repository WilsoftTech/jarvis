import { build } from "esbuild";
import { copyFileSync, mkdirSync, rmSync, writeFileSync } from "node:fs";

// Start clean so stale chunks never ship.
rmSync("dist", { recursive: true, force: true });
mkdirSync("dist", { recursive: true });
// The 3D core is a separate chunk loaded after first paint. Fonts are bundled locally; no CDN.
await build({
  entryPoints: { main: "src/main.tsx", style: "src/style.css" }, bundle: true, minify: true,
  outdir: "dist", format: "esm", splitting: true, chunkNames: "chunks/[name]-[hash]",
  assetNames: "fonts/[name]-[hash]", loader: { ".woff2": "file" }, legalComments: "linked",
  define: { "process.env.NODE_ENV": '"production"' }, target: "es2022", metafile: false
});
copyFileSync("src/index.html", "dist/index.html");
mkdirSync("dist/fonts", { recursive: true });
for (const font of ["space-grotesk", "manrope", "geist-mono", "orbitron"]) {
  copyFileSync(`src/fonts/${font}-OFL.txt`, `dist/fonts/${font}-OFL.txt`);
}

// Single 32-bit Windows tray icon, drawn locally to match the assistant ring.
const n = 32, size = 40 + n * n * 4 + n * 4;
const icon = Buffer.alloc(22 + size);
icon.set([0,0,1,0,1,0,n,n,0,0,1,0,32,0]);
for (const [offset,value] of [[14,size],[18,22],[22,40],[26,n],[30,n*2],[34,0x200001]]) {
  icon.writeUInt32LE(value,offset);
}
for (let y=0; y<n; y++) for (let x=0; x<n; x++) {
  const r=Math.hypot(x-15.5,y-15.5);
  if (r<15.8) icon.set(r<5 || (r>=10 && r<13) ? [255,227,93,255] : [38,24,9,255],62+4*(y*n+x));
}
mkdirSync("src-tauri/icons",{recursive:true});
writeFileSync("src-tauri/icons/icon.ico",icon);
