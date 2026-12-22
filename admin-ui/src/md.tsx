import { Fragment } from "react";
import type { ReactNode } from "react";

/**
 * md.tsx：轻量 Markdown 渲染器（对齐 ALKAID components/markdown.tsx 的排版，
 * 不引入 react-markdown 依赖）。只输出 React 节点，不拼接 HTML，天然免疫 XSS。
 */

function safeHref(url: string): string | null {
  const u = url.trim();
  if (/^(https?:|mailto:)/i.test(u)) return u;
  if (u.startsWith("/") || u.startsWith("#")) return u;
  return null;
}

function inline(text: string, keyBase = "i"): ReactNode[] {
  const out: ReactNode[] = [];
  let i = 0;
  let buf = "";
  let n = 0;
  const pushBuf = () => {
    if (buf) {
      out.push(<Fragment key={`${keyBase}-t${n++}`}>{buf}</Fragment>);
      buf = "";
    }
  };
  while (i < text.length) {
    const rest = text.slice(i);
    // inline code
    const code = /^`([^`]+)`/.exec(rest);
    if (code) {
      pushBuf();
      out.push(<code key={`${keyBase}-c${n++}`}>{code[1]}</code>);
      i += code[0].length;
      continue;
    }
    // image ![alt](url) — render as link to avoid loading arbitrary remote images
    const img = /^!\[([^\]]*)\]\(([^)\s]+)(?:\s+"[^"]*")?\)/.exec(rest);
    if (img) {
      pushBuf();
      const href = safeHref(img[2]);
      out.push(
        <a key={`${keyBase}-im${n++}`} href={href || undefined} target="_blank" rel="noreferrer">
          {img[1] || img[2]}
        </a>,
      );
      i += img[0].length;
      continue;
    }
    // link [text](url)
    const link = /^\[([^\]]+)\]\(([^)\s]+)(?:\s+"[^"]*")?\)/.exec(rest);
    if (link) {
      pushBuf();
      const href = safeHref(link[2]);
      if (href) {
        out.push(
          <a key={`${keyBase}-a${n++}`} href={href} target="_blank" rel="noreferrer">
            {inline(link[1], `${keyBase}-al${n}`)}
          </a>,
        );
      } else {
        out.push(<Fragment key={`${keyBase}-a${n++}`}>{inline(link[1], `${keyBase}-al${n}`)}</Fragment>);
      }
      i += link[0].length;
      continue;
    }
    // bold
    const bold = /^(\*\*|__)([\s\S]+?)\1/.exec(rest);
    if (bold) {
      pushBuf();
      out.push(<strong key={`${keyBase}-b${n++}`}>{inline(bold[2], `${keyBase}-bi${n}`)}</strong>);
      i += bold[0].length;
      continue;
    }
    // italic (single * only, to avoid eating snake_case)
    const ital = /^\*([^*\n]+)\*/.exec(rest);
    if (ital) {
      pushBuf();
      out.push(<em key={`${keyBase}-e${n++}`}>{inline(ital[1], `${keyBase}-ei${n}`)}</em>);
      i += ital[0].length;
      continue;
    }
    // escape
    if (rest[0] === "\\" && rest.length > 1) {
      buf += rest[1];
      i += 2;
      continue;
    }
    buf += text[i];
    i += 1;
  }
  pushBuf();
  return out;
}

function isTableSep(line: string): boolean {
  return /^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)+\|?\s*$/.test(line);
}

function splitRow(line: string): string[] {
  let s = line.trim();
  if (s.startsWith("|")) s = s.slice(1);
  if (s.endsWith("|")) s = s.slice(0, -1);
  return s.split("|").map((c) => c.trim());
}

export function Markdown({ text }: { text: string }) {
  const lines = String(text ?? "").replace(/\r\n/g, "\n").split("\n");
  const blocks: ReactNode[] = [];
  let i = 0;
  let k = 0;
  while (i < lines.length) {
    const line = lines[i];
    // fenced code
    const fence = /^\s*```(.*)$/.exec(line);
    if (fence) {
      const body: string[] = [];
      i += 1;
      while (i < lines.length && !/^\s*```/.test(lines[i])) {
        body.push(lines[i]);
        i += 1;
      }
      i += 1; // closing fence
      blocks.push(
        <pre key={`b${k++}`}>
          <code>{body.join("\n")}</code>
        </pre>,
      );
      continue;
    }
    if (!line.trim()) {
      i += 1;
      continue;
    }
    // heading
    const h = /^(#{1,4})\s+(.*)$/.exec(line);
    if (h) {
      const level = h[1].length;
      const content = inline(h[2], `h${k}`);
      if (level === 1) blocks.push(<h1 key={`b${k++}`}>{content}</h1>);
      else if (level === 2) blocks.push(<h2 key={`b${k++}`}>{content}</h2>);
      else if (level === 3) blocks.push(<h3 key={`b${k++}`}>{content}</h3>);
      else blocks.push(<h4 key={`b${k++}`}>{content}</h4>);
      i += 1;
      continue;
    }
    // hr
    if (/^\s*([-*_])\s*(\1\s*){2,}$/.test(line)) {
      blocks.push(<hr key={`b${k++}`} />);
      i += 1;
      continue;
    }
    // blockquote
    if (/^\s*>\s?/.test(line)) {
      const body: string[] = [];
      while (i < lines.length && /^\s*>\s?/.test(lines[i])) {
        body.push(lines[i].replace(/^\s*>\s?/, ""));
        i += 1;
      }
      blocks.push(<blockquote key={`b${k++}`}>{inline(body.join(" "), `q${k}`)}</blockquote>);
      continue;
    }
    // table
    if (line.includes("|") && i + 1 < lines.length && isTableSep(lines[i + 1])) {
      const head = splitRow(line);
      i += 2;
      const rows: string[][] = [];
      while (i < lines.length && lines[i].includes("|") && lines[i].trim()) {
        rows.push(splitRow(lines[i]));
        i += 1;
      }
      blocks.push(
        <table key={`b${k++}`}>
          <thead>
            <tr>
              {head.map((c, ci) => (
                <th key={ci}>{inline(c, `th${ci}`)}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((r, ri) => (
              <tr key={ri}>
                {head.map((_, ci) => (
                  <td key={ci}>{inline(r[ci] ?? "", `td${ri}-${ci}`)}</td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>,
      );
      continue;
    }
    // unordered list
    if (/^\s*[-*+]\s+/.test(line)) {
      const items: string[] = [];
      while (i < lines.length && /^\s*[-*+]\s+/.test(lines[i])) {
        items.push(lines[i].replace(/^\s*[-*+]\s+/, ""));
        i += 1;
      }
      blocks.push(
        <ul key={`b${k++}`}>
          {items.map((it, ii) => (
            <li key={ii}>{inline(it, `ul${ii}`)}</li>
          ))}
        </ul>,
      );
      continue;
    }
    // ordered list
    if (/^\s*\d+[.)]\s+/.test(line)) {
      const items: string[] = [];
      while (i < lines.length && /^\s*\d+[.)]\s+/.test(lines[i])) {
        items.push(lines[i].replace(/^\s*\d+[.)]\s+/, ""));
        i += 1;
      }
      blocks.push(
        <ol key={`b${k++}`}>
          {items.map((it, ii) => (
            <li key={ii}>{inline(it, `ol${ii}`)}</li>
          ))}
        </ol>,
      );
      continue;
    }
    // paragraph: collect until blank line or block start
    const para: string[] = [];
    while (
      i < lines.length &&
      lines[i].trim() &&
      !/^\s*```/.test(lines[i]) &&
      !/^(#{1,4})\s+/.test(lines[i]) &&
      !/^\s*[-*+]\s+/.test(lines[i]) &&
      !/^\s*\d+[.)]\s+/.test(lines[i]) &&
      !/^\s*>\s?/.test(lines[i])
    ) {
      para.push(lines[i]);
      i += 1;
    }
    const parts: ReactNode[] = [];
    para.forEach((p, pi) => {
      if (pi > 0) parts.push(<br key={`br${pi}`} />);
      parts.push(...inline(p, `p${k}-${pi}`));
    });
    blocks.push(<p key={`b${k++}`}>{parts}</p>);
  }
  return <div className="akmd">{blocks}</div>;
}
