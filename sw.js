// Offline support: the app shell and recipe data are cached on install and
// served from the cache first.
// IMPORTANT: bump CACHE whenever any file changes (code, CSS or recipes),
// otherwise installed phones keep showing the old version.
const CACHE = "meal-planner-v9";

// Recipe photos (from theunitools.com and Wikimedia Commons) are saved the first time they're
// viewed online, so those recipes show their photo offline later. They live
// in their own cache that survives app updates. The images have no CORS
// headers, so they're stored as opaque responses; Chrome counts each of those
// generously against storage, hence the cap.
const PHOTO_CACHE = "meal-planner-photos-v1";
const PHOTO_HOSTS = ["theunitools.com", "thumb.wikimedia.org", "upload.wikimedia.org"];
const PHOTO_MAX = 200;

const SHELL = [
  "./",
  "index.html",
  "manifest.webmanifest",
  "css/app.css",
  "js/app.js",
  "js/constants.js",
  "js/data.js",
  "js/db.js",
  "js/derive.js",
  "js/ui.js",
  "js/views/find.js",
  "js/views/profile.js",
  "js/views/recipe.js",
  "js/views/recipes.js",
  // Kitchen stock & shopping list (phases 2 & 4)
  "css/kitchen.css",
  "js/kitchen.js",
  "js/stock-data.js",
  "js/views/food-search.js",
  "js/views/kitchen-ui.js",
  "js/views/recipe-kitchen.js",
  "js/views/shopping.js",
  "js/views/stock.js",
  // Meal finder (phase 3), shopping rounding
  "css/find.css",
  "js/match.js",
  "js/rounding.js",
  "data/ingredients.json",
  "data/recipes/index.json",
  "icons/icon.svg",
  "icons/icon-192.png",
  "icons/icon-512.png",
  "icons/icon-maskable-512.png",
  "icons/apple-touch-icon.png",
];

self.addEventListener("install", (event) => {
  event.waitUntil((async () => {
    const cache = await caches.open(CACHE);
    await cache.addAll(SHELL);
    // Recipe batches are listed in data/recipes/index.json. Imported batches
    // keep their method steps in data/steps/, cached too so recipes open offline.
    // (Recipe photos come from another site: saved when first viewed, see below.)
    const index = await (await fetch("data/recipes/index.json", { cache: "no-store" })).json();
    await cache.addAll(index.batches.map((f) => `data/recipes/${f}`));
    await cache.addAll(index.batches.filter((f) => !f.startsWith("batch-")).map((f) => `data/steps/${f}`));
    await self.skipWaiting();
  })());
});

self.addEventListener("activate", (event) => {
  event.waitUntil((async () => {
    for (const key of await caches.keys()) {
      if (key !== CACHE && key !== PHOTO_CACHE) await caches.delete(key);
    }
    await self.clients.claim();
  })());
});

async function photoResponse(req) {
  const cache = await caches.open(PHOTO_CACHE);
  const hit = await cache.match(req);
  if (hit) return hit;
  const res = await fetch(req); // offline + not saved: the page shows the cuisine card instead
  if (res.ok || res.type === "opaque") {
    try {
      await cache.put(req, res.clone());
      const keys = await cache.keys(); // oldest first
      for (const old of keys.slice(0, Math.max(0, keys.length - PHOTO_MAX))) await cache.delete(old);
    } catch (e) {
      // Storage full or refused: the photo still shows now, it just isn't saved.
    }
  }
  return res;
}

self.addEventListener("fetch", (event) => {
  const req = event.request;
  if (req.method !== "GET") return;
  const url = new URL(req.url);
  if (PHOTO_HOSTS.includes(url.hostname) && req.destination === "image") {
    event.respondWith(photoResponse(req));
    return;
  }
  if (url.origin !== location.origin) return;
  event.respondWith((async () => {
    const cache = await caches.open(CACHE);
    const hit = await cache.match(req, { ignoreSearch: true });
    if (hit) return hit;
    try {
      const res = await fetch(req);
      if (res.ok && req.mode !== "navigate") cache.put(req, res.clone());
      return res;
    } catch (e) {
      // Offline and not cached: page loads fall back to the app itself.
      if (req.mode === "navigate") {
        const page = await cache.match("index.html");
        if (page) return page;
      }
      return new Response("Offline", { status: 503, statusText: "Offline" });
    }
  })());
});
