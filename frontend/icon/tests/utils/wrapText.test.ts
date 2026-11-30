import { wrapText } from "../../src/utils/wrapText";

// One unit per character
const measure = (text: string) => text.length;

describe("wrapText", () => {
  it("keeps a text that fits on one line", () => {
    expect(wrapText("frequency", 20, 3, measure)).toEqual(["frequency"]);
  });

  it("breaks after the separators of a parameter path", () => {
    expect(
      wrapText("zone_configurations.barium_east.com_frequency", 20, 3, measure),
    ).toEqual(["zone_configurations.", "barium_east.com_", "frequency"]);
  });

  it("breaks at spaces without keeping them", () => {
    expect(wrapText("amplitude far doppler cooling", 14, 3, measure)).toEqual([
      "amplitude far",
      "doppler",
      "cooling",
    ]);
  });

  it("breaks inside a word that is too wide on its own", () => {
    expect(wrapText("abcdefghij", 4, 3, measure)).toEqual(["abcd", "efgh", "ij"]);
  });

  it("cuts off what does not fit into the allowed lines", () => {
    expect(wrapText("aaaa.bbbb.cccc.dddd.eeee", 10, 2, measure)).toEqual([
      "aaaa.bbbb.",
      "cccc.dd...",
    ]);
    expect(wrapText("aaaa.bbbb.cccc", 10, 1, measure)).toEqual(["aaaa.bb..."]);
  });

  it("keeps the space between words on the line that is cut off", () => {
    expect(wrapText("aaa bbb ccc dddddddd", 8, 2, measure)).toEqual([
      "aaa bbb",
      "ccc d...",
    ]);
  });

  it("never returns more lines than allowed, however narrow", () => {
    for (const width of [-5, 0, 1, 2])
      expect(wrapText("a.long_parameter name", width, 3, measure).length).toBe(3);
  });

  it("returns no line for an empty text", () => {
    expect(wrapText("", 10, 3, measure)).toEqual([]);
  });
});
