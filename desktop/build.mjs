// Run with the Tauri CLI. Only the generated dashboard and dependencies are
// shipped. Secrets, app data and the Python interpreter stay out of the repo.
import { execFileSync } from "node:child_process";
import { chdir, platform } from "node:process";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

chdir(resolve(dirname(fileURLToPath(import.meta.url)), ".."));
process.env.VITE_API_URL = ""; // Always use the bundled sidecar, including if a web .env file exists.
const windows = platform === "win32";
const python = windows ? ".venv/Scripts/python.exe" : ".venv/bin/python";
const run = (program, args) => execFileSync(program, args, { stdio: "inherit" });
if (process.env.npm_execpath) {
  run(process.execPath, [process.env.npm_execpath, "--prefix", "react-dashboard", "run", "build"]);
} else {
  execFileSync("npm", ["--prefix", "react-dashboard", "run", "build"], { stdio: "inherit", shell: windows });
}
if (process.argv.includes("--dev")) process.exit(0);

const host = execFileSync("rustc", ["-vV"], { encoding: "utf8" }).match(/^host: (.+)$/m)[1];
run(python, [
  "-m", "PyInstaller", "--onefile", "--noconfirm", "--clean", "--log-level", "WARN",
  "--name", "inbox-backend-" + host,
  "--specpath", "desktop/work", "--workpath", "desktop/work/build",
  "--distpath", "src-tauri/binaries",
  "--paths", resolve("."),
  "--add-data", resolve("react-dashboard/dist") + ":dist",
  "--add-data", resolve("data/schema.sql") + ":data",
  "--collect-data", "googleapiclient",
  "--copy-metadata", "keyring",
  "--collect-submodules", "keyring.backends",
  "--copy-metadata", "langchain-core",
  "--copy-metadata", "langgraph",
  "desktop/backend.py",
]);
