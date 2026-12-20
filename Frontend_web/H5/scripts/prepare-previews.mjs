import { spawnSync } from "node:child_process";
import { createHash } from "node:crypto";
import { existsSync, lstatSync, mkdirSync, readFileSync, renameSync, rmSync, writeFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const h5 = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const options = ["-v", "error", "-xerror", "-i", "pipe:0", "-map", "0:v:0", "-an",
  "-c:v", "libx264", "-threads", "2", "-preset", "veryfast", "-crf", "23", "-pix_fmt", "yuv420p",
  "-movflags", "frag_keyframe+empty_moov", "-f", "mp4", "pipe:1"];

function convert(input) {
  const run = (cmd, args) => spawnSync(cmd, [...args, ...options], {
    cwd: h5, input, timeout: 120000, maxBuffer: 64 * 1024 * 1024,
  });
  let result = run("ffmpeg", []);
  if (result.status !== 0) {
    result = run("docker", ["compose", "-f", "../../Backend/docker-compose.yml", "exec", "-T", "backend", "ffmpeg"]);
  }
  if (result.status !== 0 || !result.stdout?.length) {
    throw new Error(result.error?.message || result.stderr?.toString().trim() || "转码失败");
  }
  return result.stdout;
}

// Only the two generated clips belong in public. Keep source data and cache metadata outside it.
export function preparePreviews(root = h5, transcode = convert) {
  const dir = join(root, "public/previews");
  const cache = join(root, ".tmp-video");
  mkdirSync(dir, { recursive: true });
  mkdirSync(cache, { recursive: true });
  for (const file of ["in.mp4", "interaction.mp4"]) {
    const source = resolve(root, "../../Backend/data", file);
    const target = join(dir, file);
    const stamp = join(cache, file + ".sha256");
    try {
      if (!lstatSync(source).isFile()) throw new Error("需要普通视频文件");
      const bytes = readFileSync(source);
      const key = createHash("sha256").update(JSON.stringify(options)).update(bytes).digest("hex");
      if (existsSync(stamp) && readFileSync(stamp, "utf8") === key && existsSync(target) && lstatSync(target).size) continue;
      const temp = join(cache, file + "." + process.pid);
      writeFileSync(temp, transcode(bytes));
      renameSync(temp, target);
      writeFileSync(stamp, key);
    } catch (err) {
      rmSync(target, { force: true });
      console.warn("[预览] " + file + " 不可用，请检查素材和 FFmpeg。", err.message);
    }
  }
}

if (resolve(process.argv[1]) === fileURLToPath(import.meta.url)) preparePreviews();
