import type { ShowNotification } from "@toolpad/core";
import type { ECharts } from "echarts/core";

// An HTTP page may still handle a user-initiated copy event. Put both the
// image and the link in the HTML, since the paste target picks one format.
function copyHtml(html: string, url: string): boolean {
  let handled = false;
  const onCopy = (event: ClipboardEvent) => {
    if (!event.clipboardData) return;
    event.clipboardData.setData("text/html", html);
    if (url) event.clipboardData.setData("text/plain", url);
    event.preventDefault();
    handled = true;
  };
  document.addEventListener("copy", onCopy, true);
  try {
    return document.execCommand("copy") && handled;
  } finally {
    document.removeEventListener("copy", onCopy, true);
  }
}

function resultUrl(jobId: string): string {
  const prefix =
    (window as Window & { __FORWARDED_PREFIX__?: string }).__FORWARDED_PREFIX__ ?? "";
  const url = new URL(window.location.origin);
  url.pathname = `${prefix.replace(/\/$/, "")}/data/`;
  url.searchParams.set("jobId", jobId);
  return url.href;
}

export async function copyEChartsToClipboard(
  chart: ECharts | null,
  showNotification: ShowNotification,
  jobId?: string,
) {
  if (!chart) return;

  try {
    const png = chart.getDataURL({
      type: "png",
      pixelRatio: 2,
      excludeComponents: ["toolbox"],
    });
    if (!png.startsWith("data:image/png;base64,")) throw new Error("Invalid chart");

    const url = jobId && /^\d+$/.test(jobId) ? resultUrl(jobId) : "";
    const label = url ? `ICON job ${jobId}` : "ICON chart";
    const html =
      `<img src="${png}" width="${chart.getWidth()}" alt="${label}">` +
      (url ? `<br><a href="${url}">${label}</a>` : "");

    if (navigator.clipboard?.write && typeof ClipboardItem !== "undefined") {
      // Start the write during the click, before awaiting any image conversion.
      const image = fetch(png).then((response) => response.blob());
      const item = new ClipboardItem({
        ...(url && { "text/html": new Blob([html], { type: "text/html" }) }),
        "image/png": image,
        ...(url && { "text/plain": new Blob([url], { type: "text/plain" }) }),
      });
      await navigator.clipboard.write([item]);
    } else if (!copyHtml(html, url)) {
      throw new Error("Copy command unavailable");
    }
    showNotification(
      url ? "Chart and result link copied" : "Image copied to the clipboard",
      {
        autoHideDuration: 3000,
        severity: "info",
      },
    );
  } catch {
    showNotification("Could not copy the chart. Check browser clipboard access.", {
      severity: "error",
    });
  }
}
