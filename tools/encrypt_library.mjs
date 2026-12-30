#!/usr/bin/env node
/**
 * Encrypt Singphony's plaintext library/ into library-enc/ using AES-256-GCM + PBKDF2-SHA256.
 *
 * Binary format for every .enc file:
 *   [12-byte random IV][AES-256-GCM ciphertext][16-byte GCM auth tag]
 *
 * Password lookup order:
 *   1. SINGPHONY_PASSWORD environment variable
 *   2. .env file in repository root (SINGPHONY_PASSWORD=...)
 *   3. Interactive terminal prompt (hidden input when TTY)
 *
 * Usage:
 *   node tools/encrypt_library.mjs
 *   node tools/encrypt_library.mjs --src library --out library-enc
 */

import crypto from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';
import readline from 'node:readline';
import { fileURLToPath } from 'node:url';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const ROOT_DIR = path.resolve(__dirname, '..');

const PBKDF2_ITERATIONS = 210_000;
const KEY_LENGTH = 32; // AES-256
const SALT_LENGTH = 16;
const IV_LENGTH = 12;

function parseArgs(argv) {
  const args = { src: 'library', out: 'library-enc', reuseSalt: false, saveEnv: true };
  for (let i = 0; i < argv.length; i += 1) {
    const tok = argv[i];
    if (tok === '--src' && argv[i + 1]) {
      args.src = argv[i + 1];
      i += 1;
    } else if (tok === '--out' && argv[i + 1]) {
      args.out = argv[i + 1];
      i += 1;
    } else if (tok === '--reuse-salt') {
      args.reuseSalt = true;
    } else if (tok === '--no-save-env') {
      args.saveEnv = false;
    } else if (tok === '-h' || tok === '--help') {
      console.log('Usage: node tools/encrypt_library.mjs [--src library] [--out library-enc] [--reuse-salt] [--no-save-env]');
      process.exit(0);
    }
  }
  return args;
}

function readDotEnvPassword(envPath) {
  if (!fs.existsSync(envPath)) return '';
  const lines = fs.readFileSync(envPath, 'utf8').split(/\r?\n/);
  for (const raw of lines) {
    const line = raw.trim();
    if (!line || line.startsWith('#')) continue;
    const eq = line.indexOf('=');
    if (eq === -1) continue;
    const key = line.slice(0, eq).trim();
    if (key !== 'SINGPHONY_PASSWORD') continue;
    let val = line.slice(eq + 1).trim();
    if (val.startsWith('"') && val.endsWith('"') && val.length >= 2) {
      val = val.slice(1, -1).replace(/\\(["\\])/g, '$1');
    } else if (val.startsWith("'") && val.endsWith("'") && val.length >= 2) {
      val = val.slice(1, -1);
    }
    return val;
  }
  return '';
}

function formatDotEnvValue(val) {
  if (/^[A-Za-z0-9_@./+-]+$/.test(val)) return val;
  return `"${val.replace(/\\/g, '\\\\').replace(/"/g, '\\"')}"`;
}

function saveDotEnvPassword(envPath, password) {
  const entry = `SINGPHONY_PASSWORD=${formatDotEnvValue(password)}`;
  let lines = [];
  if (fs.existsSync(envPath)) {
    lines = fs.readFileSync(envPath, 'utf8').split(/\r?\n/);
    while (lines.length > 0 && lines[lines.length - 1] === '') {
      lines.pop();
    }
    const idx = lines.findIndex((raw) => {
      const trimmed = raw.trim();
      return trimmed && !trimmed.startsWith('#') && trimmed.split('=')[0].trim() === 'SINGPHONY_PASSWORD';
    });
    if (idx !== -1) {
      lines[idx] = entry;
    } else {
      lines.push(entry);
    }
  } else {
    lines.push(entry);
  }
  fs.writeFileSync(envPath, `${lines.join('\n')}\n`, { encoding: 'utf8', mode: 0o600 });
}

function promptPasswordHidden(promptText) {
  return new Promise((resolve, reject) => {
    if (!process.stdin.isTTY) {
      reject(
        new Error(
          '未提供密碼：請設定環境變數 SINGPHONY_PASSWORD、在 .env 加入 SINGPHONY_PASSWORD=...，或於互動終端機執行。'
        )
      );
      return;
    }
    const rl = readline.createInterface({
      input: process.stdin,
      output: process.stdout,
      terminal: true,
    });
    const origWrite = rl._writeToOutput;
    let muted = false;
    rl._writeToOutput = function writeHidden(str) {
      if (!muted) origWrite.call(rl, str);
    };
    rl.question(promptText, (answer) => {
      muted = false;
      process.stdout.write('\n');
      rl.close();
      resolve(answer);
    });
    muted = true;
  });
}

async function resolvePassword({ saveEnv = true } = {}) {
  const fromEnv = process.env.SINGPHONY_PASSWORD;
  if (fromEnv) return fromEnv;
  const envPath = path.join(ROOT_DIR, '.env');
  const fromDotEnv = readDotEnvPassword(envPath);
  if (fromDotEnv) return fromDotEnv;
  const pwd = await promptPasswordHidden('首次加密曲庫，請設定加密密碼：');
  if (!pwd) {
    throw new Error('密碼不能為空。');
  }
  if (process.stdin.isTTY) {
    const confirm = await promptPasswordHidden('請再輸入一次密碼確認：');
    if (confirm !== pwd) {
      throw new Error('兩次輸入的密碼不一致。');
    }
    if (saveEnv) {
      saveDotEnvPassword(envPath, pwd);
      console.log('已將 SINGPHONY_PASSWORD 儲存至 .env（日後將自動讀取）。');
    }
  }
  return pwd;
}

function deriveKey(password, salt, iterations) {
  return crypto.pbkdf2Sync(Buffer.from(password, 'utf8'), salt, iterations, KEY_LENGTH, 'sha256');
}

function encryptBytes(plainBuffer, key) {
  const iv = crypto.randomBytes(IV_LENGTH);
  const cipher = crypto.createCipheriv('aes-256-gcm', key, iv);
  const encrypted = Buffer.concat([cipher.update(plainBuffer), cipher.final()]);
  const authTag = cipher.getAuthTag();
  return Buffer.concat([iv, encrypted, authTag]);
}

function readExistingSalt(vaultPath) {
  if (!fs.existsSync(vaultPath)) return null;
  try {
    const data = JSON.parse(fs.readFileSync(vaultPath, 'utf8'));
    if (typeof data.salt === 'string' && data.salt.length > 0) {
      const buf = Buffer.from(data.salt, 'base64');
      if (buf.length === SALT_LENGTH) return buf;
    }
  } catch {
    // Ignore malformed vault.json
  }
  return null;
}

async function main() {
  const args = parseArgs(process.argv.slice(2));
  const srcDir = path.resolve(ROOT_DIR, args.src);
  const outDir = path.resolve(ROOT_DIR, args.out);
  const indexPath = path.join(srcDir, 'index.json');
  const outDirRel = path.relative(ROOT_DIR, outDir).split(path.sep).join('/') || args.out;

  if (!fs.existsSync(indexPath)) {
    throw new Error(`找不到曲庫索引檔：${indexPath}`);
  }

  const password = await resolvePassword({ saveEnv: args.saveEnv });
  const rawIndex = JSON.parse(fs.readFileSync(indexPath, 'utf8'));
  const songs = Array.isArray(rawIndex.songs) ? rawIndex.songs : [];

  fs.mkdirSync(outDir, { recursive: true });
  const vaultPath = path.join(outDir, 'vault.json');
  const salt = (args.reuseSalt && readExistingSalt(vaultPath)) || crypto.randomBytes(SALT_LENGTH);
  const key = deriveKey(password, salt, PBKDF2_ITERATIONS);

  const encSongs = [];
  const expectedFiles = new Set(['index.enc', 'vault.json']);

  for (const song of songs) {
    if (!song || typeof song !== 'object') continue;
    const origRel = song.file;
    if (!origRel || typeof origRel !== 'string') continue;

    const srcFile = path.resolve(ROOT_DIR, origRel);
    if (!fs.existsSync(srcFile)) {
      console.warn(`警告：略過不存在的樂譜檔 ${origRel}`);
      continue;
    }

    const baseName = `${song.id || path.basename(origRel, path.extname(origRel))}.enc`;
    const encFile = path.join(outDir, baseName);
    const plainBuf = fs.readFileSync(srcFile);
    const cipherBuf = encryptBytes(plainBuf, key);
    fs.writeFileSync(encFile, cipherBuf);
    expectedFiles.add(baseName);

    encSongs.push({
      ...song,
      file: `${outDirRel}/${baseName}`,
    });
  }

  const encIndexPlain = Buffer.from(JSON.stringify({ songs: encSongs }), 'utf8');
  fs.writeFileSync(path.join(outDir, 'index.enc'), encryptBytes(encIndexPlain, key));

  const vaultMeta = {
    v: 1,
    alg: 'AES-256-GCM',
    kdf: 'PBKDF2-SHA256',
    iterations: PBKDF2_ITERATIONS,
    salt: salt.toString('base64'),
    index: `${outDirRel}/index.enc`,
    updatedAt: new Date().toISOString(),
  };
  fs.writeFileSync(vaultPath, JSON.stringify(vaultMeta, null, 2) + '\n', 'utf8');

  // Remove stale encrypted files that are no longer in index.json
  for (const entry of fs.readdirSync(outDir)) {
    if (entry.endsWith('.enc') && !expectedFiles.has(entry)) {
      fs.unlinkSync(path.join(outDir, entry));
    }
  }

  console.log(`已完成加密：共 ${encSongs.length} 首曲目 -> ${outDirRel}/`);
}

main().catch((err) => {
  console.error(err.message || String(err));
  process.exit(1);
});
