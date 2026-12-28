import { memo, type ReactNode } from "react";

/** The marks models write (bold, italics, code), as elements; everything else stays the text it was. */
const INLINE = /`([^`\n]+)`|(?<![A-Za-z0-9*)])\*\*(?=\S)(.+?)(?<=\S)\*\*|(?<![\w*)])\*(?=[^\s*])([^*\n]+?)(?<=[^\s*])\*(?![\w*])/g;

function inline(text: string): ReactNode[] {
  const out: ReactNode[] = [];
  let at = 0;
  for (const m of text.matchAll(INLINE)) {
    if (m.index > at) out.push(text.slice(at, m.index));
    const key = m.index;
    if (m[1] !== undefined) out.push(<code key={key} dir="ltr">{m[1]}</code>);
    else if (m[2] !== undefined) out.push(<strong key={key}>{inline(m[2])}</strong>);
    else out.push(<em key={key}>{m[3]}</em>);
    at = m.index + m[0].length;
  }
  if (at < text.length) out.push(text.slice(at));
  return out;
}

const HEAD = /^\s{0,3}#{1,6}\s+(.+?)\s*#*\s*$/;
const ITEM = /^(\s*)(?:([*+-])|(\d{1,3})[.)])\s+(\S.*)$/;
const RULE = /^\s{0,3}(?:-{3,}|\*{3,}|_{3,})\s*$/;
const DIVIDER = /^\s*\|?\s*:?-+:?\s*(?:\|\s*:?-+:?\s*)+\|?\s*$/;
const cells = (row: string) => row.trim().replace(/^\||\|$/g, "").split("|").map((c) => c.trim());

/** An answer with its headings, lists, tables and emphasis drawn. No HTML and no links are made from the text. */
export const Prose = memo(function Prose({ text }: { text: string }) {
  const lines = text.split("\n");
  const out: ReactNode[] = [];
  let plain: string[] = [];
  const flush = () => {
    const body = plain.join("\n").replace(/^\n+|\n+$/g, "");
    plain = [];
    if (body) out.push(<p key={out.length} dir="auto">{inline(body)}</p>);
  };
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i]!;
    if (/^\s*```/.test(line)) {
      const end = lines.findIndex((l, k) => k > i && /^\s*```\s*$/.test(l));
      const stop = end < 0 ? lines.length : end; // still being written
      flush();
      out.push(<pre key={out.length} dir="ltr"><code>{lines.slice(i + 1, stop).join("\n")}</code></pre>);
      i = stop;
      continue;
    }
    const head = HEAD.exec(line);
    if (head) {
      flush();
      out.push(<p key={out.length} dir="auto" role="heading" aria-level={4} className="vx-prose-head">{inline(head[1]!)}</p>);
      continue;
    }
    if (RULE.test(line)) {
      flush();
      out.push(<hr key={out.length} />);
      continue;
    }
    if (line.includes("|") && DIVIDER.test(lines[i + 1] ?? "")) {
      flush();
      let k = i + 2;
      while (k < lines.length && lines[k]!.includes("|")) k++;
      out.push(
        <table key={out.length} dir="auto">
          <thead><tr>{cells(line).map((c, n) => <th key={n}>{inline(c)}</th>)}</tr></thead>
          <tbody>{lines.slice(i + 2, k).map((r, n) => <tr key={n}>{cells(r).map((c, q) => <td key={q}>{inline(c)}</td>)}</tr>)}</tbody>
        </table>,
      );
      i = k - 1;
      continue;
    }
    const item = ITEM.exec(line);
    if (item) {
      flush();
      const deep = Math.min(4, Math.floor(item[1]!.replace(/\t/g, "    ").length / 2));
      out.push(
        <p key={out.length} dir="auto" className="vx-prose-item" style={{ marginInlineStart: `${deep * 0.9}em` }}>
          <span aria-hidden={item[3] ? undefined : true}>{item[3] ? `${item[3]}.` : "•"}</span>
          <span>{inline(item[4]!)}</span>
        </p>,
      );
      continue;
    }
    if (!line.trim()) flush();
    else plain.push(line);
  }
  flush();
  return <div className="vx-prose">{out}</div>;
});
