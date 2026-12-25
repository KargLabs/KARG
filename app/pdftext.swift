// kern-pdf FILE: prints a PDF's text with a form-feed between pages, using macOS's own PDFKit (no model, no download).
import Foundation
import PDFKit

guard CommandLine.arguments.count > 1, let doc = PDFDocument(url: URL(fileURLWithPath: CommandLine.arguments[1])) else { exit(2) }
var pages: [String] = []
for i in 0..<doc.pageCount { pages.append(doc.page(at: i)?.string ?? "") }
print(pages.joined(separator: "\u{0C}"))
