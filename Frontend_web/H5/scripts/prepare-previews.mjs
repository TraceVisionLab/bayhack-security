// Generates the two approved camera preview clips (door / shelf) from the
// fixed edge samples in Backend/data. Output: public/previews/{door,shelf}.mp4
// (gitignored). Prefers a local ffmpeg; falls back to the backend container's
// ffmpeg over stdin/stdout. A missing source or encoder only disables that
// preview clip (the page shows a placeholder); it never publishes anything
// else from Backend/data.
import { spawn } from "node:child_process";
import { existsSync, mkdirSync, readFileSync, renameSync, statSync, writeFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const h5Root = path.resolve(here, "..");
const repoRoot = path.resolve(h5Root, "..", "..");
const outDir = path.join(h5Root, "public", "previews");
const force = process.argv.includes("--force");
const container = process.env.PREVIEW_FFMPEG_CONTAINER || "bayhack-backend";

const JOBS = [
  { src: path.join(repoRoot, "Backend", "data", "in.mp4"), out: "door.mp4", label: "门口" },
  { src: path.join(repoRoot, "Backend", "data", "interaction.mp4"), out: "shelf.mp4", label: "货架" },
];

const TRANSCODE = ["-an", "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p", "-movflags", "+faststart"];

function run(command, args, input) {
  return new Promise((resolve, reject) => {
    const child = spawn(command, args, { stdio: ["pipe", "pipe", "pipe"] });
    const stdout = [];
    let stderr = "";
    child.stdout.on("data", (chunk) => stdout.push(chunk));
    child.stderr.on("data", (chunk) => { stderr = (stderr + chunk.toString()).slice(-4000); });
    child.on("error", reject);
    child.stdin.on("error", () => {});
    child.on("close", (code) => {
      if (code === 0) resolve(Buffer.concat(stdout));
      else reject(new Error(`${command} exited ${code}: ${stderr.trim().split("\n").pop() ?? ""}`));
    });
    if (input) child.stdin.end(input);
    else child.stdin.end();
  });
}

async function transcodeLocal(src, tmp) {
  await run(process.env.FFMPEG || "ffmpeg", ["-y", "-i", src, ...TRANSCODE, tmp]);
}

async function transcodeDocker(src, tmp) {
  // The container ffmpeg cannot mux mp4 to a pipe, so encode to a temp file
  // inside the container and stream it back with cat.
  const data = readFileSync(src);
  const inner = `/tmp/bayhack-preview-${path.basename(tmp)}`;
  await run("docker", ["exec", "-i", container, "ffmpeg", "-y", "-i", "pipe:0", ...TRANSCODE, inner], data);
  const out = await run("docker", ["exec", container, "cat", inner]);
  await run("docker", ["exec", container, "rm", "-f", inner]).catch(() => {});
  if (out.length === 0) throw new Error("container ffmpeg produced no output");
  writeFileSync(tmp, out);
}

function needsBuild(src, out) {
  if (force || !existsSync(out)) return true;
  const s = statSync(src);
  const o = statSync(out);
  return o.mtimeMs < s.mtimeMs || o.size === 0;
}

mkdirSync(outDir, { recursive: true });
for (const job of JOBS) {
  const out = path.join(outDir, job.out);
  if (!existsSync(job.src)) {
    console.warn(`[prepare-previews] ${job.label}源文件缺失,跳过: ${job.src}`);
    continue;
  }
  if (!needsBuild(job.src, out)) {
    console.log(`[prepare-previews] ${job.label}预览已是最新: ${job.out}`);
    continue;
  }
  const tmp = `${out}.tmp.mp4`;
  try {
    try {
      await transcodeLocal(job.src, tmp);
    } catch {
      await transcodeDocker(job.src, tmp);
    }
    renameSync(tmp, out);
    console.log(`[prepare-previews] ${job.label}预览已生成: ${job.out}`);
  } catch (error) {
    console.warn(`[prepare-previews] ${job.label}预览转码失败(页面将显示占位): ${error.message}`);
  }
}
