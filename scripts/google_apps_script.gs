/**
 * Google Apps Script Web App untuk menerima hasil UKK AI Assessment System
 * dan menuliskannya ke Google Sheets sesuai format matriks penilaian.
 *
 * Cara pasang:
 * 1. Buka Google Sheets -> Extensions -> Apps Script.
 * 2. Hapus isi default, tempel kode ini, lalu klik Save.
 * 3. Klik Deploy -> New deployment -> Type: Web app.
 * 4. Execute as: Me | Who has access: Anyone -> Deploy.
 * 5. Salin Web app URL dan tempel ke Dashboard UKK AI Assessment System.
 */
function doPost(e) {
  try {
    var payload = JSON.parse(e.postData.contents);
    var ss = SpreadsheetApp.getActiveSpreadsheet();
    var sheetName = payload.sheet_name || "Rekap UKK";
    var sheet = ss.getSheetByName(sheetName) || ss.insertSheet(sheetName);

    var matrix = payload.matrix || [];
    if (!matrix.length) {
      return ContentService.createTextOutput(
        JSON.stringify({ ok: false, error: "Matrix kosong" })
      ).setMimeType(ContentService.MimeType.JSON);
    }

    sheet.clear();
    var numRows = matrix.length;
    var numCols = matrix[0].length;
    var range = sheet.getRange(1, 1, numRows, numCols);
    range.setValues(matrix);

    // Format header & summary rows
    sheet.getRange(1, 1, 1, numCols)
      .setFontWeight("bold")
      .setHorizontalAlignment("center")
      .setBackground("#fef3c7");
    sheet.getRange(1, 1, numRows, numCols)
      .setBorder(true, true, true, true, true, true);
    sheet.getRange(1, 1, numRows, 1).setHorizontalAlignment("center");
    if (numCols > 2) {
      sheet.getRange(2, 3, numRows - 1, numCols - 2).setHorizontalAlignment("center");
    }
    if (numRows >= 4) {
      // Bold Teori, Rata - rata praktik, Rata-rata
      sheet.getRange(numRows - 3, 1, 3, numCols).setFontWeight("bold");
      // Wrap & align left for Catatan row (last row)
      sheet.getRange(numRows, 2, 1, 1).setFontWeight("bold");
      if (numCols > 2) {
        sheet.getRange(numRows, 3, 1, numCols - 2)
          .setHorizontalAlignment("left")
          .setVerticalAlignment("top")
          .setWrap(true);
      }
    }
    sheet.autoResizeColumns(1, numCols);

    return ContentService.createTextOutput(
      JSON.stringify({
        ok: true,
        sheet_url: ss.getUrl(),
        rows_written: numRows,
        cols_written: numCols
      })
    ).setMimeType(ContentService.MimeType.JSON);
  } catch (err) {
    return ContentService.createTextOutput(
      JSON.stringify({ ok: false, error: String(err) })
    ).setMimeType(ContentService.MimeType.JSON);
  }
}
