/**
 * Models write maths as LaTeX with \( ... \) and \[ ... \] delimiters. Markdown treats the backslash as an
 * escape, so those delimiters would be shown as plain "(" and "[". This rewrites them to $...$ and $$...$$
 * (which remark-math understands) before the text reaches the Markdown parser. Code (fenced or inline) is left
 * exactly as written.
 */
export function normalizeMath(text: string): string {
  const parts = text.split(/(```[\s\S]*?(?:```|$)|`[^`\n]*`)/g);
  return parts
    .map((part, i) => {
      if (i % 2 === 1) return part; // code
      return part
        .replace(/\\\[([\s\S]+?)\\\]/g, (_m, body: string) => `\n\n$$\n${body.trim()}\n$$\n\n`)
        .replace(/\\\(([\s\S]+?)\\\)/g, (_m, body: string) => `$${body.trim()}$`);
    })
    .join("");
}
