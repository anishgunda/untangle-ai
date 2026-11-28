import { apps, localFixture } from "./config.js";

const fixture = "http://127.0.0.1:4173";

export function providerUrl(value: string): URL | null {
  let url: URL;
  try {
    url = new URL(value);
  } catch {
    return null;
  }
  if (url.username || url.password || url.search || url.hash || apps.includes(url.origin)) return null;
  if (url.protocol === "https:" && (!/^(?:[a-z0-9-]+\.)+[a-z]{2,63}$/i.test(url.hostname) ||
      /\.(localhost|local|internal|lan|home|test)$/i.test(url.hostname) || url.port)) return null;
  return url.protocol === "https:" || (localFixture && url.origin === fixture) ? url : null;
}

export function hostPattern(url: URL) {
  return url.protocol + "//" + url.hostname + "/*";
}
