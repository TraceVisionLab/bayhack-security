// The station twin is a static, no-build page kept in <repo>/3D_generation.
// This plugin puts it on the H5's own origin at /twin3d/ so that the device page's
// 视频查看 card can embed it (same-origin iframe + postMessage) and it reaches the
// backend through the same /api proxy as the rest of the app:
//   dev    files are read straight from 3D_generation on every request
//   build  the same files are copied into <outDir>/twin3d
// Plain JS on purpose: the project has no Node typings (see twin3d.plugin.d.ts).
import fs from "node:fs";
import path from "node:path";

const DIR = "twin3d";
const SOURCE = "../../3D_generation"; // relative to the Vite root (Frontend_web/H5)

// What the page is made of. Everything else in that directory (serve.py, tools/,
// README.md, dotfiles) stays private.
const PAGE_FILE = /^[\w-]+\.(html|js)$/;
const ASSET_DIRS = ["media", "vendor"];
// Written by tools/edge_replay.py, not committed. The page asks for it on every load.
const SEED = "replay-seed.json";
const EMPTY_SEED = '{"runs": []}\n';

const TYPES = {
  ".html": "text/html; charset=utf-8",
  ".js": "text/javascript; charset=utf-8",
  ".json": "application/json; charset=utf-8",
  ".css": "text/css; charset=utf-8",
  ".mp4": "video/mp4",
  ".jpg": "image/jpeg",
  ".jpeg": "image/jpeg",
  ".png": "image/png",
  ".webp": "image/webp",
  ".svg": "image/svg+xml",
  ".glb": "model/gltf-binary",
  ".wasm": "application/wasm",
};

/** `rel` is a forward-slash path relative to the twin directory. */
function isPublished(rel) {
  const parts = rel.split("/");
  // No empty, hidden or parent segments: this is also what keeps requests inside the directory.
  if (parts.some((part) => part === "" || part.startsWith(".") || part.includes("\\"))) return false;
  return parts.length === 1 ? PAGE_FILE.test(rel) || rel === SEED : ASSET_DIRS.includes(parts[0]);
}

function end(res, status, body = "", type = "text/plain; charset=utf-8") {
  res.statusCode = status;
  res.setHeader("Content-Type", type);
  res.setHeader("Cache-Control", "no-cache");
  res.end(body);
}

/** Streams one file, honouring Range (the page seeks inside its recordings). False when there is no such file. */
function sendFile(req, res, file) {
  let stat;
  try { stat = fs.statSync(file); } catch { return false; }
  if (!stat.isFile()) return false;

  const size = stat.size;
  const modified = stat.mtime.toUTCString();
  res.setHeader("Content-Type", TYPES[path.extname(file).toLowerCase()] ?? "application/octet-stream");
  res.setHeader("Accept-Ranges", "bytes");
  res.setHeader("Cache-Control", "no-cache");
  res.setHeader("Last-Modified", modified);

  const range = /^bytes=(\d*)-(\d*)$/.exec(req.headers.range ?? "");
  if (!range && req.headers["if-modified-since"] === modified) {
    res.statusCode = 304;
    res.end();
    return true;
  }

  let start = 0;
  let last = size - 1;
  if (range && (range[1] || range[2])) {
    if (range[1]) {
      start = Number(range[1]);
      if (range[2]) last = Math.min(Number(range[2]), size - 1);
    } else {
      start = Math.max(0, size - Number(range[2])); // "bytes=-500": the final 500 bytes
    }
    if (start > last) {
      res.statusCode = 416;
      res.setHeader("Content-Range", `bytes */${size}`);
      res.end();
      return true;
    }
    res.statusCode = 206;
    res.setHeader("Content-Range", `bytes ${start}-${last}/${size}`);
  }
  res.setHeader("Content-Length", last - start + 1);
  if (req.method === "HEAD" || size === 0) {
    res.end();
    return true;
  }
  fs.createReadStream(file, { start, end: last }).on("error", () => res.destroy()).pipe(res);
  return true;
}

function copyPublished(from, to, rel = "") {
  for (const entry of fs.readdirSync(from, { withFileTypes: true })) {
    const childRel = rel ? `${rel}/${entry.name}` : entry.name;
    const source = path.join(from, entry.name);
    const target = path.join(to, entry.name);
    if (entry.isDirectory()) {
      if (rel ? !entry.name.startsWith(".") : ASSET_DIRS.includes(entry.name)) copyPublished(source, target, childRel);
    } else if (entry.isFile() && isPublished(childRel)) {
      fs.mkdirSync(to, { recursive: true });
      fs.copyFileSync(source, target);
    }
  }
}

export default function twin3d() {
  let source = "";
  let outDir = "";
  let mount = `/${DIR}`;
  let building = false;
  let logger = console;

  return {
    name: "station-twin-3d",

    configResolved(config) {
      source = path.resolve(config.root, SOURCE);
      outDir = path.resolve(config.root, config.build.outDir);
      if (config.base.startsWith("/")) mount = `${config.base.replace(/\/$/, "")}/${DIR}`;
      building = config.command === "build";
      logger = config.logger;
    },

    configureServer(server) {
      // Registered before Vite's own middleware: these files must reach the browser
      // untouched (the page brings its own import map and its own copy of three.js).
      server.middlewares.use((req, res, next) => {
        const url = req.url ?? "";
        const cut = url.indexOf("?");
        const pathname = cut < 0 ? url : url.slice(0, cut);
        if (pathname !== mount && !pathname.startsWith(`${mount}/`)) return next();
        if (req.method !== "GET" && req.method !== "HEAD") {
          res.setHeader("Allow", "GET, HEAD");
          return end(res, 405);
        }
        if (pathname === mount) {
          res.setHeader("Location", `${mount}/${cut < 0 ? "" : url.slice(cut)}`);
          return end(res, 302);
        }

        let rel;
        try { rel = decodeURIComponent(pathname.slice(mount.length + 1)); } catch { return end(res, 400); }
        if (rel === "") rel = "index.html";
        // Answered here, never handed on: the SPA fallback would put the H5 itself inside the frame.
        if (!isPublished(rel)) return end(res, 404, "Not found");
        if (sendFile(req, res, path.join(source, ...rel.split("/")))) return;
        if (rel === SEED) return end(res, 200, req.method === "HEAD" ? "" : EMPTY_SEED, TYPES[".json"]);
        return end(res, 404, "Not found");
      });
    },

    writeBundle() {
      if (!building) return;
      if (!fs.existsSync(path.join(source, "index.html"))) {
        logger.warn(`[station-twin-3d] ${source} has no index.html: the build will have nothing to show at /twin`);
        return;
      }
      const target = path.join(outDir, DIR);
      fs.rmSync(target, { recursive: true, force: true });
      copyPublished(source, target);
      const seed = path.join(target, SEED);
      if (!fs.existsSync(seed)) fs.writeFileSync(seed, EMPTY_SEED);
    },
  };
}
