/**
 * Antrean offline (IndexedDB) untuk extension.
 *
 * Kenapa perlu: kalau upload gagal karena jaringan mati / server down,
 * file yang SUDAH kita download akan hilang begitu tab ditutup. Antrean
 * ini menyimpan blob-nya di IndexedDB (bukan di chrome.storage, karena
 * storage punya batas quota ~5 MB dan tidak bisa menyimpan Blob).
 *
 * IndexedDB dipakai karena:
 *   - bisa menyimpan Blob secara structured-clone,
 *   - tidak punya batas quota sekecil chrome.storage,
 *   - tersedia di service worker, popup, dan options page (semua
 *     satu origin extension).
 *
 * Antrean ini juga dipakai sebagai sumber deteksi duplikat: entri yang
 * hash-nya sama tidak akan di-upload dua kali.
 */

const DB_NAME = "arsip-pintar-queue"
const DB_VERSION = 1
const STORE_UPLOADS = "uploads"

let dbPromise = null

/** Buka (atau buat) database antrean. */
function openDb() {
  if (dbPromise) return dbPromise
  dbPromise = new Promise((resolve, reject) => {
    let req
    try {
      req = indexedDB.open(DB_NAME, DB_VERSION)
    } catch (err) {
      reject(err)
      return
    }
    req.onupgradeneeded = () => {
      const db = req.result
      if (!db.objectStoreNames.contains(STORE_UPLOADS)) {
        const store = db.createObjectStore(STORE_UPLOADS, { keyPath: "id" })
        store.createIndex("hash", "hash", { unique: false })
        store.createIndex("createdAt", "createdAt", { unique: false })
      }
    }
    req.onsuccess = () => resolve(req.result)
    req.onerror = () => {
      dbPromise = null
      reject(req.error)
    }
  })
  return dbPromise
}

/**
 * Jalankan satu transaksi baca/tulis. Return Promise dengan hasil yang
 * dikembalikan oleh callback.
 */
async function withStore(mode, fn) {
  const db = await openDb()
  return new Promise((resolve, reject) => {
    let tx
    try {
      tx = db.transaction(STORE_UPLOADS, mode)
    } catch (err) {
      reject(err)
      return
    }
    const store = tx.objectStore(STORE_UPLOADS)
    let req
    try {
      req = fn(store)
    } catch (err) {
      try { tx.abort() } catch (_) {}
      reject(err)
      return
    }
    // req adalah IDBRequest — ambil hasilnya saat request selesai.
    let result
    if (req && typeof req === "object" && "result" in req) {
      req.onsuccess = () => {
        result = req.result
      }
    }
    tx.oncomplete = () => resolve(result)
    tx.onerror = () => reject(tx.error)
    tx.onabort = () => reject(tx.error || new Error("Transaksi antrean dibatalkan"))
  })
}

/**
 * Hitung SHA-256 file dalam bentuk hex.
 * Dipakai sebagai fingerprint untuk deteksi duplikat — dua file dengan
 * isi identik punya hash yang sama meskipun namanya berbeda.
 */
export async function sha256Hex(blob) {
  const buf = await blob.arrayBuffer()
  const digest = await crypto.subtle.digest("SHA-256", buf)
  const bytes = new Uint8Array(digest)
  let out = ""
  for (let i = 0; i < bytes.length; i++) {
    out += bytes[i].toString(16).padStart(2, "0")
  }
  return out
}

/**
 * Masukkan file ke antrean.
 *
 * Kalau file dengan hash yang sama sudah ada di antrean, TIDAK diduplikasi
 * — kembalikan entri yang sudah ada dengan flag ``duplicate: true``.
 */
export async function enqueue({ blob, filename, mimeType, url, hash, source = "auto" }) {
  const h = hash || (await sha256Hex(blob))
  const existing = await findByHash(h)
  if (existing) {
    return { duplicate: true, id: existing.id, hash: h }
  }

  const record = {
    id: `q-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`,
    hash: h,
    blob,
    filename: filename || "dokumen",
    mimeType: mimeType || blob?.type || "application/pdf",
    url: url || "",
    size: blob?.size ?? 0,
    createdAt: Date.now(),
    attempts: 0,
    lastError: null,
    source,
  }
  await withStore("readwrite", (store) => store.put(record))
  return { duplicate: false, id: record.id, hash: h }
}

/** Semua entri antrean, urut lama → baru. */
export async function listQueue() {
  const items = await withStore("readonly", (store) => store.getAll())
  const list = items || []
  list.sort((a, b) => (a.createdAt || 0) - (b.createdAt || 0))
  return list
}

/** Jumlah entri antrean. */
export async function countQueue() {
  return await withStore("readonly", (store) => store.count())
}

/** Ambil satu entri by id. */
export async function getItem(id) {
  return await withStore("readonly", (store) => store.get(id))
}

/** Hapus satu entri by id. */
export async function deleteItem(id) {
  await withStore("readwrite", (store) => store.delete(id))
  return true
}

/** Kosongkan seluruh antrean. */
export async function clearQueue() {
  await withStore("readwrite", (store) => store.clear())
  return true
}

/** Cari entri antrean berdasarkan hash file. */
export async function findByHash(hash) {
  if (!hash) return null
  const db = await openDb()
  return new Promise((resolve, reject) => {
    let tx
    try {
      tx = db.transaction(STORE_UPLOADS, "readonly")
    } catch (err) {
      reject(err)
      return
    }
    const idx = tx.objectStore(STORE_UPLOADS).index("hash")
    const req = idx.get(hash)
    req.onsuccess = () => resolve(req.result || null)
    req.onerror = () => reject(req.error)
  })
}

/**
 * Perbarui sebagian field entri (mis. jumlah percobaan, pesan error).
 */
export async function updateItem(id, patch) {
  const item = await getItem(id)
  if (!item) return null
  const next = { ...item, ...patch }
  await withStore("readwrite", (store) => store.put(next))
  return next
}

/**
 * Buang entrean terlama kalau antrean melebihi batas.
 * Dipanggil setelah enqueue baru supaya queue tidak tumbuh tanpa batas.
 */
export async function pruneQueue(maxItems) {
  const limit = Number(maxItems) || 0
  if (!limit || limit < 1) return 0
  const items = await listQueue()
  if (items.length <= limit) return 0
  const excess = items.slice(0, items.length - limit)
  for (const it of excess) {
    await deleteItem(it.id)
  }
  return excess.length
}
