// Splits SQL text for display. It never changes the text: joining all tokens gives it back.

const KEYWORDS = new Set(
  `select from where and or not in is null like glob between exists as on join left right full
  inner outer cross natural group by having order asc desc limit offset union all intersect except
  with recursive distinct case when then else end cast over partition using collate`.split(/\s+/),
);
const PATTERN =
  /(--[^\n]*|\/\*[\s\S]*?(?:\*\/|$))|('(?:[^']|'')*'?)|("(?:[^"]|"")*"?|\[[^\]]*\]?|`[^`]*`?)|(\?)|(\d+(?:\.\d+)?)|([\p{L}_][\p{L}\p{N}_]*)|(\s+)|([\s\S])/gu;
const KINDS = ["comment", "text", "name", "value", "number", "word", "space", "mark"];

export function tokenize(sql) {
  return [...sql.matchAll(PATTERN)].map((match) => {
    const text = match[0];
    let kind = KINDS[match.slice(1).findIndex((part) => part !== undefined)];
    if (kind === "word") {
      const next = sql.slice(match.index + text.length).trimStart()[0];
      kind = KEYWORDS.has(text.toLowerCase()) ? "keyword" : next === "(" ? "function" : "name";
    }
    return { kind, text };
  });
}

const STARTS = {
  with: "WITH", select: "SELECT", where: "WHERE", group: "GROUP BY", having: "HAVING",
  order: "ORDER BY", limit: "LIMIT", union: "UNION", intersect: "INTERSECT", except: "EXCEPT",
};
const JOINS = new Set(["join", "left", "right", "full", "inner", "cross", "natural"]);

/** Clauses of the outer query, in order: [{ name, tokens }]. */
export function clauses(sql) {
  const found = [];
  let depth = 0;
  for (const token of tokenize(sql)) {
    if (token.text === "(") depth += 1;
    if (token.text === ")") depth -= 1;
    const word = depth === 0 && token.kind === "keyword" ? token.text.toLowerCase() : "";
    const name = JOINS.has(word) ? "JOIN" : STARTS[word];
    if (name && found.at(-1)?.name !== name) found.push({ name, tokens: [] });
    if (!found.length) found.push({ name: "", tokens: [] });
    found.at(-1).tokens.push(token);
  }
  return found;
}
