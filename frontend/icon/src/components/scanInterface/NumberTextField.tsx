import { TextField, TextFieldProps } from "@mui/material";
import { useEffect, useState } from "react";

const parseNumber = (text: string): number | undefined => {
  if (text.trim() === "") return undefined;
  const parsed = Number(text);
  return Number.isFinite(parsed) ? parsed : undefined;
};

type NumberTextFieldProps = Omit<TextFieldProps, "type" | "value" | "onChange"> & {
  value: number;
  onValueChange: (value: number) => void;
};

/**
 * Number input that keeps the text being typed and only reports complete numbers.
 *
 * Writing Number(text) back on every keystroke breaks partial input: a lone "-"
 * (or an emptied field) reads as "", which becomes 0, which React redraws as "0",
 * so typing "-1" ended up as "01".
 */
export const NumberTextField = ({
  value,
  onValueChange,
  onBlur,
  ...props
}: NumberTextFieldProps) => {
  const [text, setText] = useState(String(value));

  // Follow changes made elsewhere (mode toggle, parameter switch, scan history),
  // but keep the user's own spelling of the same number, e.g. "1." or "0.0".
  useEffect(() => {
    setText((current) => (parseNumber(current) === value ? current : String(value)));
  }, [value]);

  return (
    <TextField
      {...props}
      type="number"
      value={text}
      onChange={(e) => {
        setText(e.target.value);
        const parsed = parseNumber(e.target.value);
        if (parsed !== undefined) onValueChange(parsed);
      }}
      onBlur={(e) => {
        // Drop unfinished input such as "-" or "" and show the stored value again.
        setText(String(value));
        onBlur?.(e);
      }}
    />
  );
};
