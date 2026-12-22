"use client";

import Markdown, { Components } from "react-markdown";
import remarkGfm from "remark-gfm";
import { CITATION_HREF, cardId, linkCitations } from "@/lib/citations";

interface AnswerProps {
  text: string;
  /** Set together with `cards`, so that [E1] leads to its evidence card. */
  id?: string;
  /** How many evidence cards are shown with this answer. */
  cards?: number;
}

/**
 * An answer's Markdown. Raw HTML is never rendered, and links and images the
 * model writes are not either: the text comes from a model that has read
 * transcripts, and a transcript could ask it to plant one.
 */
export function Answer({ text, id = "", cards = 0 }: AnswerProps) {
  const components: Components = {
    a: ({ href, children }) =>
      href?.startsWith(CITATION_HREF) ? (
        <Citation target={cardId(id, Number(href.slice(CITATION_HREF.length)))}>{children}</Citation>
      ) : (
        <>{children}</>
      ),
  };
  return (
    <div className="answer">
      <Markdown remarkPlugins={[remarkGfm]} disallowedElements={["img"]} components={components}>
        {linkCitations(text, cards)}
      </Markdown>
    </div>
  );
}

function Citation({ target, children }: { target: string; children: React.ReactNode }) {
  return (
    <a
      href={`#${target}`}
      className="citation"
      onClick={(event) => {
        event.preventDefault();
        const card = document.getElementById(target);
        card?.scrollIntoView({ block: "nearest", behavior: "smooth" });
        card?.animate(
          [{ boxShadow: "0 0 0 2px var(--accent)" }, { boxShadow: "0 0 0 2px transparent" }],
          { duration: 1500, easing: "ease-in" },
        );
      }}
    >
      {children}
    </a>
  );
}
