import fs from "node:fs/promises";
import path from "node:path";
import { SpreadsheetFile, Workbook } from "@oai/artifact-tool";

const inputDir = path.resolve(process.argv[2] ?? "work/futures_deep_dive_run");
const outputPath = path.resolve(process.argv[3] ?? "work/futures_deep_dive_run/futures_leverage_deep_dive.xlsx");
const previewDir = path.resolve(process.argv[4] ?? "work/futures_workbook_previews");

const workbook = Workbook.create();
const cover = workbook.worksheets.add("Cover");
const assumptions = workbook.worksheets.add("Assumptions");

const imports = [
  ["futures_summary.csv", "Futures Summary"],
  ["millisecond_trade_windows.csv", "300ms Tape"],
  ["first_price_crossings.csv", "First Crossings"],
  ["entry_latency_scenarios.csv", "Entry Latency"],
  ["futures_horizon_results.csv", "Horizon Results"],
  ["liquidation_scenarios.csv", "Liquidation"],
  ["cost_slippage_scenarios.csv", "Cost Scenarios"],
  ["breakeven_slippage.csv", "Break-even"],
  ["liquidity_snapshots.csv", "Liquidity"],
  ["positioning_open_interest.csv", "Open Interest"],
  ["futures_data_quality.csv", "Data Quality"],
  ["futures_sources.csv", "Sources"],
];

for (const [filename, sheetName] of imports) {
  const csvText = (await fs.readFile(path.join(inputDir, filename), "utf8")).replace(/^\uFEFF/, "");
  const imported = await Workbook.fromCSV(csvText, { sheetName });
  const importedSheet = imported.worksheets.getItem(sheetName);
  const values = importedSheet.getUsedRange().values;
  const destination = workbook.worksheets.add(sheetName);
  destination.getRangeByIndexes(0, 0, values.length, values[0].length).writeValues(values);
}

const navy = "#16324F";
const blue = "#1F6FEB";
const paleBlue = "#EAF2FF";
const paleGray = "#F3F4F6";
const amber = "#FFF4CC";
const green = "#15803D";
const red = "#B91C1C";
const border = "#CBD5E1";

assumptions.showGridLines = false;
assumptions.getRange("A1:D1").merge();
assumptions.getRange("A1").values = [["Scenario assumptions — editable, not recommendations"]];
assumptions.getRange("A1:D1").format = { fill: navy, font: { bold: true, color: "#FFFFFF", size: 15 } };
assumptions.getRange("A3:B10").values = [
  ["Margin (USDT)", 100],
  ["Leverage", 20],
  ["Notional (USDT)", null],
  ["Illustrative taker fee each side (bps)", 5],
  ["Illustrative slippage each side (bps)", 5],
  ["MMR scenario 1", 0.005],
  ["MMR scenario 2", 0.01],
  ["MMR scenario 3", 0.025],
];
assumptions.getRange("B5").formulas = [["=B3*B4"]];
assumptions.getRange("A3:A10").format = { fill: paleBlue, font: { bold: true, color: navy } };
assumptions.getRange("B3:B4").format.font = { color: blue };
assumptions.getRange("B6:B10").format.font = { color: blue };
assumptions.getRange("B3:B5").format.numberFormat = '"$"#,##0.00';
assumptions.getRange("B4").format.numberFormat = "0.0x";
assumptions.getRange("B6:B7").format.numberFormat = "0.0";
assumptions.getRange("B8:B10").format.numberFormat = "0.00%";
assumptions.getRange("A3:B10").format.borders = { preset: "outside", style: "thin", color: border };
assumptions.getRange("A12:D16").values = [
  ["Constraint", "Meaning", "Impact", "Treatment"],
  ["Telegram timestamp", "Integer seconds", "True sub-second publication instant unknown", "Nominal 0–300 ms only"],
  ["Futures quote archive", "No historical top-of-book for these dates", "First trade is not guaranteed executable ask", "Trade-price proxy + slippage scenarios"],
  ["Mark price", "1-minute OHLC", "Intraminute liquidation order unknown", "Event-minute inclusive and full-minute-only bounds"],
  ["Risk bracket", "Historical account-specific MMR unavailable", "Exact liquidation price cannot be reconstructed", "0.5%, 1.0%, 2.5% MMR scenarios"],
];
assumptions.getRange("A12:D12").format = { fill: navy, font: { bold: true, color: "#FFFFFF" }, wrapText: true };
assumptions.getRange("A13:D16").format.wrapText = true;
assumptions.getRange("A13:D16").format.rowHeightPx = 58;
assumptions.getRange("A12:D16").format.borders = { preset: "outside", style: "thin", color: border };
assumptions.getRange("A1:D16").format.font.name = "Aptos";
assumptions.getRange("A1:A16").format.columnWidthPx = 230;
assumptions.getRange("B1:B16").format.columnWidthPx = 220;
assumptions.getRange("C1:D16").format.columnWidthPx = 260;
assumptions.freezePanes.freezeRows(1);

cover.showGridLines = false;
cover.getRange("A1:J1").merge();
cover.getRange("A1").values = [["TONUSDT Perpetual — four MTONGA posts, 20x stress test"]];
cover.getRange("A1:J1").format = { fill: navy, font: { bold: true, color: "#FFFFFF", size: 18 }, verticalAlignment: "center" };
cover.getRange("A1:J1").format.rowHeightPx = 40;

cover.getRange("A3:B9").values = [
  ["Execution market", "Binance USD-M TONUSDT perpetual"],
  ["Comparison", "Binance TONUSDT spot trades"],
  ["Trade timestamps", "Milliseconds (futures), microseconds (spot)"],
  ["Mark / index", "Official 1-minute OHLC"],
  ["Position scenario", "$100 margin × 20 = $2,000 notional"],
  ["Sample", "Four selected events; descriptive only"],
  ["Status", "Historical stress test; not a leverage recommendation"],
];
cover.getRange("A3:A9").format = { fill: paleBlue, font: { bold: true, color: navy } };
cover.getRange("A3:B9").format.borders = { preset: "outside", style: "thin", color: border };
cover.getRange("A3:B9").format.wrapText = true;

cover.getRange("D3:J3").merge();
cover.getRange("D3").values = [["Formula-linked headline results"]];
cover.getRange("D3:J3").format = { fill: navy, font: { bold: true, color: "#FFFFFF" } };
cover.getRange("D4:J4").values = [["Positive +1m", "Mean +1m", "Mean +5m", "Worst mark DD 24h", "300ms trades max", "QA failures", "n"]];
cover.getRange("D4:J4").format = { fill: paleBlue, font: { bold: true, color: navy }, wrapText: true };
cover.getRange("D5:J5").formulas = [[
  '=COUNTIF(\'Futures Summary\'!M2:M5,">0")',
  "=AVERAGE('Futures Summary'!M2:M5)",
  "=AVERAGE('Futures Summary'!Q2:Q5)",
  "=MIN('Futures Summary'!AE2:AE5)",
  "=MAX('Futures Summary'!D2:D5)",
  '=COUNTIF(\'Data Quality\'!B2:B200,"FAIL")',
  "=COUNTA('Futures Summary'!A2:A5)",
]];
cover.getRange("E5:G5").format.numberFormat = '0.000"%"';
cover.getRange("D5:D5").format.numberFormat = '0"/4"';
cover.getRange("H5:J5").format.numberFormat = "0";
cover.getRange("D4:J5").format.borders = { preset: "outside", style: "thin", color: border };

cover.getRange("A12:J12").merge();
cover.getRange("A12").values = [["Event comparison — nominal 300 ms target, first observed futures trade at/after target"]];
cover.getRange("A12:J12").format = { fill: navy, font: { bold: true, color: "#FFFFFF" } };
cover.getRange("A13:J13").values = [["Post", "Trades 0–300ms", "First print ms", "+1m", "+5m", "+60m", "+24h", "24h mark DD", "Gross $ @1m", "Net $ @1m (5bps fee + 5bps slip each side)"]];
cover.getRange("A13:J13").format = { fill: paleBlue, font: { bold: true, color: navy }, wrapText: true };
cover.getRange("A14:J17").formulas = [2, 3, 4, 5].map((row) => [
  `='Futures Summary'!A${row}`,
  `='Futures Summary'!D${row}`,
  `='Futures Summary'!I${row}`,
  `='Futures Summary'!M${row}`,
  `='Futures Summary'!Q${row}`,
  `='Futures Summary'!U${row}`,
  `='Futures Summary'!Y${row}`,
  `='Futures Summary'!AE${row}`,
  `='Futures Summary'!M${row}*'Assumptions'!B5/100`,
  `=SUMIFS('Cost Scenarios'!$M$2:$M$181,'Cost Scenarios'!$A$2:$A$181,A${row + 12},'Cost Scenarios'!$D$2:$D$181,60,'Cost Scenarios'!$E$2:$E$181,'Assumptions'!B6,'Cost Scenarios'!$F$2:$F$181,'Assumptions'!B7)`,
]);
cover.getRange("D14:H17").format.numberFormat = '0.000"%"';
cover.getRange("I14:J17").format.numberFormat = '"$"0.00;[Red]("$"0.00)';
cover.getRange("A13:J17").format.borders = { preset: "outside", style: "thin", color: border };
cover.getRange("D14:J17").conditionalFormats.add("cellIs", { operator: "greaterThan", formula: 0, format: { font: { color: green } } });
cover.getRange("D14:J17").conditionalFormats.add("cellIs", { operator: "lessThan", formula: 0, format: { font: { color: red } } });

cover.getRange("A20:J22").merge();
cover.getRange("A20").values = [["Critical reading: the futures tape supports short-term positive reactions in all four cases, but does not prove a 300 ms executable fill. Telegram time is only second-resolved, and archived best ask is unavailable. Post 521 approached the abstract 20x liquidation zone during the next 24h; exact survival depends on historical MMR, wallet equity, fees and mark-price path."]];
cover.getRange("A20:J22").format = { fill: amber, font: { italic: true, color: "#5B4600" }, wrapText: true, verticalAlignment: "center" };

cover.getRange("A1:J22").format.font.name = "Aptos";
cover.getRange("A3:J22").format.font.size = 10;
cover.getRange("A1:A22").format.columnWidthPx = 120;
cover.getRange("B1:B22").format.columnWidthPx = 300;
cover.getRange("C1:C22").format.columnWidthPx = 110;
cover.getRange("D1:H22").format.columnWidthPx = 118;
cover.getRange("I1:I22").format.columnWidthPx = 120;
cover.getRange("J1:J22").format.columnWidthPx = 240;
cover.freezePanes.freezeRows(1);

function styleImported(sheetName) {
  const sheet = workbook.worksheets.getItem(sheetName);
  sheet.showGridLines = false;
  sheet.freezePanes.freezeRows(1);
  const used = sheet.getUsedRange();
  used.format.font = { name: "Aptos", size: 9, color: "#111827" };
  used.format.verticalAlignment = "center";
  used.format.columnWidthPx = 118;
  used.format.borders = { insideHorizontal: { style: "thin", color: "#E5E7EB" }, bottom: { style: "thin", color: border } };
  const header = used.getRow(0);
  header.format = { fill: navy, font: { name: "Aptos", size: 9, bold: true, color: "#FFFFFF" }, wrapText: true, verticalAlignment: "center" };
  header.format.rowHeightPx = 52;
  return sheet;
}

for (const [, sheetName] of imports) styleImported(sheetName);

workbook.worksheets.getItem("Futures Summary").getRange("C1:C5").format.columnWidthPx = 190;
workbook.worksheets.getItem("Futures Summary").getRange("K2:AG5").format.numberFormat = "0.0000";
workbook.worksheets.getItem("300ms Tape").getRange("D1:D89").format.columnWidthPx = 135;
workbook.worksheets.getItem("300ms Tape").getRange("E2:Q89").format.numberFormat = "0.0000";
workbook.worksheets.getItem("First Crossings").getRange("H1:H5").format.columnWidthPx = 210;
workbook.worksheets.getItem("First Crossings").getRange("I1:I5").format.columnWidthPx = 390;
workbook.worksheets.getItem("First Crossings").getRange("I2:I5").format.wrapText = true;
workbook.worksheets.getItem("First Crossings").getRange("I2:I5").format.rowHeightPx = 38;
workbook.worksheets.getItem("Entry Latency").getRange("C1:F37").format.columnWidthPx = 190;
workbook.worksheets.getItem("Entry Latency").getRange("Q1:Q37").format.columnWidthPx = 390;
workbook.worksheets.getItem("Entry Latency").getRange("Q2:Q37").format.wrapText = true;
workbook.worksheets.getItem("Entry Latency").getRange("Q2:Q37").format.rowHeightPx = 38;
workbook.worksheets.getItem("Horizon Results").getRange("D1:J433").format.columnWidthPx = 170;
workbook.worksheets.getItem("Liquidation").getRange("O1:O49").format.columnWidthPx = 390;
workbook.worksheets.getItem("Liquidation").getRange("O2:O49").format.wrapText = true;
workbook.worksheets.getItem("Liquidation").getRange("O2:O49").format.rowHeightPx = 42;
workbook.worksheets.getItem("Cost Scenarios").getRange("G2:N181").format.numberFormat = "0.0000";
workbook.worksheets.getItem("Break-even").getRange("E2:G37").format.numberFormat = "0.0000";
workbook.worksheets.getItem("Break-even").getRange("H1:H37").format.columnWidthPx = 360;
workbook.worksheets.getItem("Break-even").getRange("H2:H37").format.wrapText = true;
workbook.worksheets.getItem("Break-even").getRange("H2:H37").format.rowHeightPx = 34;
workbook.worksheets.getItem("Liquidity").getRange("I1:I9").format.columnWidthPx = 380;
workbook.worksheets.getItem("Liquidity").getRange("I2:I9").format.wrapText = true;
workbook.worksheets.getItem("Liquidity").getRange("I2:I9").format.rowHeightPx = 42;
workbook.worksheets.getItem("Sources").getRange("A1:A9").format.columnWidthPx = 330;
workbook.worksheets.getItem("Sources").getRange("B1:B9").format.columnWidthPx = 560;
workbook.worksheets.getItem("Sources").getRange("A1:B9").format.wrapText = true;
workbook.worksheets.getItem("Data Quality").getRange("D1:F200").format.columnWidthPx = 360;
workbook.worksheets.getItem("Data Quality").getRange("A1:H200").format.wrapText = true;
workbook.worksheets.getItem("Data Quality").getRange("A2:H200").format.rowHeightPx = 58;

const qaStatus = workbook.worksheets.getItem("Data Quality").getRange("B2:B200");
qaStatus.conditionalFormats.add("containsText", { text: "PASS", format: { font: { color: green, bold: true } } });
qaStatus.conditionalFormats.add("containsText", { text: "FAIL", format: { fill: "#FEE2E2", font: { color: red, bold: true } } });
const liqFlags = workbook.worksheets.getItem("Liquidation").getRange("M2:N49");
liqFlags.conditionalFormats.add("containsText", { text: "True", format: { fill: "#FEE2E2", font: { color: red, bold: true } } });
liqFlags.conditionalFormats.add("containsText", { text: "False", format: { font: { color: green } } });

await fs.mkdir(path.dirname(outputPath), { recursive: true });
await fs.mkdir(previewDir, { recursive: true });

const previewRanges = new Map([
  ["Cover", "A1:J22"],
  ["Assumptions", "A1:D16"],
  ["Futures Summary", "A1:Q5"],
  ["300ms Tape", "A1:Q14"],
  ["First Crossings", "A1:I5"],
  ["Entry Latency", "A1:Q12"],
  ["Horizon Results", "A1:P12"],
  ["Liquidation", "A1:O12"],
  ["Cost Scenarios", "A1:N12"],
  ["Break-even", "A1:H12"],
  ["Liquidity", "A1:I9"],
  ["Open Interest", "A1:P13"],
  ["Data Quality", "A1:H12"],
  ["Sources", "A1:B9"],
]);

for (const [sheetName, range] of previewRanges) {
  const preview = await workbook.render({ sheetName, range, scale: 1, format: "png" });
  await fs.writeFile(path.join(previewDir, `${sheetName.replaceAll(" ", "_")}.png`), new Uint8Array(await preview.arrayBuffer()));
}

const coverCheck = await workbook.inspect({ kind: "table", range: "Cover!A1:J22", include: "values,formulas", tableMaxRows: 24, tableMaxCols: 12, maxChars: 8000 });
console.log(coverCheck.ndjson);
const errors = await workbook.inspect({ kind: "match", searchTerm: "#REF!|#DIV/0!|#VALUE!|#NAME\\?|#N/A", options: { useRegex: true, maxResults: 300 }, summary: "final formula error scan" });
console.log(errors.ndjson);

const output = await SpreadsheetFile.exportXlsx(workbook);
await output.save(outputPath);
console.log(`Workbook saved: ${outputPath}`);
process.exit(0);
