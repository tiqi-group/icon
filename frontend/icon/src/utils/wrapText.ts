const ELLIPSIS = "...";
/** Characters after which a line may be broken */
const SEPARATOR = /[\s._\-/]/;

type Measure = (text: string) => number;

/**
 * Length of the longest start of `text` that, followed by `suffix`, is not wider
 * than `maxWidth`. At least one character, so that wrapping always advances.
 */
const fittingLength = (
  text: string,
  maxWidth: number,
  measure: Measure,
  suffix = "",
): number => {
  let fits = 1;
  let tooLong = text.length + 1;
  while (tooLong - fits > 1) {
    const length = Math.floor((fits + tooLong) / 2);
    if (measure(text.slice(0, length) + suffix) <= maxWidth) fits = length;
    else tooLong = length;
  }
  return fits;
};

/** Length of the first line of `text`, which ends at a separator if one fits */
const lineLength = (text: string, maxWidth: number, measure: Measure): number => {
  const length = fittingLength(text, maxWidth, measure);
  if (length === text.length || /\s/.test(text[length])) return length;
  for (let i = length - 1; i > 0; i--) if (SEPARATOR.test(text[i])) return i + 1;
  return length;
};

/**
 * Splits a text into lines that are not wider than `maxWidth`. Lines are broken at
 * spaces and after the separators of parameter names (`.`, `_`, `-`, `/`), and
 * inside a word only if the word alone is too wide. Text that does not fit into
 * `maxLines` lines is cut off with an ellipsis.
 *
 * @param measure Returns the width of a text, in the unit of `maxWidth`
 */
export const wrapText = (
  text: string,
  maxWidth: number,
  maxLines: number,
  measure: Measure,
): string[] => {
  const width = Math.max(maxWidth, 0);
  const lines: string[] = [];
  let rest = text.trim();
  while (lines.length < maxLines - 1 && measure(rest) > width) {
    const length = lineLength(rest, width, measure);
    lines.push(rest.slice(0, length).trimEnd());
    rest = rest.slice(length).trimStart();
  }
  if (measure(rest) > width) {
    const length = fittingLength(rest, width, measure, ELLIPSIS);
    rest = rest.slice(0, length).trimEnd() + ELLIPSIS;
  }
  return rest ? [...lines, rest] : lines;
};
