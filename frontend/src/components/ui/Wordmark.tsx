import { Fragment } from "react";

/**
 * The V.E.C.T.O.R. wordmark: white letters with gold separators. It stays plain text, so it reads (and
 * copies) as "V.E.C.T.O.R." and is never mirrored or translated.
 */
export function Wordmark({ className }: { className?: string }) {
  return (
    <span className={className ? `vx-wordmark ${className}` : "vx-wordmark"}>
      {"VECTOR".split("").map((letter, i) => (
        <Fragment key={i}>
          {letter}
          <span className="vx-wordmark-dot">.</span>
        </Fragment>
      ))}
    </span>
  );
}
