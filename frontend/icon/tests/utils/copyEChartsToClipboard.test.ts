import type { ECharts } from "echarts/core";
import { chartToolbox } from "../../src/utils/chartLayout";
import { copyEChartsToClipboard } from "../../src/utils/copyEChartsToClipboard";

const png = "data:image/png;base64,iVBORw0KGgo=";
const chart = {
  getDataURL: jest.fn(() => png),
  getWidth: () => 640,
} as unknown as ECharts;
const show = jest.fn();
const write = jest.fn();
class Item {
  constructor(readonly data: Record<string, Blob | Promise<Blob>>) {}
}

const originals = Object.getOwnPropertyDescriptors(globalThis);
const globals = ["navigator", "ClipboardItem", "window", "document"];
beforeEach(() => {
  jest.clearAllMocks();
  Object.defineProperties(globalThis, {
    navigator: { configurable: true, value: { clipboard: { write } } },
    ClipboardItem: { configurable: true, value: Item },
    window: {
      configurable: true,
      value: {
        location: { origin: "https://icon.example.org" },
        __FORWARDED_PREFIX__: "",
      },
    },
  });
});
afterEach(() => {
  for (const key of globals) {
    if (originals[key]) Object.defineProperty(globalThis, key, originals[key]);
    else Reflect.deleteProperty(globalThis, key);
  }
});

it("copies just the 2x PNG on the original button during the click", async () => {
  const action = chartToolbox(() => chart, show, "42").feature.myCopyToClipboard;
  const pending = action.onclick();
  expect(write).toHaveBeenCalledTimes(1);
  const [item] = write.mock.calls[0][0] as Item[];
  expect(Object.keys(item.data)).toEqual(["image/png"]);
  expect(chart.getDataURL).toHaveBeenCalledWith({
    pixelRatio: 2,
    type: "png",
    excludeComponents: ["toolbox"],
  });
  expect((await item.data["image/png"]).size).toBe(8);
  await pending;
  expect(show).toHaveBeenCalledWith("Image copied to the clipboard", expect.anything());
});

it("resolves the chart at click time when a histogram retains its initial toolbox", async () => {
  let current: ECharts | null = null;
  const { feature } = chartToolbox(() => current, show, "42");
  current = chart;
  await feature.myCopyToClipboard.onclick();
  await feature.myCopyWithLink.onclick();
  expect(write).toHaveBeenCalledTimes(2);
});

it("keeps the figure and the selected job together in a single rich item", async () => {
  Object.assign(window, { __FORWARDED_PREFIX__: "/icon/" });
  const action = chartToolbox(() => chart, show, "42").feature.myCopyWithLink;
  expect(action.show).toBe(true);
  await action.onclick();
  const [item] = write.mock.calls[0][0] as Item[];
  const link = "https://icon.example.org/icon/data/?jobId=42";
  expect(await (await item.data["text/plain"]).text()).toBe(link);
  const html = await (await item.data["text/html"]).text();
  expect(html).toContain(`<img src="${png}"`);
  expect(html).toContain(`<a href="${link}">ICON job 42</a>`);
  expect((await item.data["image/png"]).type).toBe("image/png");
});

it.each([undefined, "", "latest", "42&other=1"])(
  "hides the linked action for an invalid job ID (%s)",
  (id) => {
    const { feature } = chartToolbox(() => chart, show, id);
    expect(feature.myCopyWithLink.show).toBe(false);
    expect(feature.myCopyToClipboard.show).toBe(true);
  },
);

it("never reports a successful copy when the clipboard rejects the write", async () => {
  write.mockRejectedValueOnce(new Error("denied"));
  await copyEChartsToClipboard(chart, show);
  expect(show).toHaveBeenCalledTimes(1);
  expect(show).toHaveBeenCalledWith(
    expect.any(String),
    expect.objectContaining({ severity: "error" }),
  );
});

it("copies embedded image HTML on HTTP and removes the temporary listener", async () => {
  Object.defineProperty(globalThis, "navigator", { value: {} });
  const setData = jest.fn();
  const addEventListener = jest.fn();
  const removeEventListener = jest.fn();
  const execCommand = jest.fn(() => {
    addEventListener.mock.calls[0][1]({
      clipboardData: { setData },
      preventDefault: jest.fn(),
    });
    return true;
  });
  Object.defineProperty(globalThis, "document", {
    configurable: true,
    value: { addEventListener, removeEventListener, execCommand },
  });
  await copyEChartsToClipboard(chart, show, "42");
  expect(execCommand).toHaveBeenCalledWith("copy");
  expect(setData).toHaveBeenCalledWith(
    "text/plain",
    "https://icon.example.org/data/?jobId=42",
  );
  expect(setData).toHaveBeenCalledWith(
    "text/html",
    expect.stringContaining('href="https://icon.example.org/data/?jobId=42"'),
  );
  expect(setData).toHaveBeenCalledWith("text/html", expect.stringContaining(png));
  expect(removeEventListener).toHaveBeenCalledWith(
    "copy",
    addEventListener.mock.calls[0][1],
    true,
  );
  expect(write).not.toHaveBeenCalled();
});
