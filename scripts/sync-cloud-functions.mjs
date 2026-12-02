#!/usr/bin/env node
/**
 * 把 backend/app 同步到 cloud-functions/app，供 EdgeOne Python Functions 打包。
 * 本地 Docker / uvicorn仍以 backend/app 为准。
 */
import { cpSync, mkdirSync, rmSync, existsSync, writeFileSync } from "node:fs";
import { basename, dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const src = join(root, "backend", "app");
const dest = join(root, "cloud-functions", "app");

if (!existsSync(src)) {
  console.error("missing backend/app");
  process.exit(1);
}

rmSync(dest, { recursive: true, force: true });
mkdirSync(dirname(dest), { recursive: true });
cpSync(src, dest, {
  recursive: true,
  filter: (path) => {
    const name = basename(path);
    if (name === "__pycache__" || name.endsWith(".pyc")) return false;
    // 本地 uvicorn + SPA 入口不进函数包
    if (name === "main.py") return false;
    return true;
  },
});

writeFileSync(
  join(root, "cloud-functions", "requirements.txt"),
  ["fastapi>=0.115", "httpx>=0.27", "pypinyin>=0.53", ""].join("\n"),
  "utf8",
);

console.log("synced backend/app -> cloud-functions/app");
