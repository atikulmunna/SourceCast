import { Playback } from "./types";

/** The iframe or audio `src` that starts at the cited moment. */
export function playerSrc(playback: Playback, startSec: number) {
  const start = Math.max(0, Math.floor(startSec));
  if (playback.kind === "youtube") {
    const params = new URLSearchParams({ start: String(start), autoplay: "1", rel: "0" });
    return `${playback.url}?${params}`;
  }
  return `${playback.url}#t=${start}`;
}

/**
 * True when playback is still well before the cited moment. A media server
 * without range requests cannot seek, so the browser stays at the beginning.
 */
export function missedStart(currentSec: number, startSec: number) {
  return currentSec + 2 < Math.floor(startSec);
}
