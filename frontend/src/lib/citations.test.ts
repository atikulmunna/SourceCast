import { describe, expect, it } from "vitest";
import { cardId, linkCitations } from "./citations";

describe("linkCitations", () => {
  it("links single, adjacent and grouped citations", () => {
    expect(linkCitations("A [E1][E2], b [E1, E3].", 3)).toBe(
      "A [E1](#cite-1)[E2](#cite-2), b [E1](#cite-1) [E3](#cite-3).",
    );
  });

  it("leaves citations without a card and other brackets alone", () => {
    expect(linkCitations("A [E4] b [Example] c [E0].", 3)).toBe("A [E4] b [Example] c [E0].");
    expect(linkCitations("Still writing [E1]", 0)).toBe("Still writing [E1]");
  });
});

describe("cardId", () => {
  it("keeps the same number apart in different answers", () => {
    expect(cardId("a", 1)).not.toBe(cardId("b", 1));
  });
});
