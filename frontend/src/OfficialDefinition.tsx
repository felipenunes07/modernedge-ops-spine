import { Fragment } from "react";

function inline(text: string) {
  return text.split(/(`[^`\n]+`)/g).map((part, i) =>
    part.startsWith("`") && part.endsWith("`") ? <code key={i}>{part.slice(1, -1)}</code> : part);
}

const cells = (row: string) => row.trim().replace(/^\||\|$/g, "").split("|").map(cell => cell.trim());

export function OfficialDefinition({ text }: { text: string }) {
  const blocks = text.replace(/\r\n/g, "\n").split(/(```[^\n]*\n[\s\S]*?\n```[^\n]*)/g);
  return <div className="official-definition">{blocks.map((block, i) => {
    if (i % 2) return <pre key={i}>{block.split("\n").slice(1, -1).join("\n")}</pre>;
    return <Fragment key={i}>{block.trim().split(/\n\s*\n/).filter(Boolean).map((part, j) => {
      const lines = part.split("\n");
      if (lines.length > 1 && lines[0].trim().startsWith("|") && cells(lines[1]).every(cell => /^:?-{3,}:?$/.test(cell))) {
        return <table key={j}><thead><tr>{cells(lines[0]).map((cell, k) => <th key={k} scope="col">{inline(cell)}</th>)}</tr></thead>
          <tbody>{lines.slice(2).map((line, k) => <tr key={k}>{cells(line).map((cell, n) => <td key={n}>{inline(cell)}</td>)}</tr>)}</tbody></table>;
      }
      return <p key={j}>{inline(part)}</p>;
    })}</Fragment>;
  })}</div>;
}
