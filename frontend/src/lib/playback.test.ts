import { describe, expect, it } from "vitest";
import { missedStart, playerSrc } from "./playback";

describe("playerSrc", () => {
  it("starts the YouTube embed at the cited second", () => {
    expect(
      playerSrc({ kind: "youtube", url: "https://www.youtube-nocookie.com/embed/dQw4w9WgXcQ" }, 83.9),
    ).toBe("https://www.youtube-nocookie.com/embed/dQw4w9WgXcQ?start=83&autoplay=1&rel=0");
  });

  it("adds a media fragment after an audio link's own query", () => {
    expect(playerSrc({ kind: "audio", url: "https://example.com/a.mp3?token=x" }, 42)).toBe(
      "https://example.com/a.mp3?token=x#t=42",
    );
  });

  it("never asks for a negative start", () => {
    expect(playerSrc({ kind: "audio", url: "https://example.com/a.mp3" }, -3)).toBe(
      "https://example.com/a.mp3#t=0",
    );
  });
});

describe("missedStart", () => {
  it("is true only when playback stayed well before the cited moment", () => {
    expect(missedStart(0, 120)).toBe(true);
    expect(missedStart(119.5, 120.4)).toBe(false);
    expect(missedStart(0, 1)).toBe(false);
  });
});
