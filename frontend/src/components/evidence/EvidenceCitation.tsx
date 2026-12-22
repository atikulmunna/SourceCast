"use client";

import { useEffect, useState } from "react";
import { BadgeCheck, Clock, ExternalLink, Play, TriangleAlert, X } from "lucide-react";
import { missedStart, playerSrc } from "@/lib/playback";
import { formatTimestamp } from "@/lib/time";
import { Playback } from "@/lib/types";
import { usePlayerStore } from "@/store/playerStore";

interface EvidenceCitationProps {
  /** The N of [EN] in the answer. */
  number: number;
  item: {
    source_title: string | null;
    start_time_sec: string;
    end_time_sec: string;
    confidence_label: string;
    navigation_url: string | null;
    playback: Playback | null;
    quote: string | null;
    quote_verified: boolean | null;
    quote_start_sec: string | null;
  };
}

/**
 * The top of an evidence card: which citation it is, when the passage is spoken,
 * a player when the source can be played in the page, and the words the answer
 * relies on. Playback starts at those words when they were found.
 */
export function EvidenceCitation({ item, number }: EvidenceCitationProps) {
  const [id] = useState(() => Symbol("citation-player"));
  const open = usePlayerStore((state) => state.activeId === id);
  const toggle = usePlayerStore((state) => state.toggle);
  const close = usePlayerStore((state) => state.close);
  useEffect(() => () => close(id), [close, id]);

  const start = Number(item.quote_start_sec ?? item.start_time_sec);
  const range = `${formatTimestamp(Number(item.start_time_sec))} - ${formatTimestamp(Number(item.end_time_sec))}`;
  const listen = `Listen from ${formatTimestamp(start)}`;

  return (
    <div className="mb-2">
      <div className="flex items-center justify-between gap-2 text-xs">
        <span className="flex items-center gap-2" style={{ color: "var(--accent-strong)" }}>
          <span className="font-semibold" style={{ color: "var(--text-secondary)" }}>E{number}</span>
          {item.playback ? (
            <button
              type="button"
              onClick={() => toggle(id)}
              aria-expanded={open}
              aria-label={open ? "Close the player" : listen}
              title={open ? "Close the player" : listen}
              className="flex items-center gap-1.5 rounded-full px-2 py-0.5 font-medium tabular-nums hover:opacity-80"
              style={{ background: "rgba(0,122,255,0.1)" }}
            >
              {open ? <X size={12} /> : <Play size={11} fill="currentColor" />}
              {item.quote_start_sec ? formatTimestamp(start) : range}
            </button>
          ) : (
            <span className="flex items-center gap-1 font-medium tabular-nums">
              <Clock size={12} />
              {range}
            </span>
          )}
          {item.navigation_url && (
            <a
              href={item.navigation_url}
              target="_blank"
              rel="noreferrer"
              title="Open source at timestamp"
              aria-label="Open source at timestamp"
              className="hover:opacity-80"
            >
              <ExternalLink size={12} />
            </a>
          )}
        </span>
        <span
          className="rounded-full px-2 py-0.5"
          style={{ background: "rgba(60,60,67,0.08)", color: "var(--text-muted)" }}
        >
          {item.confidence_label}
        </span>
      </div>
      {open && item.playback && (
        <CitationPlayer playback={item.playback} start={start} title={item.source_title} />
      )}
      {item.quote && (
        <blockquote
          className="mt-2 border-l-2 pl-3 text-sm leading-relaxed"
          style={{ borderColor: item.quote_verified ? "var(--accent-emerald)" : "var(--accent-amber)" }}
        >
          “{item.quote}”
          <span className="mt-0.5 flex items-center gap-1 text-xs" style={{ color: "var(--text-muted)" }}>
            {item.quote_verified ? <BadgeCheck size={12} /> : <TriangleAlert size={12} />}
            {item.quote_verified ? "Quote verified in the transcript" : "Not found word for word in the transcript"}
          </span>
        </blockquote>
      )}
    </div>
  );
}

function CitationPlayer({
  playback,
  start,
  title,
}: {
  playback: Playback;
  start: number;
  title: string | null;
}) {
  const [problem, setProblem] = useState<"failed" | "cannot-seek" | null>(null);
  const label = `${title || "Source"} from ${formatTimestamp(start)}`;

  if (playback.kind === "youtube") {
    return (
      <iframe
        src={playerSrc(playback, start)}
        title={label}
        allow="autoplay; encrypted-media; picture-in-picture; fullscreen"
        // YouTube refuses to play an embed that sends no referrer.
        referrerPolicy="strict-origin-when-cross-origin"
        className="mt-2 aspect-video w-full rounded-lg"
      />
    );
  }

  return (
    <div className="mt-2">
      <audio
        controls
        autoPlay
        preload="metadata"
        src={playerSrc(playback, start)}
        aria-label={label}
        className="h-9 w-full"
        onLoadedMetadata={({ currentTarget }) => {
          // Browsers honour #t= on their own; this covers the ones that do not.
          if (missedStart(currentTarget.currentTime, start)) currentTarget.currentTime = start;
        }}
        onPlaying={({ currentTarget }) => {
          if (missedStart(currentTarget.currentTime, start)) setProblem("cannot-seek");
        }}
        onError={() => setProblem("failed")}
      />
      {problem && (
        <p className="mt-1 text-xs" role="status" style={{ color: "var(--text-muted)" }}>
          {problem === "failed"
            ? "This audio could not be played here. Open the source instead."
            : `This site does not allow jumping ahead. The passage starts at ${formatTimestamp(start)}.`}
        </p>
      )}
    </div>
  );
}
