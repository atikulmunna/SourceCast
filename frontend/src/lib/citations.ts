/** Where an answer's [E2] leads: the id of the evidence card, unique to the answer. */
export function cardId(answerId: string, number: number) {
  return `${answerId}-e${number}`;
}

const CITATION = /\[(E\d+(?:\s*[,;]\s*E\d+)*)\]/g;
export const CITATION_HREF = "#cite-";

/**
 * Turn [E1] and [E1, E3] into Markdown links that `Answer` draws as citations.
 * Numbers without a card stay as they are.
 */
export function linkCitations(text: string, cards: number) {
  return text.replace(CITATION, (whole, ids: string) => {
    const numbers = ids.match(/\d+/g)!.map(Number);
    if (numbers.some((number) => number < 1 || number > cards)) return whole;
    return numbers.map((number) => `[E${number}](${CITATION_HREF}${number})`).join(" ");
  });
}
