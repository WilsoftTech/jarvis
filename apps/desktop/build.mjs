import { build } from "esbuild";
import { copyFileSync, mkdirSync, writeFileSync } from "node:fs";

mkdirSync("dist", { recursive: true });
await build({
  entryPoints: ["src/main.tsx"], bundle: true, minify: true, outfile: "dist/main.js",
  define: { "process.env.NODE_ENV": '"production"' }, target: "es2022"
});
for (const file of ["index.html", "style.css"]) copyFileSync("src/" + file, "dist/" + file);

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
