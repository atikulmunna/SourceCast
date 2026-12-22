import { beforeEach, describe, expect, it } from "vitest";
import { usePlayerStore } from "./playerStore";

const first = Symbol("first");
const second = Symbol("second");

describe("playerStore", () => {
  beforeEach(() => usePlayerStore.setState({ activeId: null }));

  it("keeps one player open at a time", () => {
    usePlayerStore.getState().toggle(first);
    usePlayerStore.getState().toggle(second);
    expect(usePlayerStore.getState().activeId).toBe(second);
  });

  it("closes the open player when toggled again", () => {
    usePlayerStore.getState().toggle(first);
    usePlayerStore.getState().toggle(first);
    expect(usePlayerStore.getState().activeId).toBeNull();
  });

  it("does not close another citation's player", () => {
    usePlayerStore.getState().toggle(second);
    usePlayerStore.getState().close(first);
    expect(usePlayerStore.getState().activeId).toBe(second);
  });
});
