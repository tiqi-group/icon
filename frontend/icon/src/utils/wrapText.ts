const ELLIPSIS = "...";

/** Longest prefix of `text` (plus `suffix`) that is not wider than `maxWidth`. */
const fit = (
  text: string,
  maxWidth: number,
  measure: (text: string) => number,
  suffix = "",
): string => {
  let end = text.length;
  while (end > 1 && measure(text.slice(0, end) + suffix) > maxWidth) end--;
  return text.slice(0, end);
};

/**
 * Splits a text into lines that are not wider than `maxWidth`. Lines are broken
 * after spaces and after the separators of parameter names (`.`, `_`, `-`, `/`),
 * and inside a word only if the word alone is too wide. Text that does not fit
 * into `maxLines` lines is cut off with an ellipsis.
 *
 * @param measure Returns the width of a text, in the unit of `maxWidth`
 */
export const wrapText = (
  text: string,
  maxWidth: number,
  maxLines: number,
  measure: (text: string) => number,
): string[] => {
  const lines: string[] = [];
  let line = "";
  // Words including the separators following them
  for (const word of text.match(/[^\s._\-/]*[\s._\-/]*/g) ?? []) {
    if (line && measure((line + word).trimEnd()) > maxWidth) {
      lines.push(line.trimEnd());
      line = "";
    }
    line += word;
    while (measure(line.trimEnd()) > maxWidth && line.length > 1) {
      const head = fit(line, maxWidth, measure);
      lines.push(head);
      line = line.slice(head.length);
    }
  }
  if (line.trimEnd()) lines.push(line.trimEnd());

  if (lines.length <= maxLines) return lines;
  const rest = lines.slice(maxLines - 1).join("");
  return [
    ...lines.slice(0, maxLines - 1),
    fit(rest, maxWidth, measure, ELLIPSIS) + ELLIPSIS,
  ];
};
