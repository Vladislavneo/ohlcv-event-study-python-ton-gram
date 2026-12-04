import fs from "node:fs/promises";
import path from "node:path";
import { SpreadsheetFile, Workbook } from "@oai/artifact-tool";

const inputDir = path.resolve(process.argv[2] ?? "work/analysis_run");
const outputPath = path.resolve(process.argv[3] ?? "work/analysis_run/event_study_results.xlsx");
const previewDir = path.resolve(process.argv[4] ?? "work/workbook_previews");

const workbook = Workbook.create();
const cover = workbook.worksheets.add("Cover");

const imports = [
  ["verified_event_timestamps.csv", "Event Timestamps"],
  ["event_metrics.csv", "Event Metrics"],
  ["horizon_results.csv", "Horizons"],
  ["threshold_crossings.csv", "Thresholds"],
  ["delay_sensitivity.csv", "Delay Sensitivity"],
  ["aggregate_statistics.csv", "Aggregate"],
  ["data_quality_log.csv", "Data Quality"],
  ["sources.csv", "Sources"],
];

for (const [filename, sheetName] of imports) {
  const csvText = (await fs.readFile(path.join(inputDir, filename), "utf8")).replace(/^\uFEFF/, "");
  const imported = await Workbook.fromCSV(csvText, { sheetName });
  const importedSheet = imported.worksheets.getItem(sheetName);
  const importedValues = importedSheet.getUsedRange().values;
  const destination = workbook.worksheets.add(sheetName);
  destination
    .getRangeByIndexes(0, 0, importedValues.length, importedValues[0].length)
    .writeValues(importedValues);
}

const navy = "#16324F";
const blue = "#1F6FEB";
const paleBlue = "#EAF2FF";
const paleGray = "#F3F4F6";
const green = "#15803D";
const red = "#B91C1C";

cover.showGridLines = false;
cover.getRange("A1:H1").merge();
cover.getRange("A1").values = [["TON / GRAM MTONGA Event Study"]];
cover.getRange("A1:H1").format = {
  fill: navy,
  font: { bold: true, color: "#FFFFFF", size: 18 },
  verticalAlignment: "center",
};
cover.getRange("A1:H1").format.rowHeightPx = 38;

cover.getRange("A3:B8").values = [
  ["Scope", "Four Pavel Durov MTONGA posts"],
  ["Market data", "Binance Spot, official daily 1-second klines"],
  ["Asset / control", "TONUSDT / BTCUSDT"],
  ["Primary base", "Open of next full 1-second candle"],
  ["Sample warning", "n=4; descriptive, not causal inference"],
  ["Trading use", "Historical research only; no leverage recommendation"],
];
cover.getRange("A3:A8").format = { fill: paleBlue, font: { bold: true, color: navy } };
cover.getRange("A3:B8").format.borders = { preset: "outside", style: "thin", color: "#B8C7DA" };
cover.getRange("A3:B8").format.wrapText = true;

cover.getRange("D3:H3").merge();
cover.getRange("D3").values = [["Formula-linked summary"]];
cover.getRange("D3:H3").format = { fill: navy, font: { bold: true, color: "#FFFFFF" } };
cover.getRange("D4:H4").values = [["Mean +1m", "Max 24h MFE", "Worst 24h MAE", "Mean 24h", "QA failures"]];
cover.getRange("D4:H4").format = { fill: paleBlue, font: { bold: true, color: navy }, wrapText: true };
cover.getRange("D5:H5").formulas = [[
  "=AVERAGE('Event Metrics'!S2:S5)",
  "=MAX('Event Metrics'!V2:V5)",
  "=MIN('Event Metrics'!W2:W5)",
  "=AVERAGE('Event Metrics'!BA2:BA5)",
  '=COUNTIF(\'Data Quality\'!I2:I241,"FAIL")',
]];
cover.getRange("D5:G5").format.numberFormat = "0.000\"%\"";
cover.getRange("H5").format.numberFormat = "0";
cover.getRange("D4:H5").format.borders = { preset: "outside", style: "thin", color: "#B8C7DA" };

cover.getRange("A11:H11").merge();
cover.getRange("A11").values = [["Event comparison"]];
cover.getRange("A11:H11").format = { fill: navy, font: { bold: true, color: "#FFFFFF" } };
cover.getRange("A12:H12").values = [["Post", "Initial 1m", "+1m close", "MFE 24h", "MAE 24h", "24h close", "First direction", "Beta"]];
cover.getRange("A12:H12").format = { fill: paleBlue, font: { bold: true, color: navy }, wrapText: true };
cover.getRange("A13:H16").formulas = [2, 3, 4, 5].map((row) => [
  `='Event Metrics'!A${row}`,
  `='Event Metrics'!R${row}`,
  `='Event Metrics'!S${row}`,
  `='Event Metrics'!V${row}`,
  `='Event Metrics'!W${row}`,
  `='Event Metrics'!BA${row}`,
  `='Event Metrics'!AX${row}`,
  `='Event Metrics'!BC${row}`,
]);
cover.getRange("C13:F16").format.numberFormat = "0.000\"%\"";
cover.getRange("H13:H16").format.numberFormat = "0.000";
cover.getRange("A12:H16").format.borders = { preset: "outside", style: "thin", color: "#B8C7DA" };
cover.getRange("C13:F16").conditionalFormats.add("cellIs", {
  operator: "greaterThan",
  formula: 0,
  format: { font: { color: green } },
});
cover.getRange("C13:F16").conditionalFormats.add("cellIs", {
  operator: "lessThan",
  formula: 0,
  format: { font: { color: red } },
});

cover.getRange("A18:H19").merge();
cover.getRange("A18").values = [[
  "Candle limitation: even 1-second OHLCV does not identify the intrasecond high/low order. Low confirms a level was reached, not execution order or an exact liquidation path.",
]];
cover.getRange("A18:H19").format = { fill: "#FFF4CC", font: { italic: true, color: "#5B4600" }, wrapText: true };

cover.getRange("A1:H19").format.font.name = "Aptos";
cover.getRange("A3:H19").format.font.size = 10;
cover.getRange("A1:H19").format.verticalAlignment = "center";
cover.getRange("A1:A19").format.columnWidthPx = 135;
cover.getRange("B1:B19").format.columnWidthPx = 330;
cover.getRange("C1:H19").format.columnWidthPx = 120;
cover.freezePanes.freezeRows(1);

function styleImportedSheet(sheetName) {
  const sheet = workbook.worksheets.getItem(sheetName);
  sheet.showGridLines = false;
  sheet.freezePanes.freezeRows(1);
  const used = sheet.getUsedRange();
  used.format.font = { name: "Aptos", size: 9, color: "#111827" };
  used.format.verticalAlignment = "center";
  used.format.columnWidthPx = 112;
  const header = used.getRow(0);
  header.format = {
    fill: navy,
    font: { name: "Aptos", size: 9, bold: true, color: "#FFFFFF" },
    wrapText: true,
    verticalAlignment: "center",
  };
  header.format.rowHeightPx = 48;
  used.format.borders = {
    insideHorizontal: { style: "thin", color: "#E5E7EB" },
    bottom: { style: "thin", color: "#CBD5E1" },
  };
  return sheet;
}

for (const [, sheetName] of imports) styleImportedSheet(sheetName);

workbook.worksheets.getItem("Event Timestamps").getRange("E2:E5").formulas = [2, 3, 4, 5].map((row) => [`=D${row}+3/24`]);
workbook.worksheets.getItem("Event Timestamps").getRange("F2:F5").values = [["+03:00"], ["+03:00"], ["+03:00"], ["+03:00"]];
workbook.worksheets.getItem("Event Metrics").getRange("D2:D5").formulas = [2, 3, 4, 5].map((row) => [`=C${row}+3/24`]);

workbook.worksheets.getItem("Event Timestamps").getRange("D1:D5").format.columnWidthPx = 270;
workbook.worksheets.getItem("Event Timestamps").getRange("K1:K5").format.columnWidthPx = 360;
workbook.worksheets.getItem("Event Timestamps").getRange("M1:N5").format.columnWidthPx = 260;
workbook.worksheets.getItem("Event Timestamps").getRange("C1:C5").format.columnWidthPx = 280;
workbook.worksheets.getItem("Event Timestamps").getRange("D2:E5").format.numberFormat = "yyyy-mm-dd hh:mm:ss";
workbook.worksheets.getItem("Event Metrics").getRange("C1:D5").format.columnWidthPx = 190;
workbook.worksheets.getItem("Event Metrics").getRange("R1:R5").format.columnWidthPx = 125;
workbook.worksheets.getItem("Event Metrics").getRange("AX1:AX5").format.columnWidthPx = 150;
workbook.worksheets.getItem("Event Metrics").getRange("S2:W5").format.numberFormat = "0.000";
workbook.worksheets.getItem("Event Metrics").getRange("BA2:BD5").format.numberFormat = "0.000";
for (const range of ["C2:D5", "H2:H5", "O2:O5", "Z2:AA5", "AC2:AC5", "AE2:AE5", "AG2:AG5", "AI2:AI5", "AQ2:AQ5", "AS2:AS5", "AU2:AU5", "AW2:AW5"]) {
  workbook.worksheets.getItem("Event Metrics").getRange(range).format.numberFormat = "yyyy-mm-dd hh:mm:ss";
}
workbook.worksheets.getItem("Horizons").getRange("F2:O69").format.numberFormat = "0.000";
workbook.worksheets.getItem("Horizons").getRange("E2:E69").format.numberFormat = "yyyy-mm-dd hh:mm:ss";
workbook.worksheets.getItem("Thresholds").getRange("D2:K45").format.numberFormat = "0.000";
for (const range of ["G2:G45", "J2:J45", "N2:N45"]) {
  workbook.worksheets.getItem("Thresholds").getRange(range).format.numberFormat = "yyyy-mm-dd hh:mm:ss";
}
workbook.worksheets.getItem("Delay Sensitivity").getRange("D2:I193").format.numberFormat = "0.000";
workbook.worksheets.getItem("Delay Sensitivity").getRange("D2:D193").format.numberFormat = "yyyy-mm-dd hh:mm:ss";
workbook.worksheets.getItem("Aggregate").getRange("B2:M13").format.numberFormat = "0.000";
workbook.worksheets.getItem("Aggregate").getRange("L1:L13").format.columnWidthPx = 300;
workbook.worksheets.getItem("Data Quality").getRange("J1:J241").format.columnWidthPx = 320;
workbook.worksheets.getItem("Data Quality").getRange("D1:F241").format.columnWidthPx = 260;
workbook.worksheets.getItem("Data Quality").getRange("E2:E241").format.wrapText = true;
workbook.worksheets.getItem("Sources").getRange("A1:B16").format.columnWidthPx = 300;
workbook.worksheets.getItem("Sources").getRange("C1:C16").format.columnWidthPx = 520;
workbook.worksheets.getItem("Sources").getRange("A1:C16").format.wrapText = true;
workbook.worksheets.getItem("Sources").getRange("A2:C16").format.rowHeightPx = 42;

const statusRange = workbook.worksheets.getItem("Data Quality").getRange("I2:I241");
statusRange.conditionalFormats.add("containsText", { text: "PASS", format: { font: { color: green, bold: true } } });
statusRange.conditionalFormats.add("containsText", { text: "FAIL", format: { fill: "#FEE2E2", font: { color: red, bold: true } } });
statusRange.conditionalFormats.add("containsText", { text: "INFO", format: { font: { color: blue } } });

await fs.mkdir(path.dirname(outputPath), { recursive: true });
await fs.mkdir(previewDir, { recursive: true });

const previewRanges = new Map([
  ["Cover", "A1:H19"],
  ["Event Timestamps", "A1:N6"],
  ["Event Metrics", "A1:J6"],
  ["Horizons", "A1:O10"],
  ["Thresholds", "A1:K12"],
  ["Delay Sensitivity", "A1:I12"],
  ["Aggregate", "A1:M14"],
  ["Data Quality", "A1:J12"],
  ["Sources", "A1:C16"],
]);

for (const [sheetName, range] of previewRanges) {
  const preview = await workbook.render({ sheetName, range, scale: 1, format: "png" });
  await fs.writeFile(
    path.join(previewDir, `${sheetName.replaceAll(" ", "_")}.png`),
    new Uint8Array(await preview.arrayBuffer()),
  );
}

const check = await workbook.inspect({
  kind: "table",
  range: "Cover!A1:H19",
  include: "values,formulas",
  tableMaxRows: 20,
  tableMaxCols: 10,
  maxChars: 7000,
});
console.log(check.ndjson);

const errors = await workbook.inspect({
  kind: "match",
  searchTerm: "#REF!|#DIV/0!|#VALUE!|#NAME\\?|#N/A",
  options: { useRegex: true, maxResults: 300 },
  summary: "final formula error scan",
});
console.log(errors.ndjson);

const output = await SpreadsheetFile.exportXlsx(workbook);
await output.save(outputPath);
console.log(`Workbook saved: ${outputPath}`);
process.exit(0);
