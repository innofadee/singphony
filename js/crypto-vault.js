/**
 * Client-side AES-256-GCM + PBKDF2-SHA256 decryptor for Singphony's encrypted library-enc/.
 *
 * Binary format for every .enc file:
 *   [12-byte random IV][AES-256-GCM ciphertext + 16-byte auth tag]
 */

const STORAGE_KEY_PWD = 'singphony_vault_password';
const IV_LENGTH = 12;

function base64ToBytes(b64) {
  const bin = atob(b64);
  const bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i += 1) {
    bytes[i] = bin.charCodeAt(i);
  }
  return bytes;
}

export class CryptoVault {
  constructor() {
    this.meta = null;
    this.key = null;
    this.decoder = new TextDecoder('utf-8');
    this.encoder = new TextEncoder();
  }

  isUnlocked() {
    return Boolean(this.key && this.meta);
  }

  getSavedPassword() {
    try {
      return localStorage.getItem(STORAGE_KEY_PWD) || '';
    } catch {
      return '';
    }
  }

  savePassword(password) {
    try {
      if (password) {
        localStorage.setItem(STORAGE_KEY_PWD, password);
      } else {
        localStorage.removeItem(STORAGE_KEY_PWD);
      }
    } catch {
      // Ignore storage errors (e.g. private browsing restrictions)
    }
  }

  clearPassword() {
    this.savePassword('');
    this.key = null;
  }

  async loadMeta() {
    const res = await fetch(`./library-enc/vault.json?t=${Date.now()}`);
    if (!res.ok) {
      throw new Error(`無法讀取加密曲庫資訊（HTTP ${res.status}）`);
    }
    const meta = await res.json();
    if (!meta || !meta.salt || !meta.iterations || !meta.index) {
      throw new Error('加密曲庫格式不正確（vault.json）');
    }
    this.meta = meta;
    return meta;
  }

  async deriveKey(password, meta) {
    if (!globalThis.crypto || !globalThis.crypto.subtle) {
      throw new Error('目前瀏覽器不支援 Web Crypto API（請使用 HTTPS 或 localhost）');
    }
    const saltBytes = base64ToBytes(meta.salt);
    const keyMaterial = await crypto.subtle.importKey(
      'raw',
      this.encoder.encode(password),
      { name: 'PBKDF2' },
      false,
      ['deriveKey']
    );
    return crypto.subtle.deriveKey(
      {
        name: 'PBKDF2',
        salt: saltBytes,
        iterations: Number(meta.iterations),
        hash: 'SHA-256',
      },
      keyMaterial,
      { name: 'AES-GCM', length: 256 },
      false,
      ['decrypt']
    );
  }

  async decryptArrayBuffer(buf, key = this.key) {
    if (!key) throw new Error('曲庫尚未解鎖');
    const bytes = new Uint8Array(buf);
    if (bytes.length <= IV_LENGTH + 16) {
      throw new Error('加密檔案損毀或內容過短');
    }
    const iv = bytes.subarray(0, IV_LENGTH);
    const ciphertext = bytes.subarray(IV_LENGTH);
    const plainBuf = await crypto.subtle.decrypt(
      { name: 'AES-GCM', iv },
      key,
      ciphertext
    );
    return this.decoder.decode(plainBuf);
  }

  /**
   * Attempt to unlock the vault with the given password by decrypting index.enc.
   * Returns the decrypted songs array on success; throws on wrong password or network error.
   */
  async unlock(password, remember = true) {
    if (!password) {
      throw new Error('請輸入密碼');
    }
    if (!this.meta) {
      await this.loadMeta();
    }
    const candidateKey = await this.deriveKey(password, this.meta);
    const res = await fetch(`./${this.meta.index}?t=${Date.now()}`);
    if (!res.ok) {
      throw new Error(`無法讀取加密索引（HTTP ${res.status}）`);
    }
    const buf = await res.arrayBuffer();
    let indexText = '';
    try {
      indexText = await this.decryptArrayBuffer(buf, candidateKey);
    } catch {
      throw new Error('密碼錯誤，請再試一次。');
    }
    const data = JSON.parse(indexText);
    const songs = Array.isArray(data.songs) ? data.songs : [];
    this.key = candidateKey;
    if (remember) {
      this.savePassword(password);
    } else {
      this.savePassword('');
    }
    return songs;
  }

  async fetchAndDecryptText(relPath) {
    if (!this.key) throw new Error('曲庫尚未解鎖');
    const res = await fetch(`./${relPath}?t=${Date.now()}`);
    if (!res.ok) {
      throw new Error(`讀取歌曲失敗（HTTP ${res.status}）`);
    }
    const buf = await res.arrayBuffer();
    return this.decryptArrayBuffer(buf, this.key);
  }
}
